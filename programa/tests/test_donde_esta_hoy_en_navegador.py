"""La etiqueta de lo que ya no es del lote en «Cumplimiento del lote», en Chromium (fixture
`navegador`): dice dónde está hoy la partida («Ahora en {lote}», «Ahora fuera de los lotes»), de
largo libre, y no se encima con el paso esperado ni se sale de la tabla, ni en el celular ni en el
piso de escritorio, aunque el lote de hoy tenga un nombre largo (revisión de #853, S2; `DESIGN.md`,
«Layout»: ninguna tabla se desplaza de lado). Caso base: `barda_y_losa_programadas`."""

import datetime

import pytest
from django.urls import reverse

from avance.tests.utiles import publicar_la_version_de_barda_y_losa
from presupuesto.models import Renglon
from programa.tests.en_el_tiempo import el_dia
from programa.tests.utiles import barda_y_losa_programadas, semana
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LARGO = "Entrega de Edificio 2 de la Manzana Poniente del Fraccionamiento"


def _se_enciman(uno, otro) -> bool:
    """¿Las cajas de los dos elementos se enciman, de ancho y de alto a la vez?"""
    a, b = uno.bounding_box(), otro.bounding_box()
    return (
        a["x"] < b["x"] + b["width"]
        and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"]
        and b["y"] < a["y"] + a["height"]
    )


@pytest.mark.parametrize("ancho", [CELULAR, LAPTOP])
def test_la_etiqueta_de_donde_esta_hoy_no_se_encima_ni_se_sale_de_la_tabla(
    navegador, time_machine, ancho
):
    g = barda_y_losa_programadas()
    el_dia(time_machine, datetime.date(2026, 10, 27))  # la semana programada ya está congelada
    publicar_la_version_de_barda_y_losa(g)
    Renglon.objects.filter(pk=g.e2.renglon_id).update(descripcion=LARGO)
    url = reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, g.e1.pk])

    pagina = abrir(navegador, g.residente, f"{url}?semana={semana(1).isoformat()}", ancho)

    tabla = pagina.locator(".programa__actividades")
    for partida, rotulo in (
        (g.muros_1, f"Ahora en {LARGO}"),
        (g.cimentacion_1, "Ahora fuera de los lotes"),
    ):
        renglon = pagina.locator(f"[data-partida='{partida.pk}']")
        etiqueta = renglon.locator("[data-marca]")
        assert etiqueta.inner_text() == rotulo  # control: la etiqueta es la de dónde está hoy
        assert not _se_enciman(etiqueta, renglon.locator(".programa__alcanzado")), rotulo
        assert dentro_de(etiqueta, tabla), rotulo
    assert not se_desborda(tabla)
    assert ancho_de_la_pagina(pagina) <= ancho
