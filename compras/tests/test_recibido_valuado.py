"""Lo recibido de los artículos de la bolsa de una obra a una fecha, menos lo devuelto al proveedor,
contado como lo pedido: por renglón del pedido, al precio sin IVA y al centavo (#240, ADR 0016,
spec #94). Lo de requisición no entra: lo valúa el almacén (`test_lo_comprado_del_almacen`).

Mismo pedido que en `test_recepciones`: cemento requisitado para «Muros» del Edificio 1 y pedido
en kilos («1 kilo = 0.02 bulto»).
"""

import datetime
from decimal import Decimal as D

import pytest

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


def test_lo_de_requisicion_no_suma_a_lo_recibido_de_la_bolsa(g, almacenista, cemex, robledo, foto):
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

    # Control: los guantes de la bolsa sí, al día de su recepción.
    assert (recibido.de_la_bolsa, recibido.bolsa_por_dia) == (D("120.00"), {HOY: D("120.00")})
    assert recibido.indirectos_por_dia == {}


def test_lo_recibido_o_devuelto_despues_del_corte_no_cuenta(
    g, almacenista, cemex, robledo, foto, time_machine
):
    """Un renglón de la bolsa de 3 pza a 33.3334: llega 1 hoy; mañana llegan 2 y se devuelve 1."""
    conectores = bolsa.pedir(g.residente, g.obra, "Conectores de cobre", "pza", D("3"))
    pedido = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(conectores, D("3"), D("33.3334"))]
    )
    (renglon,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {renglon: D("1")}, ficha_de_la_foto=foto(pedido))
    _el_dia(time_machine, MANANA)
    recepcion = recepciones.recibir(
        almacenista, pedido, {renglon: D("2")}, ficha_de_la_foto=foto(pedido)
    )
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("1")}, motivo="Rotos"
    )

    assert recepciones.valuado(g.obra, HOY).de_la_bolsa == D("33.33")
    a_manana = recepciones.valuado(g.obra, MANANA)
    assert a_manana.de_la_bolsa == D("66.67")
    assert a_manana.bolsa_por_dia == {HOY: D("33.33"), MANANA: D("33.34")}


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
    # Lo del cemento no es de ningún artículo ni de la bolsa.
    assert sum(a_manana.values()) == recepciones.valuado(g.obra, MANANA).de_la_bolsa == D("206.50")
