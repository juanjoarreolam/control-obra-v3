"""Lo que miden las pruebas de un selector que recarga solo (spec #654): el formulario marcado con
`data-recargar-al-elegir`, que `static/js/recargar-al-elegir.js` envía al cambiar uno de sus
selectores y cuyo botón oculta si todo lo que el formulario muestra son selectores.

Por HTTP, lo que existe sin JavaScript: `botones_del_selector(html)` da cada botón de los
formularios marcados (dentro de él o suyo por el atributo `form`, como en Existencias), con su
texto y lo que lo oculta en el HTML (su atributo `hidden` o un `style` que lo esconde, en él o en
un elemento que lo contiene). Que el CSS no lo esconda lo mira el navegador sin JavaScript
(`sin_javascript`).

En Chromium (fixture `navegador`): `elegir(pagina, campo, ...)` elige la opción y espera la
página nueva, sin pulsar ningún botón; `sin_javascript(pagina)` abre la misma dirección con la
misma sesión en un navegador sin JavaScript; `el_envio_no_llega` y `vuelve_de_la_cache` dejan la
página viva tras un envío, como la que vuelve de la caché de atrás y adelante; `se_cierra(pagina,
emergente)` espera a que el aviso de que se cerró una emergente llegue a los scripts.

El lector (`botones_del_selector` y `carga_el_script`) lo prueba `tests/test_recargar_al_elegir.py`;
lo del navegador, las pruebas que lo usan."""

import re
from contextlib import contextmanager
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

from tests.elementos import VACIAS

MARCA = "data-recargar-al-elegir"
# La del selector que pregunta antes de enviar si hay cambios sin guardar (ticket #661); su valor
# es el id de la emergente que pregunta.
PREGUNTA = "data-preguntar-al-elegir"
# La de la captura que volvió con su error (spec #699): con ella, cambiar un selector de la página
# conserva todo lo que esa captura trae, cambiado o no.
TRAE_LO_MANDADO = "data-trae-lo-mandado"
# Lo que se espera la página nueva: sin recarga, la prueba sale roja aquí y no a los 30 s.
ESPERA = 5000

_ESCONDE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden")


@dataclass
class BotonDelSelector:
    texto: str
    tipo: str | None
    # Las etiquetas (el botón o las que lo contienen) que lo ocultan en el HTML.
    ocultan: list[str]


def _oculta(atributos: dict) -> bool:
    return "hidden" in atributos or bool(_ESCONDE.search(atributos.get("style") or ""))


class _Botones(HTMLParser):
    def __init__(self, marca: str):
        super().__init__(convert_charrefs=True)
        self.marca = marca
        self.abiertos: list[tuple[str, dict]] = []
        self.hallados: list[BotonDelSelector] = []
        self._boton: tuple[BotonDelSelector, list[str]] | None = None
        # Los id de los formularios marcados: un botón con `form="<id>"` es suyo, esté donde esté.
        self._marcados: set[str] = set()

    def _en_un_selector(self) -> bool:
        return any(etiqueta == "form" and self.marca in a for etiqueta, a in self.abiertos)

    def _es_suyo(self, atributos: dict) -> bool:
        if "form" in atributos:
            return atributos["form"] in self._marcados
        return self._en_un_selector()

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        if etiqueta in VACIAS:
            return
        if etiqueta == "form" and self.marca in atributos and atributos.get("id"):
            self._marcados.add(atributos["id"])
        self.abiertos.append((etiqueta, atributos))
        if etiqueta == "button" and self._es_suyo(atributos):
            ocultan = [e for e, a in self.abiertos if _oculta(a)]
            self._boton = (BotonDelSelector("", atributos.get("type"), ocultan), [])

    def handle_data(self, data):
        if self._boton:
            self._boton[1].append(data)

    def handle_endtag(self, etiqueta):
        if etiqueta == "button" and self._boton:
            boton, texto = self._boton
            boton.texto = " ".join("".join(texto).split())
            self.hallados.append(boton)
            self._boton = None
        for i in range(len(self.abiertos) - 1, -1, -1):
            if self.abiertos[i][0] == etiqueta:
                del self.abiertos[i:]
                return


