"""Cómo se lee el menú de una pantalla en las pruebas: la liga marcada como la actual
(`aria-current`), si un módulo o un submenú sale desplegado y la obra que dicen el menú y la
barra de abajo. Lo comparten las pruebas del menú de `config/tests`."""

import re
from html import unescape

from tests.elementos import elemento, texto

_MARCADA = re.compile(r'<a\b[^>]*aria-current="page"[^>]*>.*?</a>', re.DOTALL)


def apertura(plegable: str) -> str:
    """La etiqueta que abre un `<details>` (un módulo o un submenú)."""
    return re.match(r"<details\b[^>]*>", plegable).group()


def abierto(plegable: str) -> bool:
    """Si un `<details>` sale desplegado."""
    return " open" in apertura(plegable)


def marcadas(html: str) -> list[str]:
    """Cómo se lee cada liga de `html` marcada como la pantalla actual."""
    return [texto(liga) for liga in _MARCADA.findall(html)]


def destinos_marcados(html: str) -> list[str]:
    """A dónde va cada liga de `html` marcada como la pantalla actual."""
    return [unescape(re.search(r'href="([^"]*)"', liga)[1]) for liga in _MARCADA.findall(html)]


def obra_del_menu(html: str) -> str:
    """La obra que dice el menú (`#menu`) de la pantalla."""
    return texto(elemento(elemento(html, "#menu"), "[data-obra-del-menu]"))


def obra_de_la_barra(html: str) -> str:
    """La obra que dice la barra de abajo de la pantalla."""
    return texto(elemento(html, "[data-obra-de-la-barra]"))
