"""Lo que miden las pruebas de CSS (`tests.navegador`), sobre una página armada aquí: una caja
de 200 px con dos elementos en un renglón y otro debajo, y un texto que no cabe en la suya; y
campos y selectores que dejan leer lo que llevan, o lo cortan."""

import pytest

from obras.tests.utiles import crear_usuario
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    ESCRITORIO,
    LAPTOP,
    UMBRAL_DE_LA_VENTANA_BAJA,
    abrir,
    ancho_de_la_pagina,
    cabecera_a_la_vista,
    dentro_de,
    en_la_ventana,
    en_un_renglon,
    girar_la_rueda,
    se_alcanza_con_el_dedo,
    se_desborda,
    se_desplaza_por_dentro,
    se_lee_entero,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

PAGINA = """<body style="margin: 0">
<div id="caja" style="width: 200px">
  <span data-arriba style="display: inline-block; width: 80px; height: 20px"></span>
  <span data-arriba style="display: inline-block; width: 60px; height: 40px"></span>
  <span data-abajo style="display: block; width: 150px; height: 20px"></span>
  <span data-oculto style="display: none"></span>
  <p id="recortado" style="width: 50px; overflow: hidden; white-space: nowrap">Cemento gris</p>
  <p id="ancho" style="width: 260px; height: 10px; margin: 0"></p>
</div>
<input id="cabe" style="width: 120px" value="12.5">
<input id="no-cabe" style="width: 40px" value="377.6190476190">
<select id="se-lee" style="width: 190px"><option>1 PZA = 0.00672 TON</option></select>
<select id="cortado" style="width: 60px"><option>1 PZA = 0.00672 TON</option></select>
</body>"""


@pytest.fixture
def pagina(navegador):
    """Sin ir al servidor: su política de contenido no deja pasar estilos en línea."""
    pagina = navegador(crear_usuario("quien-mide"))
    pagina.set_viewport_size({"width": CELULAR, "height": 400})
    pagina.set_content(PAGINA)
    return pagina


def test_abrir_pone_la_ventana_del_ancho_pedido(navegador):
    pagina = abrir(navegador, crear_usuario("quien-mide"), "/", ESCRITORIO)

    assert pagina.viewport_size["width"] == ESCRITORIO
    assert pagina.evaluate("window.innerWidth") == ESCRITORIO


# Dos tablas en cajas de 100 px de alto con 300 de renglón, una con la cabecera pegajosa; una caja
# que mide lo que lleva; y, a 1000 px, una barra de 50, más abajo de la ventana de 400.
CAJAS = """<body style="margin: 0">
<div id="pegajosa" style="height: 100px; overflow: auto">
  <table style="border-spacing: 0"><thead><tr>
    <th style="position: sticky; top: 0; background: #fff">Pegada</th>
  </tr></thead>
  <tbody><tr><td style="height: 300px">Cemento</td></tr></tbody></table>
</div>
<div id="suelta" style="height: 100px; overflow: auto">
  <table style="border-spacing: 0"><thead><tr><th>Suelta</th></tr></thead>
  <tbody><tr><td style="height: 300px">Arena</td></tr></tbody></table>
</div>
<div id="corta" style="overflow: auto"><p style="height: 20px; margin: 0">Revolvedora</p></div>
<div id="barra" style="position: absolute; top: 1000px; height: 50px; width: 100px"></div>
<div style="height: 2000px"></div>
</body>"""


@pytest.fixture
def cajas(navegador):
    pagina = navegador(crear_usuario("quien-mide"))
    pagina.set_viewport_size({"width": CELULAR, "height": 400})
    pagina.set_content(CAJAS)
    return pagina


def test_mide_si_una_caja_se_desplaza_por_dentro_y_que_mueve_la_rueda(cajas):
    pegajosa, corta = cajas.locator("#pegajosa"), cajas.locator("#corta")

    assert se_desplaza_por_dentro(pegajosa)
    assert not se_desplaza_por_dentro(corta)

    movido = girar_la_rueda(cajas, pegajosa, 50)
    assert movido.caja > 0
    assert movido.pagina == 0
    cajas.evaluate("() => document.querySelector('#pegajosa').scrollTop = 0")

    movido = girar_la_rueda(cajas, corta, 50)
    assert movido.pagina > 0
    assert movido.caja == 0


def test_mide_si_la_cabecera_sigue_a_la_vista_al_bajar_dentro_de_la_caja(cajas):
    pegajosa, suelta = cajas.locator("#pegajosa"), cajas.locator("#suelta")
    assert cabecera_a_la_vista(pegajosa)
    assert cabecera_a_la_vista(suelta)

    for caja in (pegajosa, suelta):
        caja.evaluate("caja => caja.scrollTop = 100")

    assert cabecera_a_la_vista(pegajosa)
    assert not cabecera_a_la_vista(suelta)


def test_mide_donde_queda_un_elemento_en_la_ventana(cajas):
    barra = cajas.locator("#barra")

    lejos = en_la_ventana(barra)
    assert (lejos.arriba, lejos.abajo) == (1000, 1050)
    assert not lejos.asoma
    assert not lejos.entero

    cajas.evaluate("() => scrollTo(0, 630)")  # la ventana va de 630 a 1030: asoma la mitad
    assert en_la_ventana(barra).asoma
    assert not en_la_ventana(barra).entero

    cajas.evaluate("() => scrollTo(0, 700)")
    cerca = en_la_ventana(barra)
    assert (cerca.arriba, cerca.abajo) == (300, 350)
    assert cerca.entero


