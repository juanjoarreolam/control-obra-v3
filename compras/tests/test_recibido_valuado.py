"""Lo recibido de los pedidos de una obra a una fecha, valuado al precio del pedido sin IVA y
separado en lo de requisición y lo de la bolsa, menos lo devuelto al proveedor (#240, ADR 0016).

Mismo pedido que en `test_recepciones`: cemento requisitado para «Muros» del Edificio 1 y pedido
en kilos («1 kilo = 0.02 bulto»).
"""

import datetime
from decimal import Decimal as D

import pytest

from almacen import libro
from compras import bolsa, cotizaciones, devoluciones, pedidos, recepciones
from compras.cotizaciones import Precio
from compras.tests import test_recepciones as base

pytestmark = pytest.mark.django_db

g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)

HOY = datetime.date(2026, 10, 20)
MANANA = HOY + datetime.timedelta(days=1)


def _el_dia(time_machine, dia):
    time_machine.move_to(
        datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    _el_dia(time_machine, HOY)


def _guantes(g, proveedor, empresa):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(guantes, D("10"))])
    return pedidos.crear(
        g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor)
    )


def test_lo_recibido_se_valua_sin_iva_y_se_separa_en_requisicion_y_bolsa(
    g, almacenista, cemex, robledo, foto
):
    cemento = base.pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    (kilos,) = cemento.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, cemento, {kilos: D("500")}, ficha_de_la_foto=foto(cemento)
    )
    guantes = _guantes(g, cemex, robledo)
    (pares,) = guantes.renglones.all()
    recepciones.recibir(almacenista, guantes, {pares: D("12")}, ficha_de_la_foto=foto(guantes))
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("100")}, motivo="Rotos"
    )

    recibido = recepciones.valuado(g.obra, HOY)

    assert (recibido.de_requisicion, recibido.de_la_bolsa) == (D("1640"), D("120"))
    # Lo de requisición es lo comprado del almacén; lo de la bolsa no entró.
    assert libro.cuadre(g.obra, HOY).comprado == D("1640")


def test_lo_recibido_o_devuelto_despues_del_corte_no_cuenta(
    g, almacenista, cemex, robledo, foto, time_machine
):
    cemento = base.pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (kilos,) = cemento.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, cemento, {kilos: D("200")}, ficha_de_la_foto=foto(cemento)
    )
    _el_dia(time_machine, MANANA)
    recepciones.recibir(almacenista, cemento, {kilos: D("100")}, ficha_de_la_foto=foto(cemento))
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("50")}, motivo="Rotos"
    )

    assert recepciones.valuado(g.obra, HOY).de_requisicion == D("800")
    assert recepciones.valuado(g.obra, MANANA).de_requisicion == D("1000")


def test_lo_recibido_de_la_bolsa_por_dia_de_recepcion_menos_lo_devuelto_ese_dia(
    g, almacenista, cemex, robledo, foto, time_machine
):
    guantes = _guantes(g, cemex, robledo)  # 12 pares a 10
    (pares,) = guantes.renglones.all()
    recepciones.recibir(almacenista, guantes, {pares: D("8")}, ficha_de_la_foto=foto(guantes))
    _el_dia(time_machine, MANANA)
    recepcion = recepciones.recibir(
        almacenista, guantes, {pares: D("4")}, ficha_de_la_foto=foto(guantes)
    )
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("1")}, motivo="Rotos"
    )

    assert recepciones.valuado(g.obra, HOY).bolsa_por_dia == {HOY: D("80")}
    recibido = recepciones.valuado(g.obra, MANANA)
    assert recibido.bolsa_por_dia == {HOY: D("80"), MANANA: D("30")}
    assert recibido.de_la_bolsa == D("110")


def test_lo_recibido_de_la_bolsa_por_articulo_suma_lo_mismo_y_no_trae_lo_de_requisicion(
    g, almacenista, cemex, robledo, foto, time_machine
):
    cemento = base.pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    (kilos,) = cemento.renglones.all()
    recepciones.recibir(almacenista, cemento, {kilos: D("500")}, ficha_de_la_foto=foto(cemento))
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    lentes = bolsa.pedir(g.residente, g.obra, "Lentes", "pieza", D("2"))
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        [
            pedidos.Renglon(guantes, D("12"), D("10")),
            pedidos.Renglon(casco, D("3"), D("45.50")),
            pedidos.Renglon(lentes, D("2"), D("17.30")),
        ],
    )
    de_guantes = pedido.renglones.get(articulo=guantes)
    de_lentes = pedido.renglones.get(articulo=lentes)
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {de_guantes: D("8"), pedido.renglones.get(articulo=casco): D("3"), de_lentes: D("2")},
        ficha_de_la_foto=foto(pedido),
    )
    _el_dia(time_machine, MANANA)
    devoluciones.devolver(
        almacenista,
        recepcion,
        {
            recepcion.renglones.get(renglon=de_guantes): D("1"),
            recepcion.renglones.get(renglon=de_lentes): D("2"),
        },
        motivo="Rotos",
    )

    assert recepciones.valuado_por_articulo(g.obra, HOY) == {
        guantes.pk: D("80"),
        casco.pk: D("136.50"),
        lentes.pk: D("34.60"),
    }
    # Lo devuelto ya se restó, y lo que quedó en nada no se nombra.
    a_manana = recepciones.valuado_por_articulo(g.obra, MANANA)
    assert a_manana == {guantes.pk: D("70"), casco.pk: D("136.50")}
    total = recepciones.valuado(g.obra, MANANA)
    assert sum(a_manana.values()) == total.de_la_bolsa
    assert total.de_requisicion == D("2050")  # lo del cemento no es de ningún artículo
