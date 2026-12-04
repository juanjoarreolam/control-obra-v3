"""El filtro de las listas de lotes en Chromium (fixture `navegador`, spec #654, ticket #658):
cada selector de `_filtro_de_lotes.html` («Etapa», «Manzana» y «Agrupar por») recarga la lista al
elegirlo, sin pulsar «Ver», que no se ve, y lleva lo que dicen los otros y los ocultos de
`conservar`. Sin JavaScript, «Ver» se ve y filtra como hoy.

Los datos: Arboleda con sus lotes clasificados (`utiles.clasificar`): el Edificio 1 en la Manzana
2 y la Primera etapa, el 2 en la Manzana 10 sin etapa y el 3 en la Manzana 2 sin etapa. El
cumplimiento, con las dos semanas de `test_semana_al_elegir.py` (la del 12/10 al 66.7 % en la
Manzana 2)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from programa.tests import test_semana_al_elegir as de_la_semana
from programa.tests.utiles import clasificar
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, a_la_vista, elegir, sin_javascript

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

dos_semanas = de_la_semana.dos_semanas

LOTES = 'section[aria-label="Lotes"]'


@pytest.fixture
def g():
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    return g


def _edificios(g, *numeros) -> list[str]:
    lotes = vigente.lotes(g.presupuesto)
    return sorted(str(lotes[n - 1].pk) for n in numeros)


def _programa(navegador, g):
    ruta = reverse("programa:presupuesto", args=[g.presupuesto.pk])
    return abrir(navegador, g.residente, ruta, ESCRITORIO)


def _lotes(pagina, dentro: str = LOTES) -> list[str]:
    renglones = pagina.locator(f"{dentro} [data-lote]")
    return sorted(renglones.nth(i).get_attribute("data-lote") for i in range(renglones.count()))


def _grupos(pagina) -> dict[str, list[str]]:
    grupos = pagina.locator(f"{LOTES} [data-grupo]")
    nombres = [grupos.nth(i).get_attribute("data-grupo") for i in range(grupos.count())]
    return {n: _lotes(pagina, f'{LOTES} [data-grupo="{n}"]') for n in nombres}


def _ver(pagina):
    # El rol no ve los ocultos: se busca por su texto, que sigue en la página.
    return pagina.locator("form:has(#manzana) button", has_text="Ver")


def test_cada_selector_filtra_los_lotes_al_elegirlo_y_lleva_los_otros(navegador, g):
    pagina = _programa(navegador, g)
    assert _lotes(pagina) == _edificios(g, 1, 2, 3)

    elegir(pagina, "#manzana", etiqueta="Manzana 2")
    assert _lotes(pagina) == _edificios(g, 1, 3)

    elegir(pagina, "#etapa", etiqueta="Sin etapa")
    assert _lotes(pagina) == _edificios(g, 3)
    assert a_la_vista(pagina, "#manzana") == "Manzana 2"

    elegir(pagina, "#manzana", etiqueta="Todas")
    assert _lotes(pagina) == _edificios(g, 2, 3)
    assert a_la_vista(pagina, "#etapa") == "Sin etapa"


def test_con_sin_etapa_puesta_agrupar_por_manzana_agrupa_lo_filtrado(navegador, g):
    pagina = _programa(navegador, g)
    elegir(pagina, "#etapa", etiqueta="Sin etapa")

    elegir(pagina, "#agrupar", etiqueta="Manzana")

    assert _grupos(pagina) == {
        "Manzana 10": _edificios(g, 2),
        "Manzana 2": _edificios(g, 3),
    }
    assert a_la_vista(pagina, "#etapa") == "Sin etapa"


def test_con_javascript_ver_del_filtro_no_se_ve(navegador, g):
    pagina = _programa(navegador, g)

    assert _ver(pagina).count() == 1
    assert _ver(pagina).is_hidden()
    # Control: los selectores sí se ven.
    assert pagina.locator("#manzana").is_visible()


def test_sin_javascript_ver_del_filtro_se_ve_y_filtra(navegador, g):
    pagina = sin_javascript(_programa(navegador, g))

    pagina.locator("#manzana").select_option(label="Manzana 2")
    pagina.wait_for_timeout(500)
    # Sin el script, elegir no recarga.
    assert _lotes(pagina) == _edificios(g, 1, 2, 3)
    assert _ver(pagina).is_visible()
    with pagina.expect_navigation(timeout=ESPERA):
        _ver(pagina).click()

    assert _lotes(pagina) == _edificios(g, 1, 3)


def _resumen(pagina) -> str:
    return " ".join(pagina.locator("[data-resumen-del-cumplimiento]").first.inner_text().split())


@pytest.mark.parametrize("pantalla", ["obra", "presupuesto"])
def test_en_el_cumplimiento_cambiar_el_filtro_conserva_la_semana(navegador, dos_semanas, pantalla):
    g = dos_semanas
    ruta = de_la_semana.pantallas(g)[pantalla] + "?semana=2026-10-12"
    pagina = abrir(navegador, g.residente, ruta, ESCRITORIO)

    elegir(pagina, "#manzana", etiqueta="Manzana 2")

    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta["semana"] == ["2026-10-12"]
    assert consulta["manzana"] == [str(g.manzana_2.pk)]
    assert a_la_vista(pagina, "#semana") == "del 12/10/2026"
    # La de la Manzana 2 en esa semana (sin la manzana sería 40 %; la del 19/10, 100 %).
    assert re.search(r"\d+(\.\d)? %", _resumen(pagina))[0] == "66.7 %"
