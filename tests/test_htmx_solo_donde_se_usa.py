"""HTMX se carga solo en la pantalla que lo usa (README, «Convenciones»): son 52 KB que el celular
descargaría y analizaría en cada página por nada. `base.html` no lo incluye; la plantilla que pide
algo con `hx-get`, `hx-post`… lo incluye con `defer`, como los demás scripts de página. Lo que sí
va en la base es lo que no pesa: la configuración (`htmx-config`) y el token CSRF (`hx-headers`).

La guarda lee las plantillas (no las de `.claude`, que guarda los worktrees de los agentes, ni las
de `docs`) y marca dos cosas: que la base cargue el script, y que alguna plantilla lo cargue
cuando ninguna usa un atributo de petición."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent

# Lo oculto (`.claude`, `.venv`, `.git`, `.impeccable`) y `node_modules` los poda el recorrido
# común.
_FUERA = {"docs", "staticfiles"}
_COMENTARIOS = re.compile(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}|\{#.*?#\}", re.S)
_SCRIPT = re.compile(r"<script\b[^>]*\bhtmx[^>]*>")
_PETICION = re.compile(r"\shx-(?:get|post|put|patch|delete|boost)\s*=")


def carga_htmx(plantilla: str) -> bool:
    return bool(_SCRIPT.search(_COMENTARIOS.sub("", plantilla)))


def usa_htmx(plantilla: str) -> bool:
    return bool(_PETICION.search(_COMENTARIOS.sub("", plantilla)))


def _plantillas() -> dict[str, str]:
    return {
        ruta.relative_to(RAIZ).as_posix(): ruta.read_text(encoding="utf-8")
        for ruta in archivos("*.html", _FUERA)
        if "templates" in ruta.parts
    }


def test_la_base_no_carga_htmx():
    base = (RAIZ / "templates/base.html").read_text(encoding="utf-8")

    assert not carga_htmx(base), "HTMX va en la pantalla que lo usa, no en base.html"
    # Control: lo que no pesa sí sigue en la base, así que la guarda leyó la plantilla que es.
    assert 'name="htmx-config"' in base and "hx-headers=" in base


def test_ninguna_plantilla_carga_htmx_si_ninguna_lo_usa():
    plantillas = _plantillas()
    cargan = sorted(nombre for nombre, texto in plantillas.items() if carga_htmx(texto))
    usan = sorted(nombre for nombre, texto in plantillas.items() if usa_htmx(texto))

    assert "templates/base.html" in plantillas  # control: la guarda sí recorre las plantillas
    assert usan or not cargan, "Cargan HTMX y ninguna plantilla usa hx-*:\n" + "\n".join(cargan)


def test_la_guarda_reconoce_el_script_y_el_atributo_de_peticion():
    """El control positivo: reconoce lo que busca, y no toma por uso el token de la base."""
    script = "<script src=\"{% static 'js/htmx-2.0.11.min.js' %}\" defer></script>"

    assert carga_htmx(script)
    assert not carga_htmx("{# " + script + " #}")
    assert not carga_htmx("<script src=\"{% static 'js/tablas.js' %}\" defer></script>")
    assert usa_htmx('<button type="button" hx-post="/avisos/3/">Abrir</button>')
    assert not usa_htmx('<body hx-headers=\'{"X-CSRFToken": "abc"}\'>')
