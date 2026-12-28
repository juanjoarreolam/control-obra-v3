"""El día y el Excel del reporte de pagos, en Chromium (fixture `navegador`): la fecha espera a
«Ver», que queda a su lado, y «Descargar Excel» baja lo que dicen los campos aunque no se haya
pulsado."""

import pytest
from django.urls import reverse

from pagos.tests.casos_del_reporte import Reporte
from tests.elementos import texto
from tests.navegador import (
    ESCRITORIO,
    ESCRITORIO_CHICO,
    abrir,
    ancho_de_la_pagina,
    en_un_renglon,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

URL = reverse("pagos:reporte")
SEMANA_DEL_2 = f"{URL}?periodo=semana&dia=2026-11-02"


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    return Reporte(archivos_en_memoria, time_machine)


@pytest.mark.parametrize("javascript", [True, False], ids=["con-js", "sin-js"])
def test_el_excel_baja_lo_que_dicen_los_filtros_sin_pulsar_ver(navegador, c, javascript):
    pagina = abrir(navegador, c.contabilidad, SEMANA_DEL_2, ancho=ESCRITORIO, javascript=javascript)
    pagina.locator("[data-filtro-del-dia]").fill("2026-10-08")

    with pagina.expect_download() as bajada:
        pagina.get_by_role("button", name="Descargar Excel").click()

    assert bajada.value.suggested_filename == "reporte-de-pagos-semana-2026-10-05.xlsx"
    # La pantalla se queda donde estaba.
    assert "del 02/11/2026 al 08/11/2026" in texto(pagina.locator("[data-periodo]").inner_html())


def test_enter_en_el_dia_abre_su_periodo_y_no_baja_el_excel(navegador, c):
    pagina = abrir(navegador, c.contabilidad, SEMANA_DEL_2, ancho=ESCRITORIO)
    bajadas = []
    pagina.on("download", lambda bajada: bajadas.append(bajada))
    dia = pagina.locator("[data-filtro-del-dia]")
    dia.fill("2026-10-08")

    with pagina.expect_navigation():
        dia.press("Enter")

    assert "del 05/10/2026 al 11/10/2026" in pagina.locator("[data-periodo]").inner_text()
    assert not bajadas


@pytest.mark.parametrize("ancho", [ESCRITORIO_CHICO, ESCRITORIO])
def test_el_dia_mide_lo_suyo_junto_a_su_etiqueta(navegador, c, ancho):
    pagina = abrir(navegador, c.contabilidad, SEMANA_DEL_2, ancho=ancho)

    assert pagina.locator("[data-filtro-del-dia]").bounding_box()["width"] < 220
    assert en_un_renglon(pagina.locator('label[for="dia"], [data-filtro-del-dia]'))
    if ancho == ESCRITORIO:
        assert en_un_renglon(
            pagina.locator("[data-filtro-del-dia], #filtros-de-pagos button[type=submit]")
        )
    assert ancho_de_la_pagina(pagina) <= ancho
