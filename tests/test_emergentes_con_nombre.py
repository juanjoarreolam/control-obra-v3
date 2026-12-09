"""Toda emergente (`popover`) dice qué es y cómo se llama: un `<div popover>` a secas es, para un
lector de pantalla, un grupo sin nombre. La que lleva una acción con su título es un diálogo
(`role="dialog"`) con el nombre de ese título: `aria-labelledby` al `id` de un encabezado suyo, en
la misma plantilla. La hoja del menú es navegación: un `nav` con `aria-label`.

La guarda lee las plantillas (no las de `.claude`, que guarda los worktrees de los agentes, ni las
de `docs`) y compara el `aria-labelledby` con el `id` como están escritos: en un ciclo, los dos
llevan la misma expresión (`cambiar-{{ renglon.pk }}-titulo`), y así cada renglón nombra la suya."""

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
