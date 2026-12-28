"""`static/js/recargar-al-elegir.js` en Chromium (fixture `navegador`, spec #654), sobre
formularios de prueba: una página que la prueba sirve en una dirección del servidor de pruebas
(`pagina.route`) y que carga el script de `static/`. Las pantallas de la app que lo usan tienen
sus propias pruebas, cada una en su app.

Un formulario marcado con `data-recargar-al-elegir` se envía al cambiar uno de sus selectores,
como si se pulsara su botón; una fecha, un texto, una casilla o un radio no lo envían. Su botón se
oculta solo si todo lo que muestra son selectores. Un formulario sin la marca no cambia."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.templatetags.static import static
from playwright.sync_api import expect

from obras.tests.utiles import crear_usuario
from tests.recargar_al_elegir import (
    ESPERA,
    TRAE_LO_MANDADO,
    a_la_vista,
    el_envio_no_llega,
    elegir,
    vuelve_de_la_cache,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

RUTA = "/prueba-del-selector/"

SELECTOR = (
    '<label for="a">A</label><select name="a" id="a">'
    '<option value="1">Uno</option><option value="2">Dos</option></select>'
)


def _html(cuerpo: str) -> str:
    return (
        '<!doctype html><html lang="es-MX"><head><meta charset="utf-8">'
        f'<script src="{static("js/recargar-al-elegir.js")}" defer></script></head>'
        f"<body>{cuerpo}</body></html>"
    )


def _abrir_segun(navegador, cuerpo_de, *, antes: str | None = None):
    """La página de `cuerpo_de(consulta)`, en la dirección de prueba (con cualquier consulta o
    debajo), con la consulta de cada carga; `antes` corre en cada carga antes que los scripts de
    la página."""
    pagina = navegador(crear_usuario("alguien"))
    if antes:
        pagina.add_init_script(antes)

    def servir(ruta):
        consulta = parse_qs(urlsplit(ruta.request.url).query, keep_blank_values=True)
        ruta.fulfill(content_type="text/html; charset=utf-8", body=_html(cuerpo_de(consulta)))

    pagina.route(re.compile(re.escape(RUTA)), servir)
    pagina.goto(RUTA)
    return pagina


def _abrir(navegador, cuerpo: str):
    """La página con `cuerpo`, la misma en cualquier carga."""
    return _abrir_segun(navegador, lambda consulta: cuerpo)


def _consulta(pagina) -> dict[str, list[str]]:
    return parse_qs(urlsplit(pagina.url).query, keep_blank_values=True)


def _no_envia(pagina, cambiar) -> None:
    """`cambiar(pagina)` no lleva a otra página."""
    antes = pagina.url
    cambiar(pagina)
    pagina.wait_for_timeout(500)
    assert pagina.url == antes


def test_con_solo_selectores_el_boton_se_oculta_y_elegir_envia_con_los_campos_ocultos(
    navegador,
):
    pagina = _abrir(
        navegador,
        f'<form method="get" data-recargar-al-elegir>{SELECTOR}'
        '<input type="hidden" name="conservar" value="manzana">'
        '<button type="submit">Ver</button></form>',
    )

    assert pagina.locator("button", has_text="Ver").is_hidden()
    elegir(pagina, "#a", etiqueta="Dos")
    assert _consulta(pagina) == {"a": ["2"], "conservar": ["manzana"]}


def test_con_un_texto_el_boton_se_queda_y_elegir_lleva_el_texto_como_este(navegador):
    pagina = _abrir(
        navegador,
        f'<form method="get" data-recargar-al-elegir>{SELECTOR}'
        '<label for="q">Buscar</label><input type="search" name="q" id="q">'
        '<button type="submit">Ver</button></form>',
    )
    assert pagina.get_by_role("button", name="Ver").is_visible()

    _no_envia(pagina, lambda p: p.locator("#q").fill("cemento"))
    elegir(pagina, "#a", etiqueta="Dos")

    assert _consulta(pagina) == {"a": ["2"], "q": ["cemento"]}
    assert pagina.get_by_role("button", name="Ver").is_visible()


def test_una_fecha_una_casilla_o_un_radio_no_envian_y_el_selector_si(navegador):
    pagina = _abrir(
        navegador,
        f'<form method="get" data-recargar-al-elegir>{SELECTOR}'
        '<label for="al">Al</label><input type="date" name="al" id="al">'
        '<label><input type="checkbox" name="c" value="si"> Casilla</label>'
        '<label><input type="radio" name="r" value="x"> Radio</label>'
        '<button type="submit">Ver</button></form>',
    )
    assert pagina.get_by_role("button", name="Ver").is_visible()

    _no_envia(pagina, lambda p: p.locator("#al").fill("2026-10-20"))
    _no_envia(pagina, lambda p: p.get_by_label("Casilla").check())
    _no_envia(pagina, lambda p: p.get_by_label("Radio").check())
    # Control: el selector sí envía, con lo demás como está.
    elegir(pagina, "#a", etiqueta="Dos")

    assert _consulta(pagina) == {"a": ["2"], "al": ["2026-10-20"], "c": ["si"], "r": ["x"]}


def test_el_envio_va_a_donde_iria_su_boton(navegador):
    """Como si se pulsara: con el `formaction` del botón, no la dirección del formulario."""
    pagina = _abrir(
        navegador,
        f'<form method="get" data-recargar-al-elegir>{SELECTOR}'
        f'<button type="submit" formaction="{RUTA}otra/">Ver</button></form>',
    )

    elegir(pagina, "#a", etiqueta="Dos")

    assert urlsplit(pagina.url).path == f"{RUTA}otra/"
    assert _consulta(pagina) == {"a": ["2"]}


def _renglon(n: int) -> str:
    """Un renglón como los de Existencias: su selector y su botón son del formulario `f` por el
    atributo `form`, y el botón regresa la página al renglón."""
    return (
        f'<div id="r{n}"><label for="s{n}">S{n}</label>'
        f'<select name="s{n}" id="s{n}" form="f">'
        '<option value="1">Uno</option><option value="2">Dos</option></select>'
        f'<button type="submit" form="f" formaction="#r{n}">Ver</button></div>'
    )


def test_con_selectores_suyos_por_el_atributo_form_cada_uno_envia_con_el_boton_de_su_renglon(
    navegador,
):
    """Como Existencias: el formulario va vacío y oculto. Elegir envía como si se pulsara el botón
    del renglón, con su `formaction` y con los selectores de todos; ningún botón se ve."""
    pagina = _abrir(
        navegador,
        '<form id="f" method="get" hidden data-recargar-al-elegir></form>'
        + "".join(_renglon(n) for n in (1, 2, 3)),
    )
    botones = pagina.locator("button", has_text="Ver")
    assert botones.count() == 3
    assert [botones.nth(i).is_hidden() for i in range(3)] == [True, True, True]

    elegir(pagina, "#s2", etiqueta="Dos")
    assert urlsplit(pagina.url).fragment == "r2"
    assert _consulta(pagina) == {"s1": ["1"], "s2": ["2"], "s3": ["1"]}

    elegir(pagina, "#s3", etiqueta="Dos")
    assert urlsplit(pagina.url).fragment == "r3"
    assert _consulta(pagina) == {"s1": ["1"], "s2": ["1"], "s3": ["2"]}


def test_al_volver_de_la_cache_de_atras_y_adelante_el_selector_dice_lo_que_trajo_la_pagina(
    navegador,
):
    """La página que vuelve de la caché es la que se dejó al enviar, con el selector en lo que se
    eligió: regresa a lo que trajo la página. Lo capturado en otro formulario se queda como
    estaba."""
    pagina = _abrir_segun(navegador, _con_la_captura)
    pagina.locator("#t").fill("cemento")
    el_envio_no_llega(pagina)
    pagina.locator("#a").select_option(label="Dos")
    pagina.wait_for_timeout(300)
    # Control: la página es la misma, con «Dos» elegido.
    assert a_la_vista(pagina, "#a") == "Dos"

    vuelve_de_la_cache(pagina)

    assert a_la_vista(pagina, "#a") == "Uno"
    assert _valor(pagina, "#t") == "cemento"


def test_un_formulario_sin_la_marca_no_cambia(navegador):
    pagina = _abrir(
        navegador,
        '<form method="get"><label for="b">B</label><select name="b" id="b">'
        '<option value="1">Uno</option><option value="2">Dos</option></select>'
        '<button type="submit">Sin marca</button></form>'
        f'<form method="get" data-recargar-al-elegir>{SELECTOR}'
        '<button type="submit">Con marca</button></form>',
    )

    assert pagina.get_by_role("button", name="Sin marca").is_visible()
    _no_envia(pagina, lambda p: p.locator("#b").select_option(label="Dos"))
    # Control: en la misma página, el marcado sí oculta su botón.
    assert pagina.locator("button", has_text="Con marca").is_hidden()


# ───────────── El foco regresa al selector que envió ─────────────


def _con_tres_opciones(consulta) -> str:
    """El selector `a` de tres opciones, bajo una página de alto, y otro formulario marcado con un
    selector del mismo nombre."""
    opciones = "".join(
        f'<option value="{valor}"{" selected" if valor == _a(consulta) else ""}>{valor}</option>'
        for valor in ("1", "2", "3")
    )
    return "".join(
        f'<form method="get" data-recargar-al-elegir><label for="{id_}">A</label>'
        f'<select name="a" id="{id_}">{opciones}</select><button type="submit">Ver</button></form>'
        for id_ in ("otro", "a")
    ).replace("<form", '<div style="height: 2000px"></div><form', 1)


def test_cada_flecha_avanza_una_opcion_porque_el_foco_regresa_al_selector(navegador):
    pagina = _abrir_segun(navegador, _con_tres_opciones)
    pagina.locator("#a").focus()

    for opcion in ("2", "3"):
        with pagina.expect_navigation():
            pagina.keyboard.press("ArrowDown")
        assert _consulta(pagina) == {"a": [opcion]}
        expect(pagina.locator("#a")).to_be_focused()
        # La página nueva empieza arriba: el foco no la mueve.
        assert pagina.evaluate("[scrollY, document.body.scrollHeight > 2 * innerHeight]") == [
            0,
            True,
        ]


def test_solo_la_carga_que_sigue_al_selector_le_regresa_el_foco(navegador):
    pagina = _abrir_segun(navegador, _con_tres_opciones)
    elegir(pagina, "#a", etiqueta="2")
    expect(pagina.locator("#a")).to_be_focused()  # control

    pagina.reload()
    assert pagina.evaluate("document.activeElement.tagName") == "BODY"

    # Tampoco si el envío no llegó y la página se recarga.
    el_envio_no_llega(pagina)
    pagina.locator("#a").select_option(label="3")
    pagina.wait_for_timeout(300)
    pagina.reload()
    assert pagina.evaluate("document.activeElement.tagName") == "BODY"


# ───────────── Lo capturado en los demás formularios (ticket #659) ─────────────
#
# Antes de enviar, el script anota lo que se cambió en los demás formularios de la página y, en la
# carga que sigue, lo vuelve a poner. Estas páginas cambian con la consulta, como lo que pinta el
# servidor: `a` es lo que dice el selector.


def _a(consulta) -> str:
    return consulta.get("a", ["1"])[0]


def _el_selector(consulta, *, ver: str = "") -> str:
    """El formulario marcado, con el selector en lo que trae la consulta y `ver` antes del botón."""
    opciones = "".join(
        f'<option value="{valor}"{" selected" if valor == _a(consulta) else ""}>{texto}</option>'
        for valor, texto in (("1", "Uno"), ("2", "Dos"))
    )
    return (
        '<form method="get" data-recargar-al-elegir><label for="a">A</label>'
        f'<select name="a" id="a">{opciones}</select>{ver}<button type="submit">Ver</button></form>'
    )


def _valor(pagina, campo: str) -> str:
    return pagina.locator(campo).input_value()


CAPTURA = (
    '<form method="post" id="captura">'
    '<label for="t">T</label><input type="text" name="t" id="t">'
    '<label for="n">N</label><textarea name="n" id="n"></textarea>'
    '<label><input type="checkbox" name="c" value="si"> Casilla</label>'
    '<label><input type="radio" name="r" value="x" checked> Equis</label>'
    '<label><input type="radio" name="r" value="y"> Ye</label>'
    '<label for="s">S</label><select name="s" id="s">'
    '<option value="1">Uno</option><option value="2">Dos</option></select>'
    '<label for="quieto">Quieto</label><input type="text" name="quieto" id="quieto" value="igual">'
    '<label for="sin-nombre">Sin nombre</label><input type="search" id="sin-nombre">'
    '<button type="submit">Guardar</button></form>'
)


def _con_la_captura(consulta) -> str:
    return _el_selector(consulta) + CAPTURA


def test_lo_cambiado_en_otro_formulario_vuelve_en_la_pagina_nueva(navegador):
    """Un texto, un área, una casilla, un radio, un selector y un campo sin nombre (por su id)
    vuelven como se dejaron; lo no tocado, como lo pinta la página. Nada de eso viaja."""
    pagina = _abrir_segun(navegador, _con_la_captura)
    pagina.locator("#t").fill("cemento")
    pagina.locator("#n").fill("Para el firme")
    pagina.get_by_label("Casilla").check()
    pagina.get_by_label("Ye").check()
    pagina.locator("#s").select_option(label="Dos")
    pagina.locator("#sin-nombre").fill("mur")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _consulta(pagina) == {"a": ["2"]}
    assert _valor(pagina, "#t") == "cemento"
    assert _valor(pagina, "#n") == "Para el firme"
    assert pagina.get_by_label("Casilla").is_checked()
    assert pagina.get_by_label("Ye").is_checked()
    assert not pagina.get_by_label("Equis").is_checked()
    assert _valor(pagina, "#s") == "2"
    assert _valor(pagina, "#sin-nombre") == "mur"
    assert _valor(pagina, "#quieto") == "igual"


def test_se_avisa_con_input_y_change_en_cada_campo_que_vuelve(navegador):
    """Para que los scripts de la pantalla rehagan lo suyo; el que no se tocó no avisa."""
    avisos = """
      window.avisos = [];
      for (const tipo of ["input", "change"]) {
        document.addEventListener(tipo, (e) => avisos.push(tipo + " " + e.target.id), true);
      }
    """
    pagina = _abrir_segun(navegador, _con_la_captura, antes=avisos)
    pagina.locator("#t").fill("cemento")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _valor(pagina, "#t") == "cemento"
    assert pagina.evaluate("window.avisos") == ["input t", "change t"]


def test_un_campo_que_volvio_a_su_valor_de_origen_cuenta_como_no_tocado(navegador):
    """La página nueva propone otro texto: el campo que se tocó y se dejó como llegó la toma; el
    que se cambió, no."""

    def cuerpo(consulta):
        propuesto = "uno" if _a(consulta) == "1" else "tres"
        return _el_selector(consulta) + (
            f'<form method="post"><label for="t">T</label>'
            f'<input type="text" name="t" id="t" value="{propuesto}">'
            f'<label for="u">U</label><input type="text" name="u" id="u" value="{propuesto}">'
            "</form>"
        )

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#t").fill("dos")
    pagina.locator("#t").fill("uno")
    pagina.locator("#u").fill("cambio")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _valor(pagina, "#t") == "tres"
    # Control: lo cambiado sí vuelve en la misma carga.
    assert _valor(pagina, "#u") == "cambio"


def test_lo_que_vuelve_a_su_valor_de_origen_a_media_cadena_ya_no_se_recuerda(navegador):
    """En la página nueva, el texto y la casilla que volvieron se dejan como los pinta la página:
    cuentan como no tocados, y el siguiente cambio de selector ya no los trae."""
    pagina = _abrir_segun(navegador, _con_la_captura)
    pagina.locator("#t").fill("cemento")
    pagina.get_by_label("Casilla").check()
    pagina.locator("#n").fill("Para el firme")
    elegir(pagina, "#a", etiqueta="Dos")
    assert _valor(pagina, "#t") == "cemento"
    assert pagina.get_by_label("Casilla").is_checked()
    pagina.locator("#t").fill("")
    pagina.get_by_label("Casilla").uncheck()

    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#t") == ""
    assert not pagina.get_by_label("Casilla").is_checked()
    # Control: lo que sigue cambiado vuelve en la misma carga.
    assert _valor(pagina, "#n") == "Para el firme"


def test_ni_ocultos_ni_archivos_ni_contrasenas_ni_el_token_se_recuerdan(navegador):
    def cuerpo(consulta):
        return _el_selector(consulta) + (
            '<form method="post">'
            f'<input type="hidden" name="csrfmiddlewaretoken" value="token-{_a(consulta)}">'
            f'<input type="hidden" name="oculto" value="oculto-{_a(consulta)}">'
            '<label for="clave">Clave</label><input type="password" name="clave" id="clave">'
            '<label for="foto">Foto</label><input type="file" name="foto" id="foto">'
            '<label for="t">T</label><input type="text" name="t" id="t"></form>'
        )

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#clave").fill("secreto")
    pagina.locator("#foto").set_input_files(
        files=[{"name": "foto-del-muro.jpg", "mimeType": "image/jpeg", "buffer": b"jpg"}]
    )
    pagina.evaluate("document.querySelector('[name=oculto]').value = 'cambiado'")
    pagina.locator("#t").fill("cemento")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _valor(pagina, "#clave") == ""
    assert pagina.locator("#foto").evaluate("e => e.files.length") == 0
    assert _valor(pagina, "[name=oculto]") == "oculto-2"
    assert _valor(pagina, "[name=csrfmiddlewaretoken]") == "token-2"
    guardado = pagina.evaluate("JSON.stringify(sessionStorage)")
    for nunca in ("secreto", "foto-del-muro", "cambiado", "token-1"):
        assert nunca not in guardado
    # Control: lo recordado vive ahí, y el texto sí volvió.
    assert "cemento" in guardado
    assert _valor(pagina, "#t") == "cemento"


def test_dos_formularios_con_el_mismo_nombre_se_distinguen(navegador):
    def cuerpo(consulta):
        return _el_selector(consulta) + "".join(
            f'<form method="post"><label for="q{n}">Q{n}</label>'
            f'<input type="text" name="q" id="q{n}"></form>'
            for n in (1, 2)
        )

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#q2").fill("del segundo")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _valor(pagina, "#q1") == ""
    assert _valor(pagina, "#q2") == "del segundo"


def test_lo_de_un_formulario_que_no_se_recuerda_se_suelta(navegador):
    """El formulario marcado con data-no-recordar llega como lo pinta la página nueva."""

    def cuerpo(consulta):
        return _el_selector(consulta) + (
            '<form method="post" data-no-recordar><label><input type="checkbox" name="c" '
            'value="7"> Se suelta</label></form>'
            '<form method="post"><label><input type="checkbox" name="d" value="7"> Vuelve</label>'
            "</form>"
        )

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.get_by_label("Se suelta").check()
    pagina.get_by_label("Vuelve").check()

    elegir(pagina, "#a", etiqueta="Dos")

    # Control, y la espera: lo del otro formulario sí vuelve.
    expect(pagina.get_by_label("Vuelve")).to_be_checked()
    assert not pagina.get_by_label("Se suelta").is_checked()


def _con_nombre_solo_en_uno(consulta) -> str:
    """Con `a` en 1, la captura pide el nombre; con 2, no."""
    nombre = (
        '<label for="nombre">Nombre</label>'
        '<input type="text" name="nombre" id="nombre" value="Del proyecto">'
        if _a(consulta) == "1"
        else ""
    )
    return _el_selector(consulta) + (
        f'<form method="post">{nombre}<label for="t">T</label><input type="text" name="t" id="t">'
        "</form>"
    )


def test_un_campo_que_no_esta_en_la_pagina_nueva_vuelve_al_regresar(navegador):
    pagina = _abrir_segun(navegador, _con_nombre_solo_en_uno)
    pagina.locator("#nombre").fill("Urbanización etapa 2")

    elegir(pagina, "#a", etiqueta="Dos")
    assert pagina.locator("#nombre").count() == 0
    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == "Urbanización etapa 2"


def test_otra_carga_de_la_ruta_borra_lo_recordado_tambien_lo_que_no_esta_a_la_vista(navegador):
    """Entrar otra vez, sin el selector, olvida el nombre que la página con `a` en 2 no muestra."""
    pagina = _abrir_segun(navegador, _con_nombre_solo_en_uno)
    pagina.locator("#nombre").fill("Urbanización etapa 2")
    elegir(pagina, "#a", etiqueta="Dos")

    pagina.goto(f"{RUTA}?a=2")
    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == "Del proyecto"


def _anotado(pagina) -> str:
    """Lo que el script guardó en la pestaña."""
    return pagina.evaluate("JSON.stringify(sessionStorage)")


@pytest.mark.parametrize("otra_carga", ["recargar", "atras"])
def test_si_el_envio_no_llega_recargar_o_volver_con_atras_no_pone_lo_anotado(navegador, otra_carga):
    """Lo anotado es para la carga que sigue al envío del script. Si ese envío no llega (la carga
    se detuvo), recargar la página o volver a ella con «Atrás» la carga como sin JavaScript: lo
    capturado se pierde y lo anotado se olvida."""
    pagina = _abrir_segun(navegador, _con_la_captura)
    if otra_carga == "atras":
        pagina.goto(f"{RUTA}?a=2")
    pagina.locator("#t").fill("cemento")
    el_envio_no_llega(pagina)
    pagina.locator("#a").select_option(label="Dos" if otra_carga == "recargar" else "Uno")
    pagina.wait_for_timeout(300)
    # Control: lo anotado espera la página nueva.
    assert "cemento" in _anotado(pagina)

    if otra_carga == "recargar":
        pagina.reload()
    else:
        pagina.go_back()

    assert _valor(pagina, "#t") == ""
    assert "cemento" not in _anotado(pagina)


def test_lo_anotado_no_pasa_a_otra_ruta(navegador):
    """Un selector puede enviar a otra ruta (su botón lleva `formaction`): lo anotado es de la ruta
    de la página y no llena los campos del mismo nombre de la otra."""

    def cuerpo(consulta):
        a_otra = (
            '<form method="get" data-recargar-al-elegir><label for="b">B</label>'
            '<select name="b" id="b"><option value="1">Uno</option><option value="2">Dos</option>'
            f'</select><button type="submit" formaction="{RUTA}otra/">Ver</button></form>'
        )
        return _el_selector(consulta) + a_otra + CAPTURA

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#t").fill("cemento")
    elegir(pagina, "#a", etiqueta="Dos")
    # Control: en la misma ruta, vuelve.
    assert _valor(pagina, "#t") == "cemento"

    elegir(pagina, "#b", etiqueta="Dos")

    assert urlsplit(pagina.url).path == f"{RUTA}otra/"
    assert _valor(pagina, "#t") == ""


def test_tras_enviar_con_el_boton_lo_recordado_no_vuelve(navegador):
    """Solo la carga que sigue a un envío del script lo aplica: con «Ver», lo capturado se pierde
    como sin JavaScript, también lo que ya se había conservado."""

    def cuerpo(consulta):
        buscar = '<label for="q">Buscar</label><input type="search" name="q" id="q">'
        return _el_selector(consulta, ver=buscar) + CAPTURA

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#t").fill("cemento")
    elegir(pagina, "#a", etiqueta="Dos")
    # Control: elegir sí lo conserva.
    assert _valor(pagina, "#t") == "cemento"

    with pagina.expect_navigation(timeout=ESPERA):
        pagina.get_by_role("button", name="Ver").click()

    assert _consulta(pagina) == {"a": ["2"], "q": [""]}
    assert _valor(pagina, "#t") == ""


def test_un_texto_de_otro_formulario_marcado_vuelve_tras_la_recarga(navegador):
    """Al cargar, el script regresa los formularios marcados a lo que trae la página («Atrás»):
    lo recordado se pone después."""

    def cuerpo(consulta):
        return _el_selector(consulta) + (
            '<form method="get" data-recargar-al-elegir><label for="b">B</label>'
            '<select name="b" id="b"><option value="1">Uno</option><option value="2">Dos</option>'
            '</select><label for="q">Buscar</label><input type="search" name="q" id="q">'
            '<button type="submit">Buscar</button></form>'
        )

    pagina = _abrir_segun(navegador, cuerpo)
    pagina.locator("#q").fill("cemento")

    elegir(pagina, "#a", etiqueta="Dos")

    assert _consulta(pagina) == {"a": ["2"]}
    assert _valor(pagina, "#q") == "cemento"


# ───────────── La captura que volvió con su error (ticket #700) ─────────────
#
# Un formulario con data-trae-lo-mandado es una captura que volvió con su error: trae lo que se
# mandó. Al cambiar un selector, todo lo suyo se anota, cambiado o no; nunca lo oculto, los
# archivos, las contraseñas ni el token. La página que llega tras el cambio ya no trae la marca, y
# ahí vale la regla de #659. Sin `a` en la consulta, la página es la de la captura con su error;
# con `a`, sin él.


def _con_su_error(consulta) -> bool:
    return "a" not in consulta


def _checked_si(marcado: bool) -> str:
    return " checked" if marcado else ""


def _captura_con_su_error(consulta) -> str:
    """La primera captura, con su error, trae lo mandado: «cemento», «Casilla» marcada, «Otra
    casilla» sin marcar, «Ye» y ningún «Turno». Sin error, la página pinta lo suyo: el texto vacío,
    «Casilla» sin marcar, «Otra casilla» marcada, «Equis» y «Mañana». La segunda captura, sin la
    marca, propone «uno» con `a` en 1 y «tres» con 2."""
    error = _con_su_error(consulta)
    texto = "cemento" if error else ""
    propuesto = "uno" if _a(consulta) == "1" else "tres"
    return (
        f'<form method="post" id="captura"{f" {TRAE_LO_MANDADO}" if error else ""}>'
        f'<label for="t">T</label><input type="text" name="t" id="t" value="{texto}">'
        f'<label><input type="checkbox" name="c" value="si"{_checked_si(error)}> Casilla</label>'
        f'<label><input type="checkbox" name="o" value="si"{_checked_si(not error)}>'
        " Otra casilla</label>"
        f'<label><input type="radio" name="r" value="x"{_checked_si(not error)}> Equis</label>'
        f'<label><input type="radio" name="r" value="y"{_checked_si(error)}> Ye</label>'
        "<fieldset><legend>Turno</legend>"
        f'<label><input type="radio" name="turno" value="m"{_checked_si(not error)}> Mañana</label>'
        '<label><input type="radio" name="turno" value="t"> Tarde</label></fieldset>'
        '<button type="submit">Guardar</button></form>'
        '<form method="post"><label for="u">U</label>'
        f'<input type="text" name="u" id="u" value="{propuesto}"></form>'
    )


def _con_la_captura_que_volvio(consulta) -> str:
    return _el_selector(consulta) + _captura_con_su_error(consulta)


def _lo_de_la_captura(pagina) -> dict:
    """Lo que dice la primera captura: su texto y qué casillas y radios están marcados."""
    marcados = {
        etiqueta: pagina.get_by_label(etiqueta, exact=True).is_checked()
        for etiqueta in ("Casilla", "Otra casilla", "Equis", "Ye", "Mañana", "Tarde")
    }
    return {"T": _valor(pagina, "#t"), **marcados}


LO_MANDADO = {
    "T": "cemento",
    "Casilla": True,
    "Otra casilla": False,
    "Equis": False,
    "Ye": True,
    "Mañana": False,
    "Tarde": False,
}


def test_en_la_captura_que_volvio_con_su_error_cambiar_el_selector_conserva_lo_que_trae(
    navegador,
):
    """Sin tocar nada: lo que trae la captura con su error no es lo que pinta la página nueva, y
    vuelve igual."""
    pagina = _abrir_segun(navegador, _con_la_captura_que_volvio)
    assert _lo_de_la_captura(pagina) == LO_MANDADO
    assert _valor(pagina, "#u") == "uno"

    elegir(pagina, "#a", etiqueta="Dos")

    assert _consulta(pagina) == {"a": ["2"]}
    assert _lo_de_la_captura(pagina) == LO_MANDADO
    # Control: en la misma página, la captura sin la marca y no tocada dice lo que pinta la nueva.
    assert _valor(pagina, "#u") == "tres"


def test_en_la_captura_que_volvio_con_su_error_lo_cambiado_tambien_se_conserva(navegador):
    pagina = _abrir_segun(navegador, _con_la_captura_que_volvio)
    pagina.locator("#t").fill("cemento gris")
    pagina.get_by_label("Tarde", exact=True).check()

    elegir(pagina, "#a", etiqueta="Dos")

    assert _lo_de_la_captura(pagina) == {**LO_MANDADO, "T": "cemento gris", "Tarde": True}


def test_lo_que_trae_la_captura_que_volvio_con_su_error_sigue_tras_dos_cambios(navegador):
    """La página que llega tras el primer cambio ya no trae la marca: lo conservado cuenta ahí como
    cambiado contra lo que ella pinta, y el segundo cambio lo vuelve a traer."""
    pagina = _abrir_segun(navegador, _con_la_captura_que_volvio)
    elegir(pagina, "#a", etiqueta="Dos")
    assert pagina.locator(f"[{TRAE_LO_MANDADO}]").count() == 0

    elegir(pagina, "#a", etiqueta="Uno")

    assert _consulta(pagina) == {"a": ["1"]}
    assert _lo_de_la_captura(pagina) == LO_MANDADO
    assert _valor(pagina, "#u") == "uno"


def test_en_la_captura_que_volvio_con_su_error_lo_que_nunca_se_recuerda_sigue_fuera(navegador):
    """La captura con su error trae el token «token-0», el oculto «oculto-0» y la contraseña
    «secreto»; la página nueva, «token-2» y «oculto-2»."""

    def cuerpo(consulta):
        error = _con_su_error(consulta)
        cual = "0" if error else _a(consulta)
        return _el_selector(consulta) + (
            f'<form method="post"{f" {TRAE_LO_MANDADO}" if error else ""}>'
            f'<input type="hidden" name="csrfmiddlewaretoken" value="token-{cual}">'
            f'<input type="hidden" name="oculto" value="oculto-{cual}">'
            '<label for="clave">Clave</label>'
            f'<input type="password" name="clave" id="clave" value="{"secreto" if error else ""}">'
            '<label for="foto">Foto</label><input type="file" name="foto" id="foto">'
            '<label for="t">T</label>'
            f'<input type="text" name="t" id="t" value="{"cemento" if error else ""}"></form>'
        )

    pagina = _abrir_segun(navegador, cuerpo)
    assert _valor(pagina, "#clave") == "secreto"

    elegir(pagina, "#a", etiqueta="Dos")

    assert _valor(pagina, "[name=csrfmiddlewaretoken]") == "token-2"
    assert _valor(pagina, "[name=oculto]") == "oculto-2"
    assert _valor(pagina, "#clave") == ""
    guardado = _anotado(pagina)
    for nunca in ("token-0", "oculto-0", "secreto"):
        assert nunca not in guardado
    # Control: lo que sí se recuerda volvió y vive en la pestaña.
    assert _valor(pagina, "#t") == "cemento"
    assert "cemento" in guardado


def test_desde_la_captura_que_volvio_con_su_error_ver_no_trae_lo_mandado(navegador):
    """Con un buscador junto al selector, «Ver» se queda a la vista: enviar con él no anota, y la
    página nueva llega como la pinta."""

    def cuerpo(consulta):
        buscar = '<label for="q">Buscar</label><input type="search" name="q" id="q">'
        return _el_selector(consulta, ver=buscar) + _captura_con_su_error(consulta)

    pagina = _abrir_segun(navegador, cuerpo)
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.get_by_role("button", name="Ver").click()

    assert _consulta(pagina) == {"a": ["1"], "q": [""]}
    assert _valor(pagina, "#t") == ""
    assert not pagina.get_by_label("Casilla", exact=True).is_checked()

    # Control: desde la misma página con el error, elegir sí trae lo mandado.
    pagina.goto(RUTA)
    assert _valor(pagina, "#t") == "cemento"
    elegir(pagina, "#a", etiqueta="Dos")
    assert _valor(pagina, "#t") == "cemento"
    assert pagina.get_by_label("Casilla", exact=True).is_checked()


# ───────────── La cadena sigue tras otro rechazo (ticket #741) ─────────────
#
# La carga que trae una captura marcada y llega por un envío no olvida lo anotado, ni lo pone: la
# página ya trae lo que se mandó. Cualquier otra carga olvida, como hoy. Con `a` en 1, la captura
# trae «Nombre» (vacío); con 2, no. La primera página es la de la captura con su error; enviar la
# captura la regresa con la marca o sin ella, según `marcada`.


def _captura_que_vuelve(*, marcada: bool):
    def cuerpo(consulta) -> str:
        a = _a(consulta)
        con_marca = "a" not in consulta or ("enviada" in consulta and marcada)
        nombre = (
            '<label for="nombre">Nombre</label><input type="text" name="nombre" id="nombre">'
            if a == "1"
            else ""
        )
        return _el_selector(consulta) + (
            f'<form method="post" action="?a={a}&amp;enviada=si" id="captura"'
            f"{f' {TRAE_LO_MANDADO}' if con_marca else ''}>"
            f'{nombre}<label for="t">T</label><input type="text" name="t" id="t">'
            '<button type="submit">Guardar</button></form>'
        )

    return cuerpo


def _marcada(pagina) -> bool:
    return pagina.locator(f"#captura[{TRAE_LO_MANDADO}]").count() == 1


def _norte_y_a_dos(navegador, *, marcada: bool):
    """Con A en Uno y la captura marcada, «Nombre» «Norte»; elige Dos, que no trae «Nombre»."""
    pagina = _abrir_segun(navegador, _captura_que_vuelve(marcada=marcada))
    assert _marcada(pagina)
    assert _valor(pagina, "#nombre") == ""
    pagina.locator("#nombre").fill("Norte")
    elegir(pagina, "#a", etiqueta="Dos")
    assert pagina.locator("#nombre").count() == 0
    return pagina


def _enviar_la_captura(pagina) -> None:
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.get_by_role("button", name="Guardar").click()
    assert _consulta(pagina) == {"a": ["2"], "enviada": ["si"]}


def test_la_captura_que_vuelve_otra_vez_marcada_no_olvida_lo_conservado(navegador):
    pagina = _norte_y_a_dos(navegador, marcada=True)
    _enviar_la_captura(pagina)
    assert _marcada(pagina)
    assert pagina.locator("#nombre").count() == 0

    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == "Norte"


def test_la_captura_que_vuelve_sin_la_marca_olvida_lo_conservado(navegador):
    pagina = _norte_y_a_dos(navegador, marcada=False)
    _enviar_la_captura(pagina)
    assert not _marcada(pagina)

    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == ""


def test_recargar_en_lugar_de_enviar_la_captura_olvida_lo_conservado(navegador):
    pagina = _norte_y_a_dos(navegador, marcada=True)
    # Control: lo conservado espera en la pestaña.
    assert "Norte" in _anotado(pagina)

    pagina.reload()
    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == ""


def test_recargar_la_captura_que_volvio_marcada_olvida_lo_conservado(navegador):
    """La carga que trae la marca pero llega por recargar, no por un envío, olvida."""
    pagina = _norte_y_a_dos(navegador, marcada=True)
    _enviar_la_captura(pagina)
    # Control: tras el envío, lo conservado sigue en la pestaña.
    assert "Norte" in _anotado(pagina)

    pagina.reload()
    assert _marcada(pagina)
    assert pagina.evaluate("performance.getEntriesByType('navigation')[0].type") == "reload"
    elegir(pagina, "#a", etiqueta="Uno")

    assert _valor(pagina, "#nombre") == ""
