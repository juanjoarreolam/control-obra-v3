"""Las facturas por ligar del pedido elegido, en Chromium (fixture `navegador`, ticket #153): la
casilla marca sin desplegar y la marcada se distingue en cuanto se marca, sin pedir la página; sin
JavaScript, «Comparar las marcadas» vuelve a la pestaña con las marcadas en la dirección. Los datos
son los comunes de la spec #150 (`compras.tests.ligar_en_facturas`): Tomás, con el PE-412
elegido."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _ruta(e) -> str:
    return (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )


def _fondo(renglon) -> tuple[str, str]:
    return renglon.evaluate(
        "e => { const s = getComputedStyle(e); return [s.backgroundColor, s.boxShadow]; }"
    )


def test_marcar_bv2002_la_distingue_sin_desplegarla_ni_pedir_la_pagina(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    bv_2002 = pagina.locator(f"[data-candidata='{e['BV-2002'].pk}']")
    bv_2001 = pagina.locator(f"[data-candidata='{e['BV-2001'].pk}']")
    sin_marcar = _fondo(bv_2002)
    assert sin_marcar == _fondo(bv_2001)
    pagina.evaluate("window.sigueLaMisma = true")

    bv_2002.locator("[data-casilla]").check()

    assert _fondo(bv_2002) != sin_marcar
    assert _fondo(bv_2001) == sin_marcar  # control: la otra sigue igual
    assert bv_2002.locator("[data-cuerpo]").count() == 0
    assert bv_2002.locator("[data-desplegar]").inner_text() == "Ver sus conceptos"
    assert pagina.evaluate("window.sigueLaMisma") is True  # no se pidió otra página


def test_sin_javascript_comparar_las_marcadas_vuelve_con_las_dos_en_la_direccion(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP, javascript=False)
    for folio in ("BV-2001", "BV-2002"):
        pagina.locator(f"[data-candidata='{e[folio].pk}'] [data-casilla]").check()

    with pagina.expect_navigation():
        pagina.locator("[data-comparar]").click()

    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2002"].pk)])
    marcadas = pagina.locator("[data-casilla]:checked")
    assert marcadas.count() == 2
    assert pagina.locator("[data-pedido-elegido] [data-dato=folio]").inner_text() == "PE-412"
