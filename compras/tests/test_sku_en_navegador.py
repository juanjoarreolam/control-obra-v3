"""El SKU del proveedor en Chromium (fixture `navegador`, spec #86): en la pantalla del pedido va
después de los folios del insumo, que siguen junto a su nombre (spec #745); y un SKU del tope, 60
caracteres sin un espacio, se parte en renglones en lugar de ensanchar la pantalla del celular, en
el pedido, en recibir y en la recepción.

Caso base: en Bosques Arboleda, R-1 pide varilla corrugada (ACE-038) 0.8 m3 y cemento gris
(CEM-50) 4 bultos para los muros del Edificio 1, y R-2 pide 0.5 m3 de varilla para los muros del
Edificio 2. Cemex los cotiza a 380 y 195 y se le piden, emitido. La varilla lleva el SKU de cada
prueba, escrito directo en sus renglones; el cemento, ninguno.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.tests import test_pedido_nuevo_por_lote_y_partida_en_navegador as nuevo_en_navegador
from compras.tests.utiles import (
    arboleda,
    con_sku,
    emitido,
    recibido_entero,
    requisitar,
    varilla_y_cemento_del_sku,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 3812"
# El tope del SKU, sin un espacio ni un guion donde partirse.
DE_60 = "ABCDEFGHIJ" * 6


@pytest.fixture
def caso():
    """(la obra con su gente, el pedido, la varilla, el almacenista)."""
    g = arboleda()
    varilla, cemento = varilla_y_cemento_del_sku(g)
    requisitar(g, (g.muros(1), "ACE-038", "0.8"), (g.muros(1), "CEM-50", "4"))
    requisitar(g, (g.muros(2), "ACE-038", "0.5"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(varilla, D("380")), Precio(cemento, D("195"))]
    )
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    pedido = emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    return g, pedido, varilla, almacenista


def _de_la_varilla(pagina, fila: str):
    """La fila `fila` de la varilla en la pantalla."""
    return pagina.locator(fila).filter(has_text="Varilla corrugada")


@pytest.mark.parametrize("ancho", [LAPTOP, CELULAR])
def test_con_sku_los_folios_siguen_junto_al_nombre_del_insumo(navegador, caso, ancho):
    g, pedido, varilla, _ = caso
    con_sku(pedido, varilla, "VAR-38")

    pagina = abrir(navegador, g.compras, reverse("compras:pedido", args=[pedido.pk]), ancho)

    detalle = _de_la_varilla(pagina, "[data-detalle-del-insumo]")
    expect(detalle.locator("[data-sku]")).to_have_text("SKU VAR-38")  # control: sí lleva SKU
    expect(detalle.locator("[data-folios-del-insumo]")).to_have_text("R-1, R-2")
    assert nuevo_en_navegador._junto_al_nombre(detalle)


def _cabe_entero(pagina, fila) -> None:
    """La pantalla sigue del ancho del celular y el SKU de 60 caracteres se lee entero dentro de
    su fila."""
    sku = fila.locator("[data-sku]")
    expect(sku).to_have_text(f"SKU {DE_60}")
    assert ancho_de_la_pagina(pagina) <= CELULAR
    assert dentro_de(sku, fila)


def test_un_sku_de_60_caracteres_no_ensancha_el_pedido_en_el_celular(navegador, caso):
    g, pedido, varilla, _ = caso
    con_sku(pedido, varilla, DE_60)

    pagina = abrir(navegador, g.compras, reverse("compras:pedido", args=[pedido.pk]), CELULAR)

    _cabe_entero(pagina, _de_la_varilla(pagina, "[data-detalle-del-insumo]"))


def test_un_sku_de_60_caracteres_no_ensancha_recibir_en_el_celular(navegador, caso):
    _, pedido, varilla, almacenista = caso
    con_sku(pedido, varilla, DE_60)

    pagina = abrir(navegador, almacenista, reverse("compras:recibir", args=[pedido.pk]), CELULAR)

    _cabe_entero(pagina, _de_la_varilla(pagina, "[data-insumo-del-pedido]"))


def test_un_sku_de_60_caracteres_no_ensancha_la_recepcion_en_el_celular(
    navegador, caso, archivos_en_memoria
):
    _, pedido, varilla, almacenista = caso
    con_sku(pedido, varilla, DE_60)
    recepcion = recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)

    pagina = abrir(
        navegador, almacenista, reverse("compras:recepcion", args=[recepcion.pk]), CELULAR
    )

    _cabe_entero(pagina, _de_la_varilla(pagina, "[data-insumo-recibido]"))