def test_abrir_pone_el_alto_pedido_y_si_no_el_de_un_celular_o_una_laptop(navegador):
    quien = crear_usuario("quien-mide")

    piso = abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO)
    assert (piso.evaluate("innerWidth"), piso.evaluate("innerHeight")) == (1280, 600)
    umbral = abrir(navegador, quien, "/", LAPTOP, UMBRAL_DE_LA_VENTANA_BAJA)
    assert umbral.evaluate("innerHeight") == 700

    # Control: sin alto, el de siempre.
    assert abrir(navegador, quien, "/", CELULAR).evaluate("innerHeight") == 844
    assert abrir(navegador, quien, "/", ESCRITORIO).evaluate("innerHeight") == 900


# La página, más alta que la ventana: lleva barra de desplazamiento si el navegador las enseña.
_ALTA = """() => {
  document.body.style.minHeight = '3000px';
  return document.documentElement.clientWidth;
}"""


def test_abrir_con_barras_le_quita_a_la_pagina_lo_que_mide_la_barra(navegador):
    quien = crear_usuario("quien-mide")

    con_barras = abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO, barras=True)
    sin_barras = abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO)

    assert con_barras.evaluate(_ALTA) < 1280
    # Control: como lo lanza Playwright, la página mide lo que la ventana.
    assert sin_barras.evaluate(_ALTA) == 1280


_DEDO = "matchMedia('(pointer: coarse)').matches && matchMedia('(hover: none)').matches"


def test_abrir_con_el_dedo_hace_grueso_el_puntero(navegador):
    quien = crear_usuario("quien-mide")

    assert abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO, dedo=True).evaluate(_DEDO)
    # Control: con ratón, no; ni enseñando las barras.
    assert not abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO).evaluate(_DEDO)
    assert not abrir(navegador, quien, "/", LAPTOP, ALTO_DEL_PISO, barras=True).evaluate(_DEDO)


def test_mide_el_renglon_el_desborde_y_lo_que_queda_dentro(pagina):
    caja = pagina.locator("#caja")

    # Dos de alto distinto en un renglón; con el de abajo, o con el oculto solo, no.
    assert en_un_renglon(pagina.locator("[data-arriba]"))
    assert en_un_renglon(pagina.locator("[data-arriba], [data-oculto]"))
    assert not en_un_renglon(pagina.locator("[data-arriba], [data-abajo]"))
    assert not en_un_renglon(pagina.locator("[data-oculto]"))

    assert se_desborda(pagina.locator("#recortado"))
    assert not se_desborda(pagina.locator("[data-abajo]"))

    assert dentro_de(pagina.locator("[data-abajo]"), caja)
    assert not dentro_de(pagina.locator("#ancho"), caja)
    assert not dentro_de(pagina.locator("[data-oculto]"), caja)

    # La página mide lo que su ventana: el párrafo de 260 px cabe en los 390.
    assert ancho_de_la_pagina(pagina) == CELULAR
    pagina.set_viewport_size({"width": 240, "height": 400})
    assert ancho_de_la_pagina(pagina) == 260


def test_mide_si_un_campo_deja_leer_entero_lo_que_lleva(pagina):
    # Un campo de texto, por su valor; un selector, por el texto de la opción elegida.
    assert se_lee_entero(pagina.locator("#cabe"))
    assert not se_lee_entero(pagina.locator("#no-cabe"))
    assert se_lee_entero(pagina.locator("#se-lee"))
    assert not se_lee_entero(pagina.locator("#cortado"))


_SIN_SCRIPTS = '<noscript><p id="sin">Sin JavaScript</p></noscript>'


def test_abrir_sin_javascript_abre_la_pagina_como_sin_scripts(navegador):
    quien = crear_usuario("quien-mide")

    sin = abrir(navegador, quien, "/", CELULAR, javascript=False)
    sin.set_content(_SIN_SCRIPTS)
    con = abrir(navegador, quien, "/", CELULAR)
    con.set_content(_SIN_SCRIPTS)

    assert sin.locator("#sin").is_visible()
    # Control: con JavaScript, lo de `noscript` no se pinta.
    assert con.locator("#sin").count() == 0


# Controles de 44 × 44, 44 × 43 y 43 × 44 px, y uno oculto, sin caja.
CONTROLES = """<body style="margin: 0">
<button id="cumple" style="width: 44px; height: 44px; padding: 0; border: 0"></button>
<button id="bajito" style="width: 44px; height: 43px; padding: 0; border: 0"></button>
<button id="angosto" style="width: 43px; height: 44px; padding: 0; border: 0"></button>
<button id="oculto" style="display: none; width: 60px; height: 60px"></button>
</body>"""


@pytest.mark.parametrize(
    ("control", "cumple"),
    [("#cumple", True), ("#bajito", False), ("#angosto", False), ("#oculto", False)],
    ids=["44x44", "44x43", "43x44", "oculto"],
)
def test_se_alcanza_con_el_dedo_si_mide_al_menos_44_de_alto_y_de_ancho(navegador, control, cumple):
    pagina = navegador(crear_usuario("quien-mide"))
    pagina.set_content(CONTROLES)

    assert se_alcanza_con_el_dedo(pagina.locator(control)) is cumple
