"""Lo que lee `tests/recargar_al_elegir.py` en el HTML: los botones de los formularios con
`data-recargar-al-elegir` y lo que los oculta."""

from tests.recargar_al_elegir import (
    PREGUNTA,
    BotonDelSelector,
    botones_del_selector,
    carga_el_script,
)


def test_da_el_boton_del_formulario_marcado_con_su_texto_y_su_tipo():
    html = (
        '<form method="get"><select name="a"></select><button type="submit">Otro</button></form>'
        '<form method="get" data-recargar-al-elegir><label>Cuadre</label><select name="b">'
        '<option value="">Todos</option></select><input type="hidden" name="c" value="1">'
        '<button type="submit" class="boton"> Ver\n </button></form>'
    )

    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]


def test_dice_que_lo_oculta_un_contenedor_oculto_el_atributo_hidden_o_un_style():
    html = (
        '<div style="display: none"><form data-recargar-al-elegir>'
        '<span hidden><button type="submit">Uno</button></span>'
        '<button type="submit" style="visibility:hidden">Dos</button>'
        '<button type="submit" hidden>Tres</button></form></div>'
    )

    assert botones_del_selector(html) == [
        BotonDelSelector("Uno", "submit", ["div", "span"]),
        BotonDelSelector("Dos", "submit", ["div", "button"]),
        BotonDelSelector("Tres", "submit", ["div", "button"]),
    ]


def test_un_campo_oculto_no_oculta_el_boton_que_le_sigue():
    html = (
        '<form data-recargar-al-elegir><input type="hidden" name="a" value="1" hidden>'
        '<button type="submit">Ver</button></form>'
    )

    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]


def test_da_los_botones_que_son_del_formulario_marcado_por_el_atributo_form():
    """Como en Existencias: el formulario marcado va vacío y oculto, y sus botones están fuera,
    cada uno en su renglón. Lo que los oculta es lo que los contiene, no el formulario."""
    html = (
        '<form id="ver-en" method="get" hidden data-recargar-al-elegir></form>'
        '<form id="otro" method="get"></form>'
        '<table><tr><td><select name="u-1" form="ver-en"></select>'
        '<button type="submit" form="ver-en" formaction="#insumo-1">Ver</button></td></tr>'
        '<tr hidden><td><button type="submit" form="ver-en">Oculto</button></td></tr>'
        '<tr><td><button type="submit" form="otro">De otro</button></td></tr></table>'
        '<form data-recargar-al-elegir><button type="submit" form="otro">Dentro, de otro</button>'
        '<button type="submit">Suyo</button></form>'
    )

    assert botones_del_selector(html) == [
        BotonDelSelector("Ver", "submit", []),
        BotonDelSelector("Oculto", "submit", ["tr"]),
        BotonDelSelector("Suyo", "submit", []),
    ]


def test_con_otra_marca_da_los_botones_de_los_formularios_que_la_llevan():
    html = (
        '<form method="get" data-recargar-al-elegir><button type="submit">Recarga</button></form>'
        '<form method="get" data-preguntar-al-elegir="cambiar"><select name="lote"></select>'
        '<button type="submit" hidden>Pregunta</button></form>'
    )

    assert botones_del_selector(html, marca=PREGUNTA) == [
        BotonDelSelector("Pregunta", "submit", ["button"])
    ]
    # Control: sin decirla, la de siempre.
    assert botones_del_selector(html) == [BotonDelSelector("Recarga", "submit", [])]


def test_reconoce_el_script_diferido():
    assert carga_el_script('<script src="/static/js/recargar-al-elegir.js" defer></script>')
    assert carga_el_script('<script src="/static/js/recargar-al-elegir.4f2a.js" defer></script>')
    assert not carga_el_script('<script src="/static/js/tablas.js" defer></script>')
    assert not carga_el_script('<script src="/static/js/recargar-al-elegir.js"></script>')
