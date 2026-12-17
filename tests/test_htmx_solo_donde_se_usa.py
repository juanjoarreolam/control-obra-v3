"""HTMX se carga solo en la pantalla que lo usa (README, «Convenciones»): son 52 KB que el celular
descargaría y analizaría en cada página por nada. `base.html` no lo incluye; la plantilla que pide
algo con `hx-get`, `hx-post`… lo incluye con `defer`, como los demás scripts de página. Lo que sí
va en la base es lo que no pesa: la configuración (`htmx-config`) y el token CSRF (`hx-headers`).

La guarda lee las plantillas (no las de `.claude`, que guarda los worktrees de los agentes, ni las
de `docs`) y marca tres cosas: que la base cargue el script, que alguna plantilla lo cargue
cuando ninguna usa un atributo de petición, y que alguna lleve `hx-on`, que la Content Security
Policy no admite (README, «Convenciones»): htmx lo corre como código en línea."""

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
_HX_ON = re.compile(r"\shx-on[\w:.-]*\s*=")  # el atributo, con o sin su evento (hx-on:click=)


def carga_htmx(plantilla: str) -> bool:
    return bool(_SCRIPT.search(_COMENTARIOS.sub("", plantilla)))


def usa_htmx(plantilla: str) -> bool:
    return bool(_PETICION.search(_COMENTARIOS.sub("", plantilla)))


def usa_hx_on(plantilla: str) -> bool:
    return bool(_HX_ON.search(_COMENTARIOS.sub("", plantilla)))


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


def test_ninguna_plantilla_usa_hx_on():
    plantillas = _plantillas()
    con_hx_on = sorted(nombre for nombre, texto in plantillas.items() if usa_hx_on(texto))

    # Control: la guarda recorre también las parciales de las pantallas que piden con htmx:
    # «Ligar facturas al pedido» y la pestaña «Pedidos por facturar» con un pedido elegido, cuya
    # barra pide su formulario de las casillas (ticket #155).
    assert usa_htmx(plantillas["compras/templates/compras/ligar_facturas.html"])
    assert "compras/templates/compras/_desplegar.html" in plantillas
    assert usa_htmx(plantillas["compras/templates/compras/_pedido_elegido.html"])
    assert "compras/templates/compras/_barra_de_comparacion.html" in plantillas
    assert not con_hx_on, "La CSP no admite hx-on; lo llevan:\n" + "\n".join(con_hx_on)


def test_la_bandeja_carga_htmx_para_la_barra_de_su_pedido_elegido():
    """La pestaña «Pedidos por facturar» pide la barra con htmx desde el lado derecho del pedido
    elegido (`_pedido_elegido.html`), que la bandeja (`facturas.html`) incluye: la bandeja lo
    carga, con `defer`, y solo cuando hay un pedido elegido."""
    plantillas = _plantillas()
    bandeja = plantillas["compras/templates/compras/facturas.html"]

    assert usa_htmx(plantillas["compras/templates/compras/_pedido_elegido.html"])
    assert carga_htmx(bandeja)
    script = _SCRIPT.search(_COMENTARIOS.sub("", bandeja))[0]
    assert "defer" in script
    elegido = bandeja.index("{% if pedido_elegido %}")
    assert elegido < bandeja.index(script) < bandeja.index("{% else %}", elegido)


def test_la_guarda_reconoce_hx_on_con_su_evento_o_sin_el():
    assert usa_hx_on('<button hx-on:click="alert(1)">')
    assert usa_hx_on("<form hx-on::after-request='this.reset()'>")
    assert usa_hx_on('<a hx-on="click: alert(1)">')
    assert not usa_hx_on('{# sin <a hx-on:click="x"> #}<a hx-get="/suma/">')
    assert not usa_hx_on("<p>Sin `hx-on`, que la CSP no admite.</p>")


def test_la_guarda_reconoce_el_script_y_el_atributo_de_peticion():
    """El control positivo: reconoce lo que busca, y no toma por uso el token de la base."""
    script = "<script src=\"{% static 'js/htmx-2.0.11.min.js' %}\" defer></script>"

    assert carga_htmx(script)
    assert not carga_htmx("{# " + script + " #}")
    assert not carga_htmx("<script src=\"{% static 'js/tablas.js' %}\" defer></script>")
    assert usa_htmx('<button type="button" hx-post="/avisos/3/">Abrir</button>')
    assert not usa_htmx('<body hx-headers=\'{"X-CSRFToken": "abc"}\'>')
