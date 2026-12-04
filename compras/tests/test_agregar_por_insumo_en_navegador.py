"""«Agregar por insumo», paso 1, con JavaScript, en Chromium (fixture `navegador`, #639): el filtro
«Clave o descripción» deja a la vista los que casan y los ya marcados, y el contador dice cuántos
van (static/js/agregar-por-insumo.js).

La obra sintética: revolvedora (EQ-REV), arena (MAT-ARE) y cemento gris (MAT-CEM)."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


def _abrir_el_paso(navegador, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    return abrir(navegador, g.residente, ruta, LAPTOP)


def _a_la_vista(pagina) -> list[str]:
    """La descripción de los insumos de la lista que se ven."""
    filas = pagina.locator("[data-lista-de-insumos] [data-insumo]:visible [data-descripcion]")
    return filas.all_inner_texts()


def _marcar(pagina, descripcion: str) -> None:
    pagina.locator("[data-lista-de-insumos] label", has_text=descripcion).locator("input").check()


def test_el_filtro_no_esconde_lo_marcado(navegador, g):
    pagina = _abrir_el_paso(navegador, g)
    filtro = pagina.get_by_placeholder("Clave o descripción")

    filtro.fill("cem")
    expect(pagina.locator("[data-lista-de-insumos] [data-insumo]:visible")).to_have_count(1)
    assert _a_la_vista(pagina) == ["Cemento gris"]

    _marcar(pagina, "Cemento gris")
    filtro.fill("are")
    expect(pagina.locator("[data-lista-de-insumos] [data-insumo]:visible")).to_have_count(2)
    assert _a_la_vista(pagina) == ["Arena", "Cemento gris"]

    filtro.fill("")
    expect(pagina.locator("[data-lista-de-insumos] [data-insumo]:visible")).to_have_count(3)
    assert _a_la_vista(pagina) == ["Revolvedora", "Arena", "Cemento gris"]


def test_el_filtro_busca_tambien_por_clave(navegador, g):
    pagina = _abrir_el_paso(navegador, g)

    pagina.get_by_placeholder("Clave o descripción").fill("eq-r")

    expect(pagina.locator("[data-lista-de-insumos] [data-insumo]:visible")).to_have_count(1)
    assert _a_la_vista(pagina) == ["Revolvedora"]


def test_el_filtro_no_distingue_acentos_ni_mayusculas(navegador, g):
    """La regla de static/js/para-comparar.js, la de los filtros de la requisición y del pedido
    nuevo."""
    arena = g.insumo("MAT-ARE")
    arena.descripcion = "Arena de río"
    arena.save()
    pagina = _abrir_el_paso(navegador, g)

    pagina.get_by_placeholder("Clave o descripción").fill("RIO")

    expect(pagina.locator("[data-lista-de-insumos] [data-insumo]:visible")).to_have_count(1)
    assert _a_la_vista(pagina) == ["Arena de río"]


def test_el_contador_dice_cuantos_van_marcados(navegador, g):
    pagina = _abrir_el_paso(navegador, g)
    contador = pagina.locator("[data-marcados]")

    _marcar(pagina, "Arena")
    expect(contador).to_have_text("1 insumo marcado")
    _marcar(pagina, "Cemento gris")
    expect(contador).to_have_text("2 insumos marcados")
