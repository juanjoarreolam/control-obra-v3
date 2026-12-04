"""La «Semana» del cumplimiento en Chromium (fixture `navegador`, spec #654, ticket #656): elegir
otra semana cambia el cumplimiento sin pulsar «Ver», que no se ve, y conserva la manzana filtrada.
Sin JavaScript, «Ver» se ve y lleva a la semana elegida.

Los datos son los de `test_semana_al_elegir.py`: la semana del 12/10 al 40 % (66.7 % en la
Manzana 2) y la del 19/10 al 75 % (100 % en la Manzana 2)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest

from programa.tests import test_semana_al_elegir as base
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, a_la_vista, elegir, sin_javascript

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

dos_semanas = base.dos_semanas

SEMANA = "#semana"


def _abrir(navegador, g, **consulta):
    ruta = base.pantallas(g)["presupuesto"]
    if consulta:
        ruta += "?" + "&".join(f"{k}={v}" for k, v in consulta.items())
    return abrir(navegador, g.residente, ruta, ESCRITORIO)


def _resumen(pagina) -> str:
    return " ".join(pagina.locator("[data-resumen-del-cumplimiento]").inner_text().split())


def _porcentaje(pagina) -> str:
    """El % del cumplimiento del resumen: «75 %»."""
    return re.search(r"\d+(\.\d)? %", _resumen(pagina))[0]


def _ver(pagina):
    # El rol no ve los ocultos: se busca por su texto, que sigue en la página.
    return pagina.locator(f"form:has({SEMANA}) button", has_text="Ver")


def test_elegir_otra_semana_cambia_el_cumplimiento_sin_pulsar_ver(navegador, dos_semanas):
    pagina = _abrir(navegador, dos_semanas, semana="2026-10-19")
    assert _porcentaje(pagina) == "75 %"

    elegir(pagina, SEMANA, valor="2026-10-12")
    assert _porcentaje(pagina) == "40 %"
    assert "2 de 5 actividades cumplidas" in _resumen(pagina)

    elegir(pagina, SEMANA, valor="2026-10-19")
    assert _porcentaje(pagina) == "75 %"
    assert "3 de 4 actividades cumplidas" in _resumen(pagina)


def test_con_la_manzana_2_filtrada_otra_semana_sigue_en_la_manzana_2(navegador, dos_semanas):
    g = dos_semanas
    pagina = _abrir(navegador, g, semana="2026-10-12", manzana=g.manzana_2.pk)
    assert _porcentaje(pagina) == "66.7 %"

    elegir(pagina, SEMANA, valor="2026-10-19")

    assert _porcentaje(pagina) == "100 %"
    assert a_la_vista(pagina, "#manzana") == "Manzana 2"
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta["semana"] == ["2026-10-19"]
    assert consulta["manzana"] == [str(g.manzana_2.pk)]


def test_con_javascript_ver_de_la_semana_no_se_ve(navegador, dos_semanas):
    pagina = _abrir(navegador, dos_semanas)

    assert _ver(pagina).count() == 1
    assert _ver(pagina).is_hidden()
    # Control: el selector sí se ve.
    assert pagina.locator(SEMANA).is_visible()


def test_sin_javascript_ver_de_la_semana_se_ve_y_lleva_a_la_elegida(navegador, dos_semanas):
    pagina = sin_javascript(_abrir(navegador, dos_semanas, semana="2026-10-19"))

    pagina.locator(SEMANA).select_option(value="2026-10-12")
    pagina.wait_for_timeout(500)
    # Sin el script, elegir no recarga.
    assert _porcentaje(pagina) == "75 %"
    assert _ver(pagina).is_visible()
    with pagina.expect_navigation(timeout=ESPERA):
        _ver(pagina).click()

    assert _porcentaje(pagina) == "40 %"
