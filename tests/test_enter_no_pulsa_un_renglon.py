"""Enter en un campo envía el formulario con su primer botón de envío, en el orden del HTML. Si ese
botón es el de un renglón («Quitar», «Todo al 100 hasta esta partida»), Enter hace en el primer
renglón algo que nadie pidió. El formulario con renglones lleva antes otro: su «Guardar» escondido
(`almacen/conteo.html`) o uno deshabilitado, con el que Enter no manda nada
(`presupuesto/partidas.html`).

Se vigila el formulario con algún campo donde Enter envía: el de escribir, la casilla o la opción, o
el que pinta Django (`{{ form.nombre }}`). El que solo lleva botones o listas no lo envía Enter.

La guarda lee cada plantilla con lo que incluye por su nombre y reparte sus botones entre sus
formularios, también los que apuntan a uno desde fuera (`form="…"`, comparado como está escrito).
Un botón es de un renglón si va en un ciclo (`{% for %}`) en el que no va su formulario. No sigue
la inclusión con el nombre en una variable ni sabe qué rama de un `{% if %}` se pinta: el botón
escondido va con la misma condición que los de los renglones."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

_FUERA = {"docs", "staticfiles"}
_COMENTARIOS = re.compile(
    r"\{%\s*comment\b[^%]*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}|<!--.*?-->", re.S
)
_PIEZA = re.compile(
    r"\{%\s*(?P<ciclo>for|endfor)\b.*?%\}"
    r"|\{%\s*include\s+\"(?P<incluida>[^\"]+)\".*?%\}"
    r"|</(?P<cierra>form)\s*>"
    r"|\{\{\s*(?P<variable>[\w.]+)[^}]*\}\}"
    r"|<(?P<etiqueta>[a-z][a-z0-9]*)\b"
    r"(?P<atributos>(?:\{%.*?%\}|\{\{.*?\}\}|\"[^\"]*\"|'[^']*'|[^<>\"'])*)>",
    re.S,
)
# El campo que pinta Django: `form.nombre`, `fila.form.nombre`, `campo`, `renglon.campo`.
_DE_DJANGO = re.compile(r"(?:\w+\.)*(?:form(?:\.(?!non_field_errors|token|media)\w+)?|campo)")
_NO_LO_ENVIA_ENTER = {"hidden", "button", "reset", "file", "submit", "image"}
_ATRIBUTO = re.compile(r"(?<![-\w])([a-z][-a-z]*)=\"([^\"]*)\"")


class _Boton(NamedTuple):
    """Un botón de envío."""

    lugar: int  # el de su pieza en la plantilla: el orden del HTML
    etiqueta: str  # la que lo abre, completa
    ciclos: tuple[int, ...]  # en los que va


@dataclass
class _Formulario:
    ciclos: tuple[int, ...]
    con_campo: bool = False  # ¿lleva algún campo donde Enter envía?
    botones: list[_Boton] = field(default_factory=list)  # en el orden del HTML


def _piezas(texto: str, plantillas: dict[str, str], dentro_de: tuple[str, ...] = ()):
    """Las piezas de la plantilla en su orden, con las de cada una que incluye en su lugar."""
    for pieza in _PIEZA.finditer(_COMENTARIOS.sub("", texto)):
        incluida = pieza["incluida"]
        if incluida is None:
            yield pieza
        elif incluida in plantillas and incluida not in dentro_de:
            yield from _piezas(plantillas[incluida], plantillas, (*dentro_de, incluida))


def _formularios(texto: str, plantillas: dict[str, str]) -> list[_Formulario]:
    """Los de la plantilla, cada uno con sus botones de envío."""
    todos: list[_Formulario] = []
    por_id: dict[str, _Formulario] = {}
    de_fuera: dict[str, list[_Boton]] = {}  # los botones con `form`, antes de saber de quién son
    campos_de_fuera: set[str] = set()  # el `form` de cada campo que lo lleva
    ciclos: list[int] = []
    abierto = None
    for lugar, pieza in enumerate(_piezas(texto, plantillas)):
        if pieza["ciclo"] == "for":
            ciclos.append(lugar)
        elif pieza["ciclo"]:
            if ciclos:
                ciclos.pop()
        elif pieza["cierra"]:
            abierto = None
        elif pieza["variable"]:
            if abierto is not None and _DE_DJANGO.fullmatch(pieza["variable"]):
                abierto.con_campo = True
        else:
            atributos = dict(_ATRIBUTO.findall(pieza["atributos"]))
            if pieza["etiqueta"] == "form":
                abierto = _Formulario(tuple(ciclos))
                todos.append(abierto)
                if "id" in atributos:
                    por_id[atributos["id"]] = abierto
            elif _envia(pieza["etiqueta"], atributos):
                boton = _Boton(lugar, pieza[0], tuple(ciclos))
                if "form" in atributos:
                    de_fuera.setdefault(atributos["form"], []).append(boton)
                elif abierto is not None:
                    abierto.botones.append(boton)
            elif pieza["etiqueta"] == "input" and (
                atributos.get("type", "text") not in _NO_LO_ENVIA_ENTER
            ):
                if "form" in atributos:
                    campos_de_fuera.add(atributos["form"])
                elif abierto is not None:
                    abierto.con_campo = True
    for suyo in campos_de_fuera & por_id.keys():
        por_id[suyo].con_campo = True
    for suyo, botones in de_fuera.items():
        if suyo in por_id:
            por_id[suyo].botones += botones
    for formulario in todos:
        formulario.botones.sort(key=lambda boton: boton.lugar)  # los de fuera, en su lugar
    return todos


def _envia(etiqueta: str, atributos: dict[str, str]) -> bool:
    if etiqueta == "button":
        return atributos.get("type", "submit") == "submit"
    return etiqueta == "input" and atributos.get("type") in {"submit", "image"}


def de_un_renglon(texto: str, plantillas: dict[str, str] | None = None) -> list[str]:
    """El primer botón de envío de cada formulario de la plantilla con algún campo, si es el de un
    renglón: el que pulsa Enter."""
    return [
        boton.etiqueta
        for formulario in _formularios(texto, plantillas or {})
        if formulario.con_campo
        for boton in formulario.botones[:1]
        if len(boton.ciclos) > len(formulario.ciclos)
    ]


def _plantillas() -> dict[str, str]:
    """Cada plantilla por el nombre con que se incluye."""
    return {
        ruta.as_posix().rpartition("/templates/")[2]: ruta.read_text(encoding="utf-8")
        for ruta in archivos("*.html", _FUERA)
        if "templates" in ruta.relative_to(RAIZ).parts
    }


def test_enter_no_pulsa_el_boton_de_un_renglon():
    plantillas = _plantillas()

    # Control: recorre las pantallas con botones por renglón, y ve los suyos.
    for nombre in (
        "avance/saldo_lote.html",
        "compras/agregar_por_insumo_cantidades.html",
        "almacen/conteo.html",
        "presupuesto/partidas.html",
    ):
        assert any(
            len(f.botones) > 1 and f.con_campo and any(b.ciclos != f.ciclos for b in f.botones)
            for f in _formularios(plantillas[nombre], plantillas)
        ), nombre

    hallados = [
        f"{nombre}: {boton}"
        for nombre, texto in sorted(plantillas.items())
        for boton in de_un_renglon(texto, plantillas)
    ]
    assert not hallados, "Enter pulsa el botón de un renglón:\n" + "\n".join(hallados)


CAMPO = '<input type="text" name="cantidad">'
QUITAR = '<button type="submit" name="quitar" value="{{ r.pk }}">'  # se lee su etiqueta que abre
GUARDAR = '<button type="submit">Guardar</button>'
RENGLONES = "{% for r in renglones %}" + CAMPO + QUITAR + "{% endfor %}"


def test_la_guarda_reconoce_el_formulario_que_empieza_por_el_boton_de_un_renglon():
    mal = f'<form method="post">{RENGLONES}{GUARDAR}</form>'
    assert de_un_renglon(mal) == [QUITAR]
    # Sin `type`, un botón también envía.
    sin_tipo = QUITAR.replace(' type="submit"', "")
    assert de_un_renglon(mal.replace(QUITAR, sin_tipo)) == [sin_tipo]
    # Un comentario no defiende, y el atributo con una etiqueta de Django no esconde el botón.
    assert de_un_renglon(mal.replace("<form", "{# " + GUARDAR + " #}<form"))
    con_si = QUITAR.replace("value", '{% if r.pk > 1 %}class="x"{% endif %} value')
    assert de_un_renglon(mal.replace(QUITAR, con_si)) == [con_si]

    assert not de_un_renglon(f'<form method="post">{GUARDAR}{RENGLONES}</form>')
    # El deshabilitado: Enter no manda nada.
    assert not de_un_renglon(
        f'<form method="post"><button type="submit" disabled hidden></button>{RENGLONES}</form>'
    )
    # El que solo abre algo no envía.
    solo_abre = QUITAR.replace('"submit"', '"button"')
    assert not de_un_renglon(mal.replace(QUITAR, solo_abre))
    # Sin ningún campo, Enter no lo envía; con el que pinta Django, sí.
    sin_campo = mal.replace(CAMPO, '<input type="hidden" name="r"><select name="s"></select>')
    assert not de_un_renglon(sin_campo)
    assert de_un_renglon(sin_campo.replace("<select", "{{ form.motivo }}<select")) == [QUITAR]
    assert not de_un_renglon(sin_campo.replace("<select", "{{ form.token }}<select"))
    # Un formulario por renglón: su botón es el suyo.
    assert not de_un_renglon(
        "{% for r in renglones %}<form>" + CAMPO + QUITAR + GUARDAR + "</form>{% endfor %}"
    )


def test_la_guarda_sigue_lo_que_se_incluye_y_los_botones_de_fuera():
    plantillas = {"_renglon.html": CAMPO + QUITAR, "_guardar.html": GUARDAR}
    incluye = '{% for r in renglones %}{% include "_renglon.html" with r=r %}{% endfor %}'
    assert de_un_renglon(f"<form>{incluye}{GUARDAR}</form>", plantillas) == [QUITAR]
    assert not de_un_renglon(
        '<form>{% include "_guardar.html" %}' + incluye + "</form>", plantillas
    )

    de_fuera = GUARDAR.replace("<button", '<button form="captura"')
    captura = f'<form id="captura">{RENGLONES}{GUARDAR}</form>'
    assert not de_un_renglon(de_fuera + captura)
    assert de_un_renglon(captura + de_fuera) == [QUITAR]
    # El de otro formulario no lo defiende.
    assert de_un_renglon(de_fuera.replace("captura", "otro") + captura) == [QUITAR]
    # El de un renglón que apunta desde fuera, antes del formulario.
    suelto = QUITAR.replace("<button", '<button form="captura"')
    assert de_un_renglon(
        "{% for r in renglones %}" + suelto + "{% endfor %}"
        '<form id="captura">' + CAMPO + GUARDAR + "</form>"
    ) == [suelto]
