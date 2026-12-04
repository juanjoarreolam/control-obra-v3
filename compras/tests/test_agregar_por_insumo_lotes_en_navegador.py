"""«Agregar por insumo», paso 2, con JavaScript, en Chromium (fixture `navegador`, #640): «Marcar
o desmarcar todos», el botón de cada grupo y el contador de lotes marcados
(static/js/agregar-por-insumo-lotes.js).

La obra sintética, con el Edificio 1 en «Etapa 1» y los Edificios 2 y 3 sin etapa: el paso agrupa
por etapa."""

from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import ficha_del_lote
from presupuesto.tests.utiles import unica_cimentacion_fuera_de_los_lotes
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    g = arboleda()
    etapa = ficha_del_lote.nueva_etapa(g.obra, "Etapa 1")
    ficha_del_lote.cambiar(g.muros(1).lote, manzana=None, etapa=etapa)
    return g


def _abrir_el_paso(navegador, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = urlencode({"insumo": g.insumo("MAT-CEM").pk, "lotes": "1"})
    return abrir(navegador, g.residente, f"{ruta}?{consulta}", LAPTOP)


def _marcados(pagina) -> list[str]:
    casillas = pagina.locator(
        "[data-lotes-a-elegir] [data-lote], [data-lotes-a-elegir] [data-fuera-de-los-lotes]"
    )
    return [
        casilla.locator("[data-nombre]").inner_text()
        for casilla in casillas.all()
        if casilla.locator("input").is_checked()
    ]


def test_se_marca_y_desmarca_por_grupo_y_todo_junto_y_el_contador_lo_dice(navegador, g):
    pagina = _abrir_el_paso(navegador, g)
    contador = pagina.locator("[data-marcados]")
    todos = pagina.get_by_role("button", name="Marcar o desmarcar todos")
    edificios = ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"]

    expect(contador).to_have_text("3 lotes marcados")
    assert _marcados(pagina) == edificios

    pagina.locator('[data-grupo="Etapa 1"] [data-marcar-grupo]').click()
    expect(contador).to_have_text("2 lotes marcados")
    assert _marcados(pagina) == ["Entrega de Edificio 2", "Entrega de Edificio 3"]

    todos.click()
    expect(contador).to_have_text("3 lotes marcados")
    assert _marcados(pagina) == edificios

    todos.click()
    expect(contador).to_have_text("0 lotes marcados")
    assert _marcados(pagina) == []


def test_el_boton_del_grupo_marca_el_grupo_si_falta_alguno(navegador, g):
    pagina = _abrir_el_paso(navegador, g)
    contador = pagina.locator("[data-marcados]")
    sin_etapa = pagina.locator('[data-grupo="Sin etapa"]')

    sin_etapa.locator("label", has_text="Entrega de Edificio 3").locator("input").uncheck()
    expect(contador).to_have_text("2 lotes marcados")

    sin_etapa.locator("[data-marcar-grupo]").click()
    expect(contador).to_have_text("3 lotes marcados")
    # Control: el otro grupo no se tocó.
    sin_etapa.locator("[data-marcar-grupo]").click()
    expect(contador).to_have_text("1 lote marcado")
    assert _marcados(pagina) == ["Entrega de Edificio 1"]


def test_fuera_de_los_lotes_se_marca_con_su_banda_y_con_todos_y_cuenta_como_un_lote(navegador, g):
    """La Cimentación del Edificio 1 fuera de los lotes y sin réplicas (#732): su casilla va en
    la banda «Fuera de los lotes», después de los grupos."""
    unica_cimentacion_fuera_de_los_lotes(g.obra, get_user_model().objects.get(username="control"))
    pagina = _abrir_el_paso(navegador, g)
    contador = pagina.locator("[data-marcados]")
    todos = pagina.get_by_role("button", name="Marcar o desmarcar todos")
    edificios = ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"]

    expect(contador).to_have_text("4 lotes marcados")
    assert _marcados(pagina) == [*edificios, "Fuera de los lotes"]

    pagina.locator('[data-grupo="Fuera de los lotes"] [data-marcar-grupo]').click()
    expect(contador).to_have_text("3 lotes marcados")
    assert _marcados(pagina) == edificios

    todos.click()
    expect(contador).to_have_text("4 lotes marcados")
    assert _marcados(pagina) == [*edificios, "Fuera de los lotes"]

    todos.click()
    expect(contador).to_have_text("0 lotes marcados")
    assert _marcados(pagina) == []
