"""El Reporte de costo en Chromium (fixture `navegador`, spec #654, ticket #660): en «Por partida»,
elegir un lote, un presupuesto o un tipo de presupuesto recarga con la fecha de «Acumulado al» como
esté, aunque no se haya aplicado; la fecha sola no recarga y «Ver» sigue a la vista. Por obra,
cambiar la fecha no recarga.

Los datos: Muros del Edificio 2 capturado al 25 % el 09/10/2026 y al 50 % el 14/10/2026, y Muros
del Edificio 3 al 75 % el 09/10/2026. Muros gana 4,440 al 100 % (sin la herramienta): el Edificio
2 gana 2,220 al 15/10 y 1,110 al 10/10; el 3, 3,330. Hoy es el martes 20/10/2026. Los selectores
de presupuesto y de tipo salen con un presupuesto de urbanización en la obra, sin avance."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from programa.tests.en_el_tiempo import capturado_el
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LOTE = "#lote"
FECHA = "#al"
DIA_9 = datetime.date(2026, 10, 9)
DIA_14 = datetime.date(2026, 10, 14)


@pytest.fixture
def g(time_machine, archivos_en_memoria):
    g = arboleda()
    for dia, partida, paso in [
        (DIA_9, g.muros(2), 25),
        (DIA_9, g.muros(3), 75),
        (DIA_14, g.muros(2), 50),
    ]:
        capturado_el(time_machine, archivos_en_memoria, dia, g.residente, g.obra, [partida], paso)
    return g


def _abrir(navegador, g, vista="reportes:partidas", **consulta):
    ruta = reverse(vista, args=[g.obra.pk])
    if consulta:
        ruta += "?" + "&".join(f"{k}={v}" for k, v in consulta.items())
    return abrir(navegador, g.direccion, ruta, ESCRITORIO)


def _al(pagina) -> str:
    """Lo que dice el título: «… al 15/10/2026, sin IVA …»."""
    return " ".join(pagina.locator("[data-acumulado-al]").inner_text().split())


def _de(pagina) -> str:
    """De qué es el reporte: el lote, el presupuesto, el tipo o «Toda la obra»."""
    return pagina.locator("#partidas").inner_text().strip()


def _ganado(pagina) -> str:
    return pagina.locator("[data-total] [data-etiqueta='Ganado']").inner_html()


def _ver(pagina):
    return pagina.locator(f"form:has({FECHA}) button", has_text="Ver")


def test_elegir_un_lote_recarga_con_la_fecha_aplicada(navegador, g):
    pagina = _abrir(navegador, g, al="2026-10-15")
    assert _de(pagina) == "Toda la obra"

    elegir(pagina, LOTE, etiqueta="Entrega de Edificio 2")

    assert _de(pagina) == "Entrega de Edificio 2"
    assert "al 15/10/2026" in _al(pagina)
    assert muestra_monto(_ganado(pagina), D("2220"))
    assert _ver(pagina).is_visible()


def test_la_fecha_sola_no_recarga_y_ver_la_aplica(navegador, g):
    pagina = _abrir(navegador, g, al="2026-10-15", lote=g.muros(2).lote.pk)

    pagina.locator(FECHA).fill("2026-10-10")
    pagina.wait_for_timeout(500)
    assert "al 15/10/2026" in _al(pagina)
    assert muestra_monto(_ganado(pagina), D("2220"))
    assert _ver(pagina).is_visible()

    with pagina.expect_navigation(timeout=ESPERA):
        _ver(pagina).click()

    assert "al 10/10/2026" in _al(pagina)
    assert _de(pagina) == "Entrega de Edificio 2"
    assert muestra_monto(_ganado(pagina), D("1110"))


def test_elegir_un_lote_lleva_la_fecha_cambiada_sin_pulsar_ver(navegador, g):
    pagina = _abrir(navegador, g, al="2026-10-15", lote=g.muros(2).lote.pk)

    pagina.locator(FECHA).fill("2026-10-10")
    elegir(pagina, LOTE, etiqueta="Entrega de Edificio 3")

    assert _de(pagina) == "Entrega de Edificio 3"
    assert "al 10/10/2026" in _al(pagina)
    assert muestra_monto(_ganado(pagina), D("3330"))


def test_por_obra_cambiar_la_fecha_no_recarga_y_ver_se_ve(navegador, g):
    pagina = _abrir(navegador, g, vista="reportes:obra", al="2026-10-15")

    pagina.locator(FECHA).fill("2026-10-10")
    pagina.wait_for_timeout(500)

    assert "al 15/10/2026" in _al(pagina)
    assert "al=2026-10-15" in pagina.url
    assert _ver(pagina).is_visible()
    # Control: en «Por partida», elegir un lote sí recarga.
    pagina = _abrir(navegador, g, al="2026-10-15")
    elegir(pagina, LOTE, etiqueta="Entrega de Edificio 2")
    assert _de(pagina) == "Entrega de Edificio 2"


@pytest.fixture
def con_urbanizacion(g):
    """Arboleda con un presupuesto de urbanización: el reporte trae «Tipo de presupuesto» y
    «Presupuesto»."""
    publicar_sintetico(g.obra, de_otro_archivo(), nivel_de_lotificacion=None)
    return g


@pytest.mark.parametrize(
    ("selector", "etiqueta"),
    [("#presupuesto", "Arboleda sintético · Vivienda"), ("#tipo", "Vivienda")],
)
def test_elegir_el_presupuesto_o_el_tipo_lleva_la_fecha_cambiada_sin_pulsar_ver(
    navegador, con_urbanizacion, selector, etiqueta
):
    pagina = _abrir(navegador, con_urbanizacion, al="2026-10-15")
    assert _de(pagina) == "Toda la obra"

    pagina.locator(FECHA).fill("2026-10-10")
    elegir(pagina, selector, etiqueta=etiqueta)

    assert _de(pagina) == etiqueta
    assert "al 10/10/2026" in _al(pagina)
    # El Edificio 2 al 25 % (1,110) y el 3 al 75 % (3,330); al 15/10 serían 2,220 y 3,330.
    assert muestra_monto(_ganado(pagina), D("4440"))
    assert _ver(pagina).is_visible()
