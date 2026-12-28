"""«¿para qué lotes?» de la requisición al reagrupar, en Chromium (fixture `navegador`, spec #654,
ticket #659): cambiar el «Agrupar por» recarga el paso 2 y `static/js/recargar-al-elegir.js`
vuelve a marcar los lotes que se habían marcado; «Siguiente» sigue con ellos. En «¿En qué lotes?»
de «Agregar por insumo», que trae los lotes marcados, el que se desmarcó sigue sin marcar.

Los datos: Arboleda con sus lotes clasificados (`presupuesto.tests.utiles.clasificar`): el
Edificio 1 en la Manzana 2 y la Primera etapa, el 2 en la Manzana 10 sin etapa y el 3 en la Manzana
2 sin etapa; «Muros» en los tres. Sin «Agrupar por» en la dirección, los lotes van por etapa."""

from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import vigente
from presupuesto.tests.utiles import clasificar
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LOTES = "form[data-lotes]"


@pytest.fixture
def g():
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    return g


def _paso_de_los_lotes(navegador, g):
    """El paso 2 de «Agregar por partida» con «Muros» elegida, como llega del paso 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    ruta = f"{reverse('compras:agregar', args=[requisicion.pk])}?p={g.muros(1).pk}&lotes=1"
    return abrir(navegador, g.residente, ruta, ESCRITORIO)


def _casilla(pagina, g, n: int):
    """La casilla del Edificio `n`: su partida «Muros»."""
    return pagina.locator(f"{LOTES} input[name='p'][value='{g.muros(n).pk}']")


def _marcadas(pagina, g) -> list[int]:
    return [n for n in (1, 2, 3) if _casilla(pagina, g, n).is_checked()]


def _grupos(pagina, lotes: str = LOTES) -> list[str]:
    grupos = pagina.locator(f"{lotes} [data-grupo]")
    return [grupos.nth(i).get_attribute("data-grupo") for i in range(grupos.count())]


def test_reagrupar_conserva_los_lotes_marcados_y_siguiente_sigue_con_ellos(navegador, g):
    pagina = _paso_de_los_lotes(navegador, g)
    assert _grupos(pagina) == ["Primera etapa", "Sin etapa"]
    _casilla(pagina, g, 2).check()
    _casilla(pagina, g, 3).check()

    elegir(pagina, "#agrupar", etiqueta="Manzana")

    # Control: la página es otra, con los lotes por manzana.
    assert _grupos(pagina) == ["Manzana 2", "Manzana 10"]
    assert _marcadas(pagina, g) == [2, 3]

    with pagina.expect_navigation(timeout=ESPERA):
        pagina.get_by_role("button", name="Siguiente").click()

    # En el orden de la página: la Manzana 2 (el Edificio 3) antes que la 10 (el 2).
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta == {
        "de": [str(g.muros(1).pk)],
        "agrupar": ["manzana"],
        "p": [str(g.muros(3).pk), str(g.muros(2).pk)],
    }


POR_INSUMO = "form[data-lotes-por-insumo]"


def _lotes_por_insumo(navegador, g):
    """El paso 2 de «Agregar por insumo» con el cemento elegido, como llega del paso 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    ruta = reverse("compras:agregar_por_insumo", args=[requisicion.pk])
    consulta = urlencode({"insumo": g.insumo("MAT-CEM").pk, "lotes": "1"})
    return abrir(navegador, g.residente, f"{ruta}?{consulta}", ESCRITORIO)


def test_en_agregar_por_insumo_reagrupar_conserva_el_lote_desmarcado(navegador, g):
    """Ahí los lotes llegan marcados: lo que se conserva es el que se desmarcó."""
    pagina = _lotes_por_insumo(navegador, g)
    lotes = vigente.lotes(g.presupuesto)[:3]
    marcados = pagina.locator(f"{POR_INSUMO} [data-marcados]")
    ver = pagina.locator("form:has(#agrupar) button", has_text="Ver")
    assert ver.is_hidden()
    pagina.locator(f"{POR_INSUMO} [data-lote='{lotes[2].pk}'] input").uncheck()
    expect(marcados).to_have_text("2 lotes marcados")

    elegir(pagina, "#agrupar", etiqueta="Manzana")

    # Control: la página es otra, con los lotes por manzana.
    assert _grupos(pagina, POR_INSUMO) == ["Manzana 2", "Manzana 10"]
    casillas = [pagina.locator(f"{POR_INSUMO} [data-lote='{lote.pk}'] input") for lote in lotes]
    assert [casilla.is_checked() for casilla in casillas] == [True, True, False]
    expect(marcados).to_have_text("2 lotes marcados")
    assert ver.is_hidden()
