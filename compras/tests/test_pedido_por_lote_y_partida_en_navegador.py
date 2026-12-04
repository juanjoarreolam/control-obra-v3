"""El pedido creado por lote y partida en Chromium (fixture `navegador`, spec #745, ticket #749): el
pedido abre en «Todos los lotes» y tocar un lote de un insumo deja solo sus partidas, con el mismo
script del pedido nuevo (static/js/lote-del-insumo.js); en el celular las dos tablas caben.

El caso base es `cemento_en_dos_requisiciones`, todo pedido a Cemex y emitido: el cemento va a
Cimentación E1 (2), Muros E1 (5), Muros E2 (8) y Muros E3 (3); la arena, a Muros E1 (0.8). Para
que las tablas lleven todas sus columnas, el almacenista recibe 7 bultos del cemento (R-1 Muros E1
4 y R-1 Muros E2 3) y devuelve 2 de los de Muros E2."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import empresas, pedidos, proveedores, recepciones
from compras.models import Pedido
from compras.tests import test_pedido_nuevo_por_lote_y_partida_en_navegador as nuevo_en_navegador
from compras.tests import test_pedido_por_lote_y_partida as por_lote_y_partida
from compras.tests.utiles import arboleda, cemento_en_dos_requisiciones
from compras.tests.utiles import emitido as _emitido
from cuentas.models import Usuario
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

E1, E2, E3 = "Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"


@pytest.fixture
def caso(archivos_en_memoria):
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_dos_requisiciones(g, cemex)
    pedido = _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    ficha = por_lote_y_partida._subir_foto(archivos_en_memoria, pedido)
    por_lote_y_partida._recibe_7_y_devuelve_2(g, pedido, almacenista, ficha)
    return g, reverse("compras:pedido", args=[pedido.pk])


def _detalle(pagina, nombre: str):
    return pagina.locator("[data-detalle-del-insumo]").filter(has_text=nombre)


def _a_la_vista(detalle) -> list[tuple[str, str]]:
    """(lote, partida) de cada renglón de la tabla de partidas que se ve: el lote, el de su
    banda."""
    return detalle.locator("[data-partidas] [data-partida-del-insumo]:visible").evaluate_all(
        "rs => rs.map(r => [r.closest('tbody').dataset.grupo,"
        " r.querySelector('[data-su-partida]').innerText.trim()])"
    )


# Los mismos del pedido nuevo: elegir un lote, su renglón en la tabla de lotes, y si una caja cabe
# en la pantalla del celular.
_elegir, _lote = nuevo_en_navegador._elegir, nuevo_en_navegador._lote
_en_la_pantalla = nuevo_en_navegador._en_la_pantalla


TODAS = [[E1, "Cimentación"], [E1, "Muros"], [E2, "Muros"], [E3, "Muros"]]


def test_el_pedido_abre_en_todos_los_lotes_y_tocar_un_lote_deja_solo_sus_partidas(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _detalle(pagina, "Cemento gris")
    encabezado = cemento.locator("[data-partidas] thead th").first

    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    assert _a_la_vista(cemento) == TODAS
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(3)
    expect(encabezado).to_have_text("Partida")

    _elegir(cemento, E2)

    expect(encabezado).to_have_text(f"Partida · {E2}")
    assert _a_la_vista(cemento) == [[E2, "Muros"]]
    expect(_lote(cemento, E2)).to_have_attribute("aria-current", "true")
    expect(cemento.locator('[data-lotes] tr[aria-current="true"]')).to_have_count(1)
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(0)

    _elegir(cemento, "Todos los lotes")

    expect(encabezado).to_have_text("Partida")
    assert _a_la_vista(cemento) == TODAS
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(3)


def test_tocar_un_lote_del_cemento_no_cambia_lo_que_se_ve_de_la_arena(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento, arena = _detalle(pagina, "Cemento gris"), _detalle(pagina, "Arena")
    assert _a_la_vista(arena) == [[E1, "Muros"]]

    _elegir(cemento, E2)

    expect(cemento.locator("[data-partidas] thead th").first).to_have_text(f"Partida · {E2}")
    assert _a_la_vista(arena) == [[E1, "Muros"]]
    expect(_lote(arena, "Todos los lotes")).to_have_attribute("aria-current", "true")
    expect(arena.locator("[data-partidas] [data-banda]:visible")).to_have_count(1)


@pytest.mark.parametrize("lote", ["Todos los lotes", E1])
def test_en_el_celular_las_dos_tablas_caben(navegador, caso, lote):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    cemento = _detalle(pagina, "Cemento gris")
    _elegir(cemento, lote)
    expect(_lote(cemento, lote)).to_have_attribute("aria-current", "true")

    # Control: las dos tablas llevan las cuatro columnas.
    expect(cemento.locator("[data-lotes] thead th")).to_have_count(4)
    expect(cemento.locator("[data-partidas] thead th")).to_have_count(4)
    for tabla in ("[data-lotes] table", "[data-partidas] table"):
        assert _en_la_pantalla(cemento.locator(tabla)), tabla
    assert ancho_de_la_pagina(pagina) <= CELULAR


def _color(celda) -> str:
    return celda.evaluate("c => getComputedStyle(c).color")


def _de_la_partida(detalle, lote: str, partida: str, marca: str):
    """La celda `marca` del renglón de `partida` en la banda de `lote` de la tabla de partidas."""
    return (
        detalle.locator(f'[data-partidas] tbody[data-grupo="{lote}"] [data-partida-del-insumo]')
        .filter(has_text=partida)
        .locator(marca)
    )


def test_lo_recibido_se_pinta_corto_o_completo_tambien_en_la_tabla_de_lotes(
    navegador, caso, archivos_en_memoria
):
    g, ruta = caso
    # Llega lo de la R-2 en el Edificio 1: el lote queda completo (7 de 7); el 2, corto (1 de 6).
    pedido = Pedido.objects.get()
    almacenista = Usuario.objects.get(username="almacenista")
    ficha = por_lote_y_partida._subir_foto(archivos_en_memoria, pedido)
    del_e1 = pedido.renglones.filter(
        renglon_de_requisicion__requisicion__numero=2,
        renglon_de_requisicion__partida__in=[g.cimentacion(1), g.muros(1)],
    )
    recepciones.recibir(
        almacenista, pedido, {r: r.cantidad for r in del_e1}, ficha_de_la_foto=ficha
    )
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _detalle(pagina, "Cemento gris")
    completo = _color(_de_la_partida(cemento, E1, "Muros", "[data-recibido]"))
    corto = _color(_de_la_partida(cemento, E2, "Muros", "[data-recibido]"))
    tinta = _color(_de_la_partida(cemento, E2, "Muros", "[data-pedido]"))
    assert len({completo, corto, tinta}) == 3  # control: tres colores distintos

    assert [
        _color(_lote(cemento, lote).locator("[data-recibido]"))
        for lote in ("Todos los lotes", E1, E2, E3)
    ] == [corto, completo, corto, corto]


def test_los_folios_van_junto_al_nombre_del_insumo(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _detalle(pagina, "Cemento gris")
    expect(cemento.locator("[data-folios-del-insumo]")).to_have_text("R-1, R-2")

    assert nuevo_en_navegador._junto_al_nombre(cemento)
