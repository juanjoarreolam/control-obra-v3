"""Lo que manda un formulario sin JavaScript, leído de su HTML como lo arma el navegador: para que
una prueba envíe lo que la pantalla pinta, sin escribir a mano el nombre de cada campo, y cuente
lo que viaja contra el tope de campos por envío (`DATA_UPLOAD_MAX_NUMBER_FIELDS`).

Viajan los `<input>` con nombre (las casillas y los radios, solo marcados; los botones y los
archivos, no), cada `<select>` con su opción elegida (o la primera) y cada `<textarea>`. Lo
deshabilitado y lo que pertenece a otro formulario (`form="…"`) no viaja. Supone etiquetas
cerradas, como `tests.elementos`."""

from dataclasses import dataclass
from html.parser import HTMLParser

from tests.elementos import elemento

# La marca del formulario protegido contra el doble envío (`cuentas.doble_envio`).
PROTEGIDO = "[data-enviar-una-vez]"

_NO_VIAJAN = {"submit", "button", "image", "reset", "file"}


@dataclass
class _Opcion:
    """Un `<option>` mientras se lee: sin `value` (None) vale su texto."""

    valor: str | None
    elegida: bool
    texto: str = ""


@dataclass
class _Textarea:
    """Un `<textarea>` mientras se lee su contenido."""

    nombre: str
    texto: str = ""


class _Campos(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pares: list[tuple[str, str]] = []
        self._select: tuple[str, list[tuple[str, bool]]] | None = None
        self._opcion: _Opcion | None = None
        self._textarea: _Textarea | None = None

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        if etiqueta == "option" and self._select is not None:
            self._opcion = _Opcion(atributos.get("value"), "selected" in atributos)
            return
        nombre = atributos.get("name")
        if not nombre or "disabled" in atributos or "form" in atributos:
            return
        if etiqueta == "input":
            tipo = (atributos.get("type") or "text").lower()
            if tipo in _NO_VIAJAN:
                return
            if tipo in ("checkbox", "radio"):
                if "checked" in atributos:
                    self.pares.append((nombre, atributos.get("value", "on")))
                return
            self.pares.append((nombre, atributos.get("value") or ""))
        elif etiqueta == "select":
            self._select = (nombre, [])
        elif etiqueta == "textarea":
            self._textarea = _Textarea(nombre)

    handle_startendtag = handle_starttag

    def handle_data(self, data):
        if self._opcion is not None:
            self._opcion.texto += data
        elif self._textarea is not None:
            self._textarea.texto += data

    def handle_endtag(self, etiqueta):
        if etiqueta == "option" and self._opcion is not None:
            opcion = self._opcion
            valor = opcion.texto.strip() if opcion.valor is None else opcion.valor
            self._select[1].append((valor, opcion.elegida))
            self._opcion = None
        elif etiqueta == "select" and self._select is not None:
            if self._opcion is not None:
                self.handle_endtag("option")
            nombre, opciones = self._select
            elegidas = [valor for valor, elegida in opciones if elegida]
            if elegidas or opciones:
                self.pares.append((nombre, (elegidas or [opciones[0][0]])[-1]))
            self._select = None
        elif etiqueta == "textarea" and self._textarea is not None:
            # El navegador quita el salto de línea con que abre el contenido.
            texto = self._textarea.texto.removeprefix("\r\n").removeprefix("\n")
            self.pares.append((self._textarea.nombre, texto))
            self._textarea = None


def lo_que_manda(html: str, selector: str) -> list[tuple[str, str]]:
    """Los pares (nombre, valor) que manda sin JavaScript el formulario marcado con `selector`
    (`#id` o `[data-x]`, como `tests.elementos.elemento`), en el orden de la página."""
    lector = _Campos()
    lector.feed(elemento(html, selector))
    lector.close()
    return lector.pares


def envio_al_abrir(client, url: str, selector: str = PROTEGIDO) -> dict[str, list[str]]:
    """Abre la pantalla de `url` con `client`, como el navegador, y da lo que manda sin
    JavaScript su formulario protegido (`selector`; sin decirlo, el que lleva la marca de enviar
    una vez), token incluido: un envío listo para `client.post`. Cada apertura trae su token."""
    respuesta = client.get(url)
    assert respuesta.status_code == 200, f"{url} respondió {respuesta.status_code}"
    return como_datos(lo_que_manda(respuesta.content.decode(), selector))


def como_datos(pares: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Los pares como los recibe `client.post`: cada nombre con sus valores, en su orden."""
    datos: dict[str, list[str]] = {}
    for nombre, valor in pares:
        datos.setdefault(nombre, []).append(valor)
    return datos