def botones_del_selector(html: str, *, marca: str = MARCA) -> list[BotonDelSelector]:
    """Los botones de los formularios con `data-recargar-al-elegir` (o con `marca`), en el orden
    de la página: los de dentro y los que son suyos por el atributo `form` (el formulario va antes
    en la página)."""
    lector = _Botones(marca)
    lector.feed(html)
    lector.close()
    return lector.hallados


def carga_el_script(html: str) -> bool:
    """¿La página carga `static/js/recargar-al-elegir.js`, diferido y sin nada en línea?"""
    return bool(
        re.search(r'<script src="[^"]*js/recargar-al-elegir[^"]*\.js" defer></script>', html)
    )


def elegir(pagina, campo: str, *, etiqueta: str | None = None, valor: str | None = None) -> None:
    """Elige en el selector `campo` (un localizador CSS) la opción de esa etiqueta o ese valor y
    espera la página nueva, sin pulsar ningún botón."""
    with pagina.expect_navigation(timeout=ESPERA):
        if etiqueta is not None:
            pagina.locator(campo).select_option(label=etiqueta)
        else:
            pagina.locator(campo).select_option(value=valor)


def a_la_vista(pagina, campo: str) -> str:
    """El texto de la opción que muestra el selector `campo`."""
    return pagina.locator(campo).evaluate("s => s.options[s.selectedIndex].text")


@contextmanager
def se_cierra(pagina, emergente: str):
    """Lo que el bloque hace cierra la emergente `emergente` (un localizador CSS): al salir, ya
    llegó el `toggle` con que el navegador avisa que se cerró, y con él lo que los scripts de la
    página hacen al cerrarla. El navegador lo avisa en una tarea aparte, unos milisegundos después
    del clic o de la tecla: leer la página justo después todavía ve lo de antes. Si no se cierra,
    la prueba sale roja a los ESPERA ms."""
    cerrada = pagina.locator(emergente).evaluate_handle(
        """e => {
          const aviso = { llego: false };
          e.addEventListener('toggle', (ev) => {
            if (ev.newState === 'closed') aviso.llego = true;
          });
          return aviso;
        }"""
    )
    yield
    pagina.wait_for_function("aviso => aviso.llego", arg=cerrada, timeout=ESPERA)
    cerrada.dispose()


def el_envio_no_llega(pagina) -> None:
    """El siguiente envío de un formulario de la página se detiene y la página sigue viva, con el
    estado de sus scripts: como cuando la carga se detiene, o como la página que se va a la caché
    de atrás y adelante (`vuelve_de_la_cache`)."""
    pagina.evaluate(
        "document.addEventListener('submit', (e) => e.preventDefault(), { once: true })"
    )


def vuelve_de_la_cache(pagina) -> None:
    """El `pageshow` con que el navegador muestra una página que vuelve de la caché de atrás y
    adelante: la misma que se dejó, con el estado de sus scripts. El Chromium de las pruebas no usa
    esa caché (`pagina.go_back()` carga la página otra vez); tras `el_envio_no_llega`, la página
    es la que se habría guardado al enviar."""
    pagina.evaluate(
        "window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))"
    )


def sin_javascript(pagina):
    """La página de la misma dirección, con la misma sesión y del mismo tamaño, en un navegador
    sin JavaScript."""
    partes = urlsplit(pagina.url)
    contexto = pagina.context.browser.new_context(
        base_url=f"{partes.scheme}://{partes.netloc}", locale="es-MX", java_script_enabled=False
    )
    contexto.add_cookies(pagina.context.cookies())
    otra = contexto.new_page()
    otra.set_viewport_size(pagina.viewport_size)
    otra.goto(pagina.url)
    return otra
