"""La captura de la salida a varias partidas, en Chromium (fixture `navegador`): con alguna
cantidad escrita, «Agregar otra partida» pregunta antes de irse, y sin nada escrito, o sin
JavaScript, la liga funciona como siempre; en el celular cada partida se lee entera, con «Le toca» y
«Sale» rotulados, y las ligas sueltas se alcanzan con el dedo; y tras un rechazo la pantalla abre en
el campo que falta."""

import pytest
from playwright.sync_api import expect

from almacen.tests.salida_una_vez import a_varios_conceptos, con_requisiciones
from almacen.tests.test_salidas import obra_con_almacen
from tests.navegador import (
    CELULAR,
    abrir,
    ancho_de_la_pagina,
    en_la_ventana,
    se_alcanza_con_el_dedo,
    se_desborda,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    g = obra_con_almacen()
    with con_requisiciones(g):
        yield g


@pytest.fixture
def url(g):
    return a_varios_conceptos(g, g.entra("MAT-CEM", "10"))


def _cantidad(pagina, renglon: int = 0):
    return pagina.locator("[data-concepto] [data-campo] input").nth(renglon)


def _otra_partida(pagina):
    return pagina.locator("[data-otro-concepto]")


def _pregunta(pagina):
    return pagina.get_by_role("dialog", name="Lo que escribiste aún no se registra.")


def test_con_algo_escrito_agregar_otra_partida_pregunta_y_volver_conserva_lo_escrito(
    navegador, g, url
):
    pagina = abrir(navegador, g.almacenista, url, CELULAR)
    aqui = pagina.url
    _cantidad(pagina, 1).fill("2.5")

    _otra_partida(pagina).click()

    expect(_pregunta(pagina)).to_be_visible()
    expect(_pregunta(pagina)).to_contain_text("Regístralo antes de ir a otra partida.")
    assert pagina.url == aqui
    _pregunta(pagina).get_by_role("button", name="Volver").click()
    expect(_pregunta(pagina)).to_have_count(0)
    expect(_cantidad(pagina, 1)).to_have_value("2.5")

    # Y «Seguir sin registrar» va a donde iba la liga.
    destino = _otra_partida(pagina).evaluate("liga => liga.href")
    _otra_partida(pagina).click()
    _pregunta(pagina).get_by_role("link", name="Seguir sin registrar").click()
    pagina.wait_for_url(destino)


@pytest.mark.parametrize("javascript", [True, False], ids=["con-js-sin-nada", "sin-js"])
def test_sin_nada_escrito_o_sin_javascript_la_liga_lleva_a_elegir_la_partida(
    navegador, g, url, javascript
):
    pagina = abrir(navegador, g.almacenista, url, CELULAR, javascript=javascript)
    destino = _otra_partida(pagina).get_attribute("href")
    if not javascript:
        _cantidad(pagina).fill("2.5")

    _otra_partida(pagina).click()

    pagina.wait_for_url(f"**{destino}")


def test_en_el_celular_la_partida_se_lee_entera_y_sus_dos_datos_van_rotulados(navegador, g, url):
    pagina = abrir(navegador, g.almacenista, url, CELULAR)
    renglon = pagina.locator("[data-concepto]").nth(1)
    nombre = renglon.locator("[data-nombre]")

    expect(nombre).to_have_text("Muros · Entrega de Edificio 2")
    assert not se_desborda(nombre)
    # Sin la sangría ni la raya de una celda de encabezado: empieza donde empieza el renglón.
    estilo = "e => { const s = getComputedStyle(e); return [s.paddingLeft, s.borderBottomWidth]; }"
    assert nombre.evaluate(estilo) == ["0px", "0px"]
    rotulo = "e => getComputedStyle(e, '::before').content"
    assert renglon.locator("[data-referencia]").evaluate(rotulo) == '"Le toca"'
    assert renglon.locator("[data-campo]").evaluate(rotulo) == '"Sale"'
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_las_ligas_sueltas_de_la_captura_se_alcanzan_con_el_dedo(navegador, g, url):
    pagina = abrir(navegador, g.almacenista, url, CELULAR)

    assert se_alcanza_con_el_dedo(_otra_partida(pagina))
    assert se_alcanza_con_el_dedo(pagina.locator("[data-otra-unidad]"))


def test_sin_quien_recibe_la_pantalla_vuelve_en_ese_campo(navegador, g, url):
    pagina = abrir(navegador, g.almacenista, url, CELULAR)
    recibe = pagina.locator("#id_recibe")
    _cantidad(pagina).fill("3")
    assert not en_la_ventana(recibe).entero  # control: al abrir queda más abajo

    pagina.get_by_role("button", name="Registrar salidas").click()

    expect(pagina.locator("#id_recibe_error")).to_have_text("Anota quién recibe el material.")
    expect(recibe).to_be_focused()
    assert en_la_ventana(recibe).entero
    expect(_cantidad(pagina)).to_have_value("3")
