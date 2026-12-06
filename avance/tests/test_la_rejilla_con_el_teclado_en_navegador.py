"""La rejilla de captura con el teclado y en la ventana (#26, spec #20) en Chromium: Enter o ↓
pasan al «Hoy» del siguiente renglón capturable sin mandar el formulario y nunca lo dejan bajo el
panel de envío; el panel se pega al pie en la ventana alta y, en la baja (el piso de 1280 × 600),
queda al final del formulario sin sombra de flota, como la barra de envío (`DESIGN.md`); la
rejilla cabe a lo ancho a 1280 px; y lo que se toca mide 44 px con el dedo
(static/js/rejilla-de-avance.js y app.css).

Datos: la hoja de treinta (`treinta`) y la de PB y N1 con pendientes (`pb_y_n1`), de
`avance.tests.rejilla_en_navegador`."""

import pytest

from avance.models import CapturaDeAvance
from avance.tests.rejilla_en_navegador import (
    abrir,
    escribir,
    hoy,
    pb_y_n1,
    registrar,
    renglon,
    treinta,
)
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.navegador import (
    ALTO_DEL_PISO,
    LAPTOP,
    ancho_de_la_pagina,
    dentro_de,
    en_la_ventana,
    se_alcanza_con_el_dedo,
    se_desborda,
    se_desplaza_por_dentro,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ALTA = 900


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def h(obra, control):
    return treinta(obra, control)


def _enfocado(pagina) -> str:
    return pagina.evaluate("document.activeElement.name")


# Enter y ↓


def test_enter_pasa_al_siguiente_renglon_sin_mandar_nada(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.a, "18")

    hoy(pagina, h.a).press("Enter")

    assert _enfocado(pagina) == f"cantidad-{h.c.pk}"
    assert pagina.url.endswith(f"/lote/{h.lote.pk}/")
    assert not CapturaDeAvance.objects.exists()


def test_flecha_abajo_para_donde_enter_y_no_mueve_la_cifra(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, h.a, "18")

    hoy(pagina, h.a).press("ArrowDown")

    assert _enfocado(pagina) == f"cantidad-{h.c.pk}"
    assert hoy(pagina, h.a).input_value() == "18"


def test_enter_se_salta_la_pendiente_y_sigue_en_el_otro_grupo(navegador, obra, control):
    p = pb_y_n1(obra, control)
    pagina = abrir(navegador, p.residente, p)
    assert renglon(pagina, p.pendiente).locator("[data-hoy] input").count() == 0
    assert renglon(pagina, p.metida).locator("[data-hoy] input").count() == 0

    hoy(pagina, p.pb[2]).press("Enter")

    assert _enfocado(pagina) == f"cantidad-{p.n1[0].pk}"


def test_enter_en_el_ultimo_renglon_no_manda_el_formulario(navegador, h):
    ultima = h.relleno[-1]
    pagina = abrir(navegador, h.residente, h)
    escribir(pagina, ultima, "1")

    hoy(pagina, ultima).press("Enter")
    pagina.wait_for_timeout(300)

    assert _enfocado(pagina) == hoy(pagina, ultima).get_attribute("name")
    assert pagina.url.endswith(f"/lote/{h.lote.pk}/")
    assert not CapturaDeAvance.objects.exists()


def _se_enciman(una, otra) -> bool:
    return una.arriba < otra.abajo and otra.arriba < una.abajo


@pytest.mark.parametrize("alto", [ALTA, ALTO_DEL_PISO], ids=["1280x900", "1280x600"])
def test_de_enter_en_enter_el_campo_queda_entero_a_la_vista_y_fuera_del_panel(navegador, h, alto):
    pagina = abrir(navegador, h.residente, h, LAPTOP, alto)
    panel = pagina.locator("[data-envio]")
    campos = pagina.locator("[data-hoy] [data-en]:not([hidden]) input")
    assert campos.count() == 30
    campos.first.focus()

    paradas = []
    for i in range(30):
        campo = campos.nth(i)
        donde = en_la_ventana(campo)
        enfocado = _enfocado(pagina) == campo.get_attribute("name")
        paradas.append((i, enfocado, donde.entero, _se_enciman(donde, en_la_ventana(panel))))
        campo.press("Enter")

    assert [p for p in paradas if p[1:] != (True, True, False)] == []


# El panel


def test_en_la_ventana_alta_el_panel_sigue_pegado_al_pie_al_bajar(navegador, h):
    pagina = abrir(navegador, h.residente, h, LAPTOP, ALTA)
    panel = pagina.locator("[data-envio]")

    lugares = []
    for y in (0, 600, 1200):
        pagina.evaluate(f"window.scrollTo(0, {y})")
        donde = en_la_ventana(panel)
        lugares.append((donde.entero, round(ALTA - donde.abajo)))

    assert lugares == [(True, 16)] * 3
    assert panel.evaluate("e => getComputedStyle(e).position") == "sticky"


def test_en_el_piso_el_panel_queda_al_final_sin_sombra_y_se_alcanza_bajando(navegador, h):
    pagina = abrir(navegador, h.residente, h, LAPTOP, ALTO_DEL_PISO)
    panel = pagina.locator("[data-envio]")

    arriba = en_la_ventana(panel).asoma
    estilo = panel.evaluate("e => [getComputedStyle(e).position, getComputedStyle(e).boxShadow]")
    pagina.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")

    assert not arriba
    assert estilo == ["static", "none"]
    assert en_la_ventana(panel).entero
    # Control: en la ventana alta sí flota.
    alta = abrir(navegador, h.residente, h, LAPTOP, ALTA).locator("[data-envio]")
    assert alta.evaluate("e => getComputedStyle(e).boxShadow") != "none"


# A lo ancho


@pytest.mark.parametrize("alto", [ALTA, ALTO_DEL_PISO], ids=["1280x900", "1280x600"])
def test_a_1280_la_rejilla_no_se_desborda_y_sus_columnas_se_ven(navegador, h, alto):
    pagina = abrir(navegador, h.residente, h, LAPTOP, alto)
    tabla = pagina.locator("[data-rejilla]")
    columnas = tabla.locator("thead th")

    assert columnas.all_inner_texts() == [
        "Partida",
        "Unidad",
        "Total",
        "Llevaba",
        "Hoy",
        "Nuevo %",
        "Δ",
    ]
    assert ancho_de_la_pagina(pagina) == LAPTOP
    assert not se_desborda(tabla)
    assert all(dentro_de(columna, tabla) for columna in columnas.all())


def test_en_el_piso_la_rejilla_no_se_desplaza_en_su_caja(navegador, h):
    pagina = abrir(navegador, h.residente, h, LAPTOP, ALTO_DEL_PISO)

    assert not se_desplaza_por_dentro(pagina.locator("[data-rejilla]"))
    # Control: la página sí se desplaza: la rejilla es más alta que la ventana.
    assert pagina.evaluate("document.documentElement.scrollHeight") > 2 * ALTO_DEL_PISO


# 44 px con el dedo


def test_con_el_dedo_lo_que_se_toca_mide_al_menos_44(navegador, h):
    pagina = abrir(navegador, h.residente, h, LAPTOP, dedo=True)

    controles = {
        "casilla del renglón": renglon(pagina, h.a).locator("label:has([data-marca])"),
        "casilla del grupo": pagina.locator("[data-grupo=PB] label:has([data-marca-grupo])"),
        "Cantidad": pagina.locator("[data-modo=cantidad]"),
        "%": pagina.locator("[data-modo=porcentaje]"),
        "Registrar avance": registrar(pagina),
    }

    assert [n for n, control in controles.items() if not se_alcanza_con_el_dedo(control)] == []
