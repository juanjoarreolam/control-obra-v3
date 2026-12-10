"""Las pantallas protegidas contra el doble envío y lo que la guarda
`tests/test_un_solo_registro_del_doble_envio.py` revisa en ellas (ADR 0032).

Cada app declara las suyas en sus propias pruebas, en `<app>/tests/pantallas_protegidas.py`, con
una lista `PANTALLAS` de `Pantalla`; la guarda las junta (`declaradas`), así que proteger otra
pantalla no cambia el archivo de la guarda. Una `Pantalla` dice su nombre, las plantillas suyas
que traen la marca de enviar una vez (o su parámetro, o el script del botón) y cómo abrirla:
`abrir(request)` arma sus datos con las fixtures que le pida a `request` (`client`,
`archivos_en_memoria`…) y devuelve la respuesta del GET, con la sesión de quien la usa.

En una página pintada (`revisar`), la marca de enviar una vez (`data-enviar-una-vez`) va en el
`<form>` que pinta el campo del registro común (el `token` de `cuentas.doble_envio.ConToken`, que
se reconoce por su marca `data-token-del-registro`), y la página carga el script del botón
(`static/js/enviar-una-vez.js`). En las plantillas (`fuera_de_las_protegidas`), la marca, su
parámetro (`enviar_una_vez`) y el script solo se admiten en las plantillas de las pantallas
declaradas: un botón que se deshabilita en un formulario que el servidor no protege es una ayuda
que promete lo que no hay."""

import importlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from tests.arquitectura import CAPAS
from tests.recorrido import RAIZ, archivos

MODULO = "pantallas_protegidas"
MARCA = "data-enviar-una-vez"
CAMPO = "data-token-del-registro"
SCRIPT = re.compile(r"""<script\b[^>]*\bsrc=["'][^"']*/js/enviar-una-vez(?:\.[0-9a-f]+)?\.js["']""")

MARCA_SIN_CAMPO = "un formulario con la marca de enviar una vez y sin el campo del registro"
CAMPO_SIN_MARCA = "un formulario con el campo del registro y sin la marca de enviar una vez"
SIN_SCRIPT = "la marca de enviar una vez sin el script del botón (js/enviar-una-vez.js)"
FUERA_DEL_FORM = "la marca de enviar una vez fuera de un <form>"
NINGUNO = "ningún formulario con la marca de enviar una vez y el campo del registro"

# Lo que delata la marca en una plantilla: la marca misma, su parámetro y el script del botón.
_MENCION = re.compile(r"enviar[-_]una[-_]vez")
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)


@dataclass(frozen=True)
class Pantalla:
    nombre: str
    plantillas: tuple[str, ...]
    abrir: Callable


def declaradas(raiz: Path = RAIZ, apps: Iterable[str] = CAPAS) -> list[Pantalla]:
    """Las pantallas protegidas que declara cada app en `<app>/tests/pantallas_protegidas.py`."""
    pantallas = []
    for app in apps:
        if (raiz / app / "tests" / f"{MODULO}.py").is_file():
            pantallas += importlib.import_module(f"{app}.tests.{MODULO}").PANTALLAS
    return pantallas


@dataclass
class _Formulario:
    apertura: str
    con_marca: bool
    con_campo: bool = False


class _Formularios(HTMLParser):
    def __init__(self):
        super().__init__()
        self.formularios: list[_Formulario] = []
        self.fuera_del_form: list[str] = []
        self._abierto: _Formulario | None = None

    def handle_starttag(self, etiqueta, atributos):
        nombres = {nombre for nombre, _ in atributos}
        if etiqueta == "form":
            self._abierto = _Formulario(self.get_starttag_text(), MARCA in nombres)
            self.formularios.append(self._abierto)
        elif MARCA in nombres:
            self.fuera_del_form.append(self.get_starttag_text())
        if etiqueta == "input" and CAMPO in nombres and self._abierto is not None:
            self._abierto.con_campo = True

    handle_startendtag = handle_starttag

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self._abierto = None


def revisar(html: str) -> list[str]:
    """Lo que falta o sobra en una página que se dice protegida: cada formulario con la marca de
    enviar una vez lleva el campo del registro y al revés; con la marca, la página carga el
    script del botón; y al menos un formulario lleva los dos."""
    lector = _Formularios()
    lector.feed(html)
    lector.close()
    hallados = [f"{FUERA_DEL_FORM}: {apertura}" for apertura in lector.fuera_del_form]
    for formulario in lector.formularios:
        if formulario.con_marca and not formulario.con_campo:
            hallados.append(f"{MARCA_SIN_CAMPO}: {formulario.apertura}")
        elif formulario.con_campo and not formulario.con_marca:
            hallados.append(f"{CAMPO_SIN_MARCA}: {formulario.apertura}")
    protegidos = [f for f in lector.formularios if f.con_marca and f.con_campo]
    if not protegidos:
        hallados.append(NINGUNO)
    if any(f.con_marca for f in lector.formularios) and not SCRIPT.search(html):
        hallados.append(SIN_SCRIPT)
    return hallados


def plantillas(raiz: Path = RAIZ) -> dict[str, str]:
    """Las plantillas del repo, por su nombre (lo que sigue a su carpeta `templates/`)."""
    leidas = {}
    for ruta in archivos("*.html", {"staticfiles"}, raiz):
        partes = ruta.relative_to(raiz).parts
        if "templates" in partes[:-1]:
            nombre = "/".join(partes[partes.index("templates") + 1 :])
            leidas[nombre] = ruta.read_text(encoding="utf-8")
    return leidas


def fuera_de_las_protegidas(plantillas: dict[str, str], protegidas: set[str]) -> list[str]:
    """Las plantillas que traen la marca de enviar una vez, su parámetro o el script del botón
    sin ser de una pantalla protegida. Los comentarios de plantilla no cuentan."""
    return [
        f"{nombre}: la marca de enviar una vez, su parámetro o su script, y no es de una "
        "pantalla protegida (declárala en <app>/tests/pantallas_protegidas.py)"
        for nombre, html in sorted(plantillas.items())
        if nombre not in protegidas and _MENCION.search(_COMENTARIOS.sub("", html))
    ]
