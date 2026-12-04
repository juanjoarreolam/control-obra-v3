"""«Programar en varios lotes» en Chromium (fixture `navegador`, ticket #628): el acomodo se mide.
En el celular la página no se ensancha y los cinco pasos de una partida (y los del control de su
agrupador, ticket #630) caen en un renglón; en el escritorio la semana y los lotes quedan a la
derecha de la lista, el nombre de la partida no se parte y, con los 47 lotes de Arboleda, la
cuenta y el botón de guardar se quedan a la vista. Los datos son los de
`utiles.muros_de_conceptos`, salvo donde se dice."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from programa.tests.utiles import muros_de_conceptos
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    ESCRITORIO,
    ESCRITORIO_CHICO,
    LAPTOP,
    UMBRAL_DE_LA_VENTANA_BAJA,
    abrir,
    ancho_de_la_pagina,
    en_la_ventana,
    en_un_renglon,
    girar_la_rueda,
    se_desplaza_por_dentro,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def m():
    return muros_de_conceptos()


def test_en_el_celular_no_se_ensancha_y_los_pasos_de_una_partida_van_en_un_renglon(navegador, m):
    pagina = abrir(navegador, m.residente, m.url, CELULAR)
    malla = pagina.locator(f"[data-partida='{m.clave(m.malla(1))}'] [data-opcion]")

    assert ancho_de_la_pagina(pagina) <= CELULAR
    assert malla.count() == 5
    assert en_un_renglon(malla)


def test_en_el_celular_el_control_del_agrupador_va_en_un_renglon_y_el_filtro_cabe(navegador, m):
    """Lo que muestra `static/js/varias-partidas.js` (ticket #630) tampoco ensancha la página."""
    pagina = abrir(navegador, m.residente, m.url, CELULAR)
    poner = pagina.locator("[data-poner='MURO N1'] [data-paso]")

    assert pagina.locator("[data-filtro]").is_visible()
    assert pagina.locator("[data-marcar-todos]").is_visible()
    assert ancho_de_la_pagina(pagina) <= CELULAR
    assert poner.count() == 5
    assert en_un_renglon(poner)


def test_en_el_escritorio_la_semana_y_los_lotes_quedan_a_la_derecha_de_la_lista(navegador, m):
    pagina = abrir(navegador, m.residente, m.url, ESCRITORIO)
    lista = pagina.locator("[data-partidas]").bounding_box()

    for lado in ("[data-semanas]", "[data-lotes]"):
        caja = pagina.locator(lado).bounding_box()
        assert caja["x"] >= lista["x"] + lista["width"], lado
        # A la derecha, no debajo: empiezan a la altura de la lista.
        assert caja["y"] < lista["y"] + lista["height"], lado


@pytest.mark.parametrize("ancho", [CELULAR, ESCRITORIO_CHICO, LAPTOP, 1366, ESCRITORIO])
def test_el_nombre_de_la_partida_no_se_parte_a_ningun_ancho(navegador, m, ancho):
    """A 1024 px el lado deja angosta la lista: los pasos bajan debajo del nombre en vez de dejarle
    una columna donde «electrosoldada» se parte en dos. «Malla electrosoldada en muro» va en un
    renglón."""
    pagina = abrir(navegador, m.residente, m.url, ancho)
    propio = pagina.locator(f"[data-partida='{m.clave(m.malla(1))}'] [data-propio]")

    assert propio.evaluate("e => e.getClientRects().length") == 1
    assert ancho_de_la_pagina(pagina) <= ancho


@pytest.mark.parametrize(("ancho", "alto"), [(CELULAR, 44), (ESCRITORIO, 36)])
def test_marcar_los_de_un_grupo_es_del_alto_que_se_toca(navegador, m, ancho, alto):
    """El botón de la banda de cada grupo de lotes mide `--tactil`: 44 px en el celular y 36 con
    ratón en el escritorio."""
    pagina = abrir(navegador, m.residente, f"{m.url}?agrupar=manzana", ancho)
    botones = pagina.locator("[data-marcar-grupo]")

    assert botones.count() == 2
    for boton in botones.all():
        assert boton.bounding_box()["height"] >= alto - 0.5


# ───────────── Con los 47 lotes de Arboleda ─────────────


@pytest.fixture
def con_47_lotes():
    """`prototipo_de_cuatro_niveles` de 47 edificios: 47 lotes sin etapa ni manzana (sin «Agrupar
    por»: una sola lista de casillas) y cuatro partidas. Devuelve (quien entra, la dirección)."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=47)
    return control, reverse("programa:en_masa", args=[presupuesto.pk])


A_LA_VISTA = """e => {
  const r = e.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  return y > 0 && y < innerHeight && e.contains(document.elementFromPoint(x, y));
}"""


# Desde 700 px de alto; la ventana baja tiene sus pruebas más abajo.
VENTANAS = [
    (ESCRITORIO_CHICO, 768),
    (LAPTOP, UMBRAL_DE_LA_VENTANA_BAJA),
    (1366, 768),
    (ESCRITORIO, 900),
]


def test_con_47_lotes_la_cuenta_y_el_boton_quedan_a_la_vista(navegador, con_47_lotes):
    """Fuera de la ventana baja, el lado no pasa del alto de la ventana: la semana arriba y la
    cuenta y el botón abajo, sin recorrer nada; entre ellos, los lotes se recorren en su propia
    caja. Al recorrer la página, el lado sigue a la vista."""
    quien, url = con_47_lotes
    pagina = abrir(navegador, quien, url, ESCRITORIO)
    cuenta = pagina.locator("[data-lo-que-se-programa]")
    boton = pagina.get_by_role("button", name="Programar en los lotes marcados")
    primero = pagina.locator("[data-lote] input").first

    for ancho, alto in VENTANAS:
        pagina.set_viewport_size({"width": ancho, "height": alto})
        pagina.evaluate("window.scrollTo(0, 0)")
        for cosa in (cuenta, boton, primero):
            assert cosa.evaluate(A_LA_VISTA), (ancho, alto, cosa)
        pagina.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        assert boton.evaluate(A_LA_VISTA), (ancho, alto, "al recorrer la página")
    assert pagina.locator("[data-lote]").count() == 47


# El anillo de foco: 2 px separado 2 px de su caja (`:focus-visible` en app.css).
ANILLO = 4

RECORTADOS = """(lado, anillo) => {
  const recortan = (e) => {
    const resultado = [];
    for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowX !== "visible" || s.overflowY !== "visible") resultado.push(a);
    }
    return resultado;
  };
  const malos = [];
  for (const e of lado.querySelectorAll("input, button")) {
    if (e.closest("[hidden]")) continue;
    e.focus();
    // El de un paso se dibuja en su etiqueta (`.avance__paso:has(input:focus-visible)`).
    const caja = (e.type === "radio" ? e.closest("label") : e).getBoundingClientRect();
    for (const a of recortan(e)) {
      const c = a.getBoundingClientRect();
      const izquierda = c.left + a.clientLeft, arriba = c.top + a.clientTop;
      if (
        caja.left - anillo < izquierda - 0.5 ||
        caja.right + anillo > izquierda + a.clientWidth + 0.5 ||
        caja.top - anillo < arriba - 0.5 ||
        caja.bottom + anillo > arriba + a.clientHeight + 0.5
      ) {
        malos.push((e.name || e.textContent.trim()) + " " + (e.value || ""));
        break;
      }
    }
  }
  return malos;
}"""


# ───────────── En la ventana baja ─────────────
#
# A menos de 700 px de alto, con ratón (`DESIGN.md`, «Layout»), el lado sigue la regla de las
# ventanas bajas: sin tope de alto, sin caja que se recorra y sin barra que flote. Las ventanas
# abren con las barras de desplazamiento a la vista.


@pytest.mark.parametrize("alto", [ALTO_DEL_PISO, UMBRAL_DE_LA_VENTANA_BAJA - 1])
def test_en_la_ventana_baja_el_lado_se_recorre_con_la_pagina_y_su_boton_no_flota(
    navegador, con_47_lotes, alto
):
    """A 1280 × 600 y × 699 los 47 lotes van en la página: el lado mide lo que lleva, la rueda
    sobre los lotes mueve la página y la barra del botón se queda al final del lado, después del
    último lote y sin la sombra de flota. El botón se alcanza recorriendo la página."""
    quien, url = con_47_lotes
    pagina = abrir(navegador, quien, url, LAPTOP, alto, barras=True)
    lado = pagina.locator("[data-lado]")
    casillas = pagina.locator("[data-casillas]")
    envio = pagina.locator("[data-envio]")
    boton = pagina.get_by_role("button", name="Programar en los lotes marcados")
    assert pagina.locator("[data-lote]").count() == 47

    assert not se_desplaza_por_dentro(lado)
    assert not se_desplaza_por_dentro(casillas)
    assert lado.bounding_box()["height"] > alto
    assert envio.evaluate("e => getComputedStyle(e).boxShadow") == "none"
    assert not en_la_ventana(boton).asoma

    movido = girar_la_rueda(pagina, casillas)
    assert movido.caja == 0
    assert movido.pagina > 0

    boton.scroll_into_view_if_needed()
    assert boton.evaluate(A_LA_VISTA)
    ultimo = pagina.locator("[data-lote]").last.bounding_box()
    assert envio.bounding_box()["y"] >= ultimo["y"] + ultimo["height"]


@pytest.mark.parametrize("alto", [ALTO_DEL_PISO, UMBRAL_DE_LA_VENTANA_BAJA - 1])
def test_en_la_ventana_baja_el_lado_no_se_pega_arriba_junto_a_una_lista_larga(
    navegador, con_47_lotes, alto
):
    """Con la lista más alta que el lado (las 145 partidas de Arboleda con sus grupos abiertos;
    aquí, la lista estirada a tres veces el lado), el lado se va con la página: pegado arriba,
    sus últimos lotes y su botón no saldrían hasta el final de la lista."""
    quien, url = con_47_lotes
    pagina = abrir(navegador, quien, url, LAPTOP, alto, barras=True)
    lado = pagina.locator("[data-lado]")
    pagina.locator("[data-partidas]").evaluate(
        "(lista, alto) => { lista.style.minHeight = 3 * alto + 'px'; }",
        lado.bounding_box()["height"],
    )
    antes = en_la_ventana(lado).arriba

    pagina.evaluate("() => scrollTo(0, 1500)")
    assert en_la_ventana(lado).arriba == pytest.approx(antes - 1500, abs=0.5)
    boton = pagina.get_by_role("button", name="Programar en los lotes marcados")
    boton.scroll_into_view_if_needed()
    assert boton.evaluate(A_LA_VISTA)


@pytest.mark.parametrize("alto", [UMBRAL_DE_LA_VENTANA_BAJA, 800])
def test_desde_700_px_los_lotes_se_recorren_en_su_caja_y_el_boton_flota(
    navegador, con_47_lotes, alto
):
    """A 1280 × 700 y × 800, lo de siempre: el lado no pasa del alto de la ventana, los lotes se
    recorren en su caja (la rueda sobre ellos no mueve la página) y la barra del botón flota a
    1 rem del pie, con su sombra, sin recorrer nada."""
    quien, url = con_47_lotes
    pagina = abrir(navegador, quien, url, LAPTOP, alto, barras=True)
    lado = pagina.locator("[data-lado]")
    casillas = pagina.locator("[data-casillas]")
    envio = pagina.locator("[data-envio]")
    boton = pagina.get_by_role("button", name="Programar en los lotes marcados")

    assert lado.bounding_box()["height"] <= alto - 80 + 0.5
    assert se_desplaza_por_dentro(casillas)
    assert envio.evaluate("e => getComputedStyle(e).boxShadow") != "none"
    assert boton.evaluate(A_LA_VISTA)
    assert en_la_ventana(envio).abajo == pytest.approx(alto - 16, abs=0.5)

    movido = girar_la_rueda(pagina, casillas)
    assert movido.caja > 0
    assert movido.pagina == 0


@pytest.mark.parametrize("ancho", [ESCRITORIO_CHICO, ESCRITORIO])
def test_el_anillo_de_foco_no_se_recorta_en_el_lado(navegador, con_47_lotes, ancho):
    """Cada semana, cada lote, «Marcar los 47 lotes» y el botón, al tomar el foco (el navegador lo
    lleva a la vista dentro de la caja que se recorre), traen su anillo entero: ninguna caja que
    recorte lo deja sin sus 4 px."""
    quien, url = con_47_lotes
    pagina = abrir(navegador, quien, url, ancho)
    lado = pagina.locator("[data-lado]")

    assert lado.locator("input, button").count() == 4 + 47 + 2
    assert lado.evaluate(RECORTADOS, ANILLO) == []
