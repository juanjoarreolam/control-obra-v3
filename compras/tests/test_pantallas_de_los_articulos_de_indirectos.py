"""Pantallas de los artículos de indirectos (spec #36, ticket #52): se piden en la bolsa, eligiendo
la bolsa de cada artículo; la bolsa sigue mostrando solo sus montos, y el pedido marca cada
artículo con su bolsa. Los datos, en `compras.tests.indirectos`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import pedidos
from compras.tests import indirectos as datos
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.test_pdf_del_pedido_por_insumo import _tabla
from compras.tests.test_pedido_por_insumo import _cuenta
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

g, s, cemex, robledo, caso = datos.g, datos.s, datos.cemex, datos.robledo, datos.caso
almacenista = datos.almacenista


def _bolsa(g) -> str:
    return reverse("compras:bolsa", args=[g.obra.pk])


def _lista(html: str) -> list[tuple[str, str]]:
    """(folio, bolsa) de cada artículo de «Lo pedido», como se ven."""
    return [
        (texto(elemento(fila, "[data-folio]")), texto(elemento(fila, "[data-bolsa]")))
        for fila in elementos(elemento(html, "#contenido"), "[data-articulo]")
    ]


def test_el_residente_elige_la_bolsa_de_cada_articulo_y_la_lista_dice_la_de_cada_uno(client, g):
    client.force_login(g.residente)
    pantalla = client.get(_bolsa(g)).text
    opciones = elementos(elemento(pantalla, "[data-pedir]"), "[data-bolsa-a-elegir]")
    assert [texto(o) for o in opciones] == ["Bolsa de la obra", "Bolsa de indirectos"]

    for descripcion, unidad, cantidad, a_la in (
        ("Guantes de carnaza", "par", "12", "obra"),
        ("Garrafones de agua", "pza", "20", "indirectos"),
        ("Tóner para impresora", "pza", "2", "indirectos"),
    ):
        respuesta = client.post(
            reverse("compras:pedir_a_la_bolsa", args=[g.obra.pk]),
            {"descripcion": descripcion, "unidad": unidad, "cantidad": cantidad, "bolsa": a_la},
        )
        assert respuesta.status_code == 302

    assert _lista(client.get(_bolsa(g)).text) == [
        ("B-3", "bolsa de indirectos"),
        ("B-2", "bolsa de indirectos"),
        ("B-1", "bolsa de la obra"),
    ]


# La bolsa sigue mostrando solo sus montos.

MONTOS_DE_LA_BOLSA = (D("374.40"), D("120.00"), D("254.40"))


def test_la_bolsa_muestra_solo_los_montos_de_la_bolsa_de_la_obra(client, caso):
    caso.cotizar()
    caso.ca_1()
    client.force_login(caso.g.direccion)

    html = client.get(_bolsa(caso.g)).text

    # Sumando los garrafones daría comprometido $820.00 y disponible -$445.60.
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$374.40"
    assert texto(elemento(html, "[data-comprometido]")) == "$120.00"
    assert texto(elemento(html, "[data-disponible-al-lado]")) == "$254.40"


def test_quien_ve_costos_y_no_la_bolsa_no_ve_sus_montos(client, caso):
    caso.cotizar()
    caso.ca_1()

    client.force_login(caso.g.residente)
    de_r = client.get(_bolsa(caso.g))
    client.force_login(caso.g.direccion)
    de_direccion = client.get(_bolsa(caso.g))

    assert de_r.status_code == 200
    assert "Garrafones de agua" in elemento(de_r.text, "#contenido")
    for monto in MONTOS_DE_LA_BOLSA:
        assert not muestra_monto(de_r, monto)
        assert muestra_monto(de_direccion, monto)  # control


# Quién ve qué artículos.


def test_quien_ve_todas_las_requisiciones_ve_todos_los_articulos_y_los_demas_los_suyos(
    client, caso, s
):
    datos.botas(caso.g)
    datos.escobas(caso.g, s)

    client.force_login(caso.g.compras)
    de_compras = _lista(client.get(_bolsa(caso.g)).text)
    client.force_login(s)
    de_s = _lista(client.get(_bolsa(caso.g)).text)

    assert [folio for folio, _ in de_compras] == ["B-5", "B-4", "B-3", "B-2", "B-1"]
    assert de_s == [("B-5", "bolsa de indirectos")]


def test_quien_solo_ve_la_bolsa_de_la_obra_ve_sus_articulos_y_no_los_de_indirectos(client, caso):
    """Quien ve los montos de la bolsa de la obra sin ver las requisiciones ve los artículos de esa
    bolsa, que son su comprometido, pero no los de indirectos que no pidió."""
    solo_la_bolsa = con_rol(
        crear_administrador("admin-de-la-bolsa"),
        crear_usuario("solo-la-bolsa"),
        caso.g.obra,
        Accion.VER_BOLSA,
    )
    client.force_login(solo_la_bolsa)

    assert _lista(client.get(_bolsa(caso.g)).text) == [("B-1", "bolsa de la obra")]


# El pedido y su PDF.


def _donde(html: str, folio: str) -> str:
    """Lo que dice el renglón del artículo `folio` en el detalle de su insumo del pedido."""
    [seccion] = [
        s
        for s in elementos(html, "[data-detalle-del-insumo]")
        if folio in texto(elemento(s, "[data-encabezado-del-insumo]"))
    ]
    [renglon] = elementos(seccion, "[data-renglon-del-insumo]")
    return texto(elemento(renglon, "[data-donde]"))


def test_el_pedido_y_su_pdf_marcan_cada_articulo_con_su_bolsa(client, caso):
    caso.cotizar()
    ca_1 = caso.ca_1()
    client.force_login(caso.g.compras)

    html = client.get(reverse("compras:pedido", args=[ca_1.pk])).text

    assert _donde(html, "B-2") == "B-2 · bolsa de indirectos"
    assert _donde(html, "B-1") == "B-1 · bolsa de la obra"
    assert _cuenta(html, "B-2") == "bolsa de indirectos · IVA 16 %"
    assert _cuenta(html, "B-1") == "bolsa de la obra · IVA 16 %"
    assert [(descripcion, origen) for _, descripcion, origen, *_ in _tabla(pedidos.pdf(ca_1))] == [
        ("Cemento gris", "R-1"),
        ("Guantes de carnaza", "B-1 · bolsa de la obra"),
        ("Garrafones de agua", "B-2 · bolsa de indirectos"),
    ]


def test_recibir_dice_la_bolsa_de_cada_articulo_que_no_entra_al_almacen(client, caso, almacenista):
    caso.cotizar()
    ca_1 = caso.ca_1()
    client.force_login(almacenista)

    insumos = por_insumo._insumos(por_insumo._pantalla(client, ca_1))

    def entra(descripcion):
        return texto(elemento(insumos[descripcion], "[data-entra-al-almacen]"))

    assert entra("Garrafones de agua") == "Bolsa de indirectos: no entra al almacén"
    assert entra("Guantes de carnaza") == "Bolsa de la obra: no entra al almacén"
    assert entra("Cemento gris") == "entra al almacén"
