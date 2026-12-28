"""Toda emergente (`popover`) dice qué es y cómo se llama: un `<div popover>` a secas es, para un
lector de pantalla, un grupo sin nombre. La que lleva una acción con su título es un diálogo
(`role="dialog"`) con el nombre de ese título: `aria-labelledby` al `id` de un encabezado suyo, en
la misma plantilla. La hoja del menú es navegación: un `nav` con `aria-label`.

La guarda lee las plantillas (no las de `.claude`, que guarda los worktrees de los agentes, ni las
de `docs`) y compara el `aria-labelledby` con el `id` como están escritos: en un ciclo, los dos
llevan la misma expresión (`cambiar-{{ renglon.pk }}-titulo`), y así cada renglón nombra la suya.

Al abrirse, el foco cae donde se sigue: en su primer campo o, si no pide nada, en «Volver»
(`autofocus`, sin JavaScript). Sin él, el teclado se queda en el botón que la abrió."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

# Lo oculto (`.claude`, `.venv`, `.git`, `.impeccable`) y `node_modules` los poda el recorrido
# común.
_FUERA = {"docs", "staticfiles"}
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)
_ETIQUETA = re.compile(
    r"<(?P<etiqueta>[a-z][a-z0-9]*)\b(?P<atributos>(?:[^<>\"']|\"[^\"]*\"|'[^']*')*)>"
)
_VALOR = re.compile(r"\"[^\"]*\"|'[^']*'")
_POPOVER = re.compile(r"(?<![-\w])popover(?![-\w])")
_ATRIBUTO = re.compile(r"([a-z][-a-z]*)=\"([^\"]*)\"")


def _emergentes(plantilla: str) -> list[re.Match]:
    """Las etiquetas de apertura con el atributo `popover` (no `popovertarget`, ni la palabra
    dentro de un valor), sin las comentadas."""
    return [
        abre
        for abre in _ETIQUETA.finditer(_COMENTARIOS.sub("", plantilla))
        if _POPOVER.search(_VALOR.sub('""', abre["atributos"]))
    ]


def sin_anunciar(plantilla: str) -> list[str]:
    """Las emergentes de la plantilla que no dicen qué son o cómo se llaman: de cada una, su
    etiqueta de apertura y lo que le falta. Lo suyo llega hasta donde abre la siguiente."""
    abren = _emergentes(plantilla)
    faltan = []
    for abre, siguiente in zip(abren, [*abren[1:], None], strict=False):
        suyo = abre.string[abre.end() : siguiente.start() if siguiente else None]
        falta = _lo_que_falta(abre["etiqueta"], dict(_ATRIBUTO.findall(abre["atributos"])), suyo)
        if falta:
            faltan.append(f"{abre[0]}: {falta}")
    return faltan


def _lo_que_falta(etiqueta: str, atributos: dict[str, str], suyo: str) -> str | None:
    if etiqueta == "nav":
        return None if atributos.get("aria-label") else "es navegación sin aria-label"
    if etiqueta != "dialog" and atributos.get("role") != "dialog":
        return 'no es un diálogo (role="dialog") ni un nav'
    titulo = atributos.get("aria-labelledby")
    if not titulo:
        return "es un diálogo sin aria-labelledby"
    if not re.search(rf"<h[1-6]\b[^>]*\sid=\"{re.escape(titulo)}\"", suyo):
        return f"su aria-labelledby dice «{titulo}» y ningún encabezado suyo lleva ese id"
    return None


_SE_LLENA = re.compile(r"<(?:input|select|textarea)\b(?![^>]*type=\"hidden\")[^>]*>")
_BOTON = re.compile(r"<button\b[^>]*>")


def sin_foco(plantilla: str) -> list[str]:
    """Los diálogos emergentes de la plantilla que al abrirse no llevan el foco a su primer campo
    o, sin campos, a «Volver» (el botón que los cierra), con lo que les pasa."""
    abren = _emergentes(plantilla)
    faltan = []
    for abre, siguiente in zip(abren, [*abren[1:], None], strict=False):
        if abre["etiqueta"] == "nav":
            continue
        suyo = abre.string[abre.end() : siguiente.start() if siguiente else None]
        suyo = suyo[: _su_cierre(suyo)]
        campos = _SE_LLENA.findall(suyo)
        cierran = [b for b in _BOTON.findall(suyo) if 'popovertargetaction="hide"' in b]
        espera = (campos or cierran or [""])[0]
        con_foco = re.findall(r"<[a-z]+\b[^>]*\sautofocus\b[^>]*>", suyo)
        if con_foco != [espera]:
            faltan.append(f"{abre[0]}: el foco va en {espera or 'nada'} y lo lleva {con_foco}")
    return faltan


def _su_cierre(suyo: str) -> int:
    """Dónde cierra la emergente, que es un `<div>`, en lo que sigue a su etiqueta de apertura."""
    abiertos = 1
    for div in re.finditer(r"<(/?)div\b", suyo):
        abiertos += -1 if div[1] else 1
        if not abiertos:
            return div.start()
    return len(suyo)


def _plantillas() -> dict[str, str]:
    return {
        ruta.relative_to(RAIZ).as_posix(): ruta.read_text(encoding="utf-8")
        for ruta in archivos("*.html", _FUERA)
        if "templates" in ruta.parts
    }


def test_toda_emergente_dice_que_es_y_como_se_llama():
    plantillas = _plantillas()
    faltan = [
        f"{nombre}: {falta}"
        for nombre, texto in sorted(plantillas.items())
        for falta in sin_anunciar(texto)
    ]

    # Control: la guarda sí recorre las plantillas que llevan emergentes y las reconoce, la del
    # menú y las que se repiten por renglón.
    con_emergente = {nombre for nombre, texto in plantillas.items() if _emergentes(texto)}
    assert {"templates/base.html", "compras/templates/compras/requisicion.html"} <= con_emergente
    assert not faltan, "Emergentes que no se anuncian:\n" + "\n".join(faltan)


def test_toda_emergente_abre_con_el_foco_en_su_campo_o_en_volver():
    plantillas = _plantillas()
    faltan = [
        f"{nombre}: {falta}"
        for nombre, texto in sorted(plantillas.items())
        for falta in sin_foco(texto)
    ]

    assert not faltan, "Emergentes que abren sin el foco en su lugar:\n" + "\n".join(faltan)


def test_la_guarda_reconoce_la_emergente_que_abre_sin_el_foco_en_su_lugar():
    abre = '<div id="cerrar" popover role="dialog">'
    volver = (
        '<button type="button" popovertarget="cerrar" popovertargetaction="hide">Volver</button>'
    )
    enfocado = volver.replace(">Volver", " autofocus>Volver")
    motivo = '<input type="text" name="motivo">'
    motivo_enfocado = '<input type="text" name="motivo" autofocus>'

    assert sin_foco(f"{abre}{motivo}{volver}</div>")
    assert sin_foco(f"{abre}{motivo}{enfocado}</div>")  # con campo, el foco va en el campo
    assert sin_foco(f"{abre}{volver}</div>")
    assert sin_foco(f"{abre}{volver}</div>{enfocado}")  # el de afuera no cuenta
    assert sin_foco(f'{abre}<button type="submit" autofocus>Quitar</button>{volver}</div>')

    assert not sin_foco(f"{abre}{motivo_enfocado}{volver}</div>{motivo}")
    assert not sin_foco(f"{abre}<div>{enfocado}</div></div>")
    assert not sin_foco('<nav id="menu" popover aria-label="Menú"></nav>')


def test_la_guarda_reconoce_la_emergente_que_no_se_anuncia():
    """El control positivo: marca la que no dice qué es, la que no se llama y la que apunta a un
    título que no es suyo; y deja pasar el diálogo con su título y el menú con su nombre."""
    titulo = '<form method="post"><h2 id="cerrar-pedido-titulo">Cerrar con faltante</h2></form>'
    abre = '<div id="cerrar-pedido" popover role="dialog" aria-labelledby="cerrar-pedido-titulo">'

    assert sin_anunciar(f'<div id="cerrar-pedido" class="emergente" popover>{titulo}</div>')
    assert sin_anunciar(f'<div id="cerrar-pedido" popover role="dialog">{titulo}</div>')
    assert sin_anunciar(f"{abre}<h2>Cerrar con faltante</h2></div>")
    # El título que va antes, o el de la emergente que sigue, no es el suyo.
    assert sin_anunciar(f"{titulo}{abre}</div>")
    assert len(sin_anunciar(f"{abre}</div>{abre}{titulo}</div>")) == 1
    assert sin_anunciar('<nav id="menu" class="menu" popover></nav>')

    assert not sin_anunciar(f"{abre}{titulo}</div>")
    # En un ciclo, la misma expresión en los dos lados.
    assert not sin_anunciar(
        '<div id="cambiar-{{ renglon.pk }}" popover role="dialog"'
        ' aria-labelledby="cambiar-{{ renglon.pk }}-titulo">'
        '<h2 id="cambiar-{{ renglon.pk }}-titulo">{{ renglon.insumo.descripcion }}</h2></div>'
    )
    assert not sin_anunciar('<nav id="menu" class="menu" popover aria-label="Menú"></nav>')
    # Ni el botón que la abre, ni una clase con ese nombre, ni una comentada son emergentes.
    assert not sin_anunciar('<button type="button" popovertarget="cerrar-pedido">Cerrar</button>')
    assert not sin_anunciar('<div class="popover"></div>')
    assert not sin_anunciar('{# <div id="vieja" popover></div> #}')
