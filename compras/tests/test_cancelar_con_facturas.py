"""Cancelar un pedido con facturas ligadas: vuelven a quedar por ligar, y lo dice (#483).

El pedido de las pruebas, a María Rosales (el emisor de los XML de `compras.tests.cfdis`) y a
nombre de la Constructora Obra Demo: 10 bultos de cemento a 1,000.00 más 16 % de IVA, 11,600.00.
La factura A101 lo cubre entero (10,000.00 + 1,600.00).
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cuadre, facturas, pedidos, requisiciones
from compras.models import EstadoDePedido, SituacionDeLaFactura
from compras.tests import test_cuadre as base
from compras.tests.cfdis import factura_por
from compras.tests.test_bandeja_de_facturas import _liga_del_menu, _texto
from cuentas.models import Cambio
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

g, admin, contabilidad, demo, rosales = (
    base.g,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)

# Lo que volvió, con el escritor común (`compras.lo_que_volvio`, ticket #96): los 10 bultos, sin
# excedente.
EXITO = "Pedido cancelado: volvieron a quedar por pedir 10 bulto de «Cemento gris»."


@pytest.fixture
def cemento(g):
    """El renglón de requisición de 10 bultos de cemento, listo para pedir."""
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return renglon


def _pedir(g, rosales, demo, cemento, precio="1000"):
    pedido = pedidos.crear(
        g.compras, g.obra, rosales, demo, [pedidos.Renglon(cemento, D("10"), D(precio))]
    )
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def _cancelar(client, quien, pedido) -> str:
    """Lo cancela desde su pantalla y devuelve la página a la que llega."""
    client.force_login(quien)
    respuesta = client.post(
        reverse("compras:cancelar_pedido", args=[pedido.pk]), {"motivo": "Otro precio"}, follow=True
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CANCELADO
    return respuesta.text


def _menu(client, quien) -> str:
    client.force_login(quien)
    return _liga_del_menu(client.get(reverse("inicio")).text, reverse("compras:facturas"))


def _cuadre(client, quien, pedido) -> str:
    client.force_login(quien)
    html = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    return elemento(html, "[data-cuadre]")


def test_al_cancelarlo_su_factura_vuelve_a_por_ligar_cuenta_en_el_menu_y_el_mensaje_la_nombra(
    client, g, admin, demo, rosales, cemento, archivos_en_memoria
):
    pedido = _pedir(g, rosales, demo, cemento)
    (a101,) = base._ligar(g, admin, pedido, factura_por(101, "10000.00", "1600.00"))
    base._subir(admin, factura_por(200, "500.00", "80.00"))  # otra, ya por ligar
    assert _menu(client, g.compras) == "Facturas 1"
    cambios = Cambio.objects.count()

    html = _cancelar(client, g.compras, pedido)

    a101.refresh_from_db()
    assert (a101.situacion, a101.pedido, a101.decidida_por, a101.decidida_en) == (
        SituacionDeLaFactura.POR_LIGAR,
        None,
        None,
        None,
    )
    assert _texto(elemento(html, "[data-mensajes]")) == (
        f"{EXITO} La factura A101 volvió a Por ligar."
    )
    assert _menu(client, g.compras) == "Facturas 2"
    # Un renglón del historial por la factura.
    assert Cambio.objects.count() == cambios + 1
    renglon = Cambio.objects.latest("pk")
    assert renglon.quien == g.compras
    assert renglon.descripcion == (
        f"La factura A101 de María Rosales Gómez volvió a por ligar: se canceló el {pedido} "
        f"de {g.obra}."
    )
    assert renglon.detalle["factura"] == a101.pk


def test_con_tres_facturas_ligadas_el_mensaje_nombra_las_tres_y_cada_una_queda_en_el_historial(
    client, g, admin, demo, rosales, cemento, archivos_en_memoria
):
    pedido = _pedir(g, rosales, demo, cemento)
    ligadas = base._ligar(
        g,
        admin,
        pedido,
        factura_por(101, "6000.00", "960.00"),
        factura_por(102, "4000.00", "640.00"),
        factura_por(103, "2000.00", "320.00"),
    )
    cambios = Cambio.objects.count()

    html = _cancelar(client, g.compras, pedido)

    assert _texto(elemento(html, "[data-mensajes]")) == (
        f"{EXITO} Las facturas A101, A102 y A103 volvieron a Por ligar."
    )
    for factura in ligadas:
        factura.refresh_from_db()
        assert (factura.situacion, factura.pedido) == (SituacionDeLaFactura.POR_LIGAR, None)
    nuevos = Cambio.objects.order_by("pk")[cambios:]
    assert [c.detalle["factura"] for c in nuevos] == [f.pk for f in ligadas]


def test_el_cancelado_no_se_dice_facturado_de_mas_y_la_factura_se_liga_al_pedido_que_lo_rehace(
    client, g, admin, contabilidad, demo, rosales, cemento, archivos_en_memoria
):
    pedido = _pedir(g, rosales, demo, cemento)
    (a101,) = base._ligar(g, admin, pedido, factura_por(101, "10000.00", "1600.00"))

    _cancelar(client, g.compras, pedido)

    del_cancelado = _cuadre(client, contabilidad, pedido)
    assert "Facturado mayor que el pedido" not in del_cancelado
    assert not elementos(del_cancelado, "[data-diferencia]")
    assert _texto(elemento(del_cancelado, "[data-cifra=facturado]")) == "sin factura"

    # Lo rehace con otro pedido y le liga la misma factura.
    nuevo = _pedir(g, rosales, demo, cemento)
    assert _texto(elemento(_cuadre(client, contabilidad, nuevo), "[data-cifra=facturado]")) == (
        "sin factura"
    )
    a101.refresh_from_db()
    facturas.ligar(g.compras, a101, nuevo)

    assert _texto(elemento(_cuadre(client, contabilidad, nuevo), "[data-cifra=facturado]")) == (
        "$11,600.00"
    )
    assert cuadre.facturado([pedido, nuevo]) == {nuevo.pk: D("11600.00")}


def test_con_un_anticipo_pagado_la_factura_tambien_vuelve_y_el_pago_se_queda_en_el_cancelado(
    client, g, admin, contabilidad, demo, rosales, cemento, archivos_en_memoria
):
    pedido = _pedir(g, rosales, demo, cemento)
    (a101,) = base._ligar(g, admin, pedido, factura_por(101, "10000.00", "1600.00"))
    base._pagar(contabilidad, pedido, "5800.00")
    (anticipo,) = pedido.pagos_sin_factura.all()

    html = _cancelar(client, g.compras, pedido)

    a101.refresh_from_db()
    assert (a101.situacion, a101.pedido) == (SituacionDeLaFactura.POR_LIGAR, None)
    assert _texto(elemento(html, "[data-mensajes]")) == (
        f"{EXITO} La factura A101 volvió a Por ligar."
    )
    anticipo.refresh_from_db()
    assert anticipo.pedido == pedido
    assert list(pedido.pagos_sin_factura.all()) == [anticipo]


def test_sin_facturas_el_mensaje_dice_solo_lo_que_volvio_y_no_toca_las_de_otros_pedidos(
    client, g, admin, demo, rosales, cemento, archivos_en_memoria
):
    otro = _pedir(g, rosales, demo, cemento, precio="1")  # 10 bultos a 1.00: 11.60
    (ajena,) = base._ligar(g, admin, otro, factura_por(300, "10.00", "1.60"))
    # El de la prueba, con lo que aún queda por pedir: nada; se pide otra requisición.
    requisicion = requisiciones.crear(g.residente, g.obra)
    (otro_cemento,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    pedido = _pedir(g, rosales, demo, otro_cemento)
    cambios = Cambio.objects.count()

    html = _cancelar(client, g.compras, pedido)

    assert _texto(elemento(html, "[data-mensajes]")) == EXITO
    assert "factura" not in _texto(elemento(html, "[data-mensajes]")).lower()
    assert Cambio.objects.count() == cambios
    # Control: la factura del otro pedido sigue ligada a él.
    ajena.refresh_from_db()
    assert (ajena.situacion, ajena.pedido) == (SituacionDeLaFactura.LIGADA, otro)
