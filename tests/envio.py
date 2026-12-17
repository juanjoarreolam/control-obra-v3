"""Lo que manda un formulario sin JavaScript, leído de su HTML como lo arma el navegador: para que
una prueba envíe lo que la pantalla pinta, sin escribir a mano el nombre de cada campo, y cuente
lo que viaja contra el tope de campos por envío (`DATA_UPLOAD_MAX_NUMBER_FIELDS`).

Viajan los `<input>` con nombre (las casillas y los radios, solo marcados; los botones y los
archivos, no), cada `<select>` con su opción elegida (o la primera) y cada `<textarea>`. Lo
deshabilitado y lo que pertenece a otro formulario (`form="…"`) no viaja; lo que está fuera del
formulario y le pertenece (`form="su-id"`) sí. De los botones viaja solo el que se pulsa, con su
`name` y su `value`: se nombra aparte (`boton`). Supone etiquetas cerradas, como
`tests.elementos`.

Y con qué método y a qué dirección lo manda cada uno de sus botones (`a_donde_envia`): un botón
con `formmethod` o `formaction` no envía a donde dice su formulario, y uno que no es de envío
(`type="button"`) no envía nada."""

from dataclasses import dataclass
from html.parser import HTMLParser

from tests.elementos import elemento, elementos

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
    """Los campos de un HTML que viajan con un formulario: los que en su `form="…"` nombran uno
    de `de` (None: no nombran ninguno)."""

    def __init__(self, de: set[str | None]):
        super().__init__(convert_charrefs=True)
        self.de = de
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
        if not nombre or "disabled" in atributos or atributos.get("form") not in self.de:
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


def lo_que_manda(html: str, selector: str, boton: str | None = None) -> list[tuple[str, str]]:
    """Los pares (nombre, valor) que manda sin JavaScript el formulario marcado con `selector`
    (`#id` o `[data-x]`, como `tests.elementos.elemento`): los de dentro, en el orden de la
    página, y después los de fuera que le pertenecen (`form="su-id"`). Con `boton` (la marca
    del botón que se pulsa, suyo como en `a_donde_envia`), al final el par de ese botón, si
    lleva nombre: los demás botones no viajan."""
    del_formulario = elemento(html, selector)
    su_id = _atributos(del_formulario).get("id")
    pares = _campos(del_formulario, {None, su_id})
    if su_id:
        pares += _campos(html.replace(del_formulario, ""), {su_id})
    if boton is not None:
        pulsado = _boton_de_envio(html, selector, boton)
        if pulsado.get("name"):
            pares.append((pulsado["name"], pulsado.get("value") or ""))
    return pares


def _campos(html: str, de: set[str | None]) -> list[tuple[str, str]]:
    lector = _Campos(de)
    lector.feed(html)
    lector.close()
    return lector.pares


class _Apertura(HTMLParser):
    """La primera etiqueta de un HTML y sus atributos."""

    def __init__(self):
        super().__init__()
        self.etiqueta: str | None = None
        self.atributos: dict[str, str | None] = {}

    def handle_starttag(self, etiqueta, atributos):
        if self.etiqueta is None:
            self.etiqueta = etiqueta
            self.atributos = dict(atributos)

    handle_startendtag = handle_starttag


def _apertura(html: str) -> _Apertura:
    lector = _Apertura()
    lector.feed(html)
    lector.close()
    return lector


def _atributos(html: str) -> dict[str, str | None]:
    return _apertura(html).atributos


def _boton_de_envio(html: str, formulario: str, boton: str) -> dict[str, str | None]:
    """Los atributos del botón marcado con `boton` que envía el formulario marcado con
    `formulario`: uno de dentro o, si no lo hay, uno de fuera que lo nombra (`form="su-id"`).
    Falla si no hay uno solo o si no es de envío (`type="button"` o `reset`: no envía nada)."""
    del_formulario = elemento(html, formulario)
    hallados = elementos(del_formulario, boton)
    if not hallados and (su_id := _atributos(del_formulario).get("id")):
        hallados = [b for b in elementos(html, boton) if _atributos(b).get("form") == su_id]
    if len(hallados) != 1:
        raise AssertionError(
            f"Se esperaba un botón {boton} del formulario {formulario}; hay {len(hallados)}."
        )
    apertura = _apertura(hallados[0])
    atributos = apertura.atributos
    tipo = (atributos.get("type") or ("submit" if apertura.etiqueta == "button" else "")).lower()
    de_envio = {"button": {"submit"}, "input": {"submit", "image"}}.get(apertura.etiqueta, set())
    if tipo not in de_envio:
        raise AssertionError(f"El botón {boton} no envía el formulario: es de tipo «{tipo}».")
    return atributos


def a_donde_envia(html: str, formulario: str, boton: str) -> tuple[str, str]:
    """Con qué método (en minúsculas) y a qué dirección envía, sin JavaScript, el botón marcado
    con `boton` del formulario marcado con `formulario` (los dos como en
    `tests.elementos.elemento`): su `formmethod` y su `formaction` si los lleva y, si no, el
    `method` y el `action` del formulario. Sin método, `get`, como el navegador; sin dirección,
    "" (la de la página). El botón es uno de dentro del formulario o uno de fuera que lo nombra
    (`form="su-id"`); falla si no es de envío."""
    en_el_formulario = _atributos(elemento(html, formulario))
    en_el_boton = _boton_de_envio(html, formulario, boton)
    metodo = en_el_boton.get("formmethod") or en_el_formulario.get("method") or "get"
    return metodo.lower(), en_el_boton.get("formaction") or en_el_formulario.get("action") or ""


def envio_al_abrir(
    client, url: str, selector: str = PROTEGIDO, boton: str | None = None
) -> dict[str, list[str]]:
    """Abre la pantalla de `url` con `client`, como el navegador, y da lo que manda sin
    JavaScript su formulario protegido (`selector`; sin decirlo, el que lleva la marca de enviar
    una vez), token incluido, al pulsar `boton` (su marca; sin decirlo, sin el par de ningún
    botón): un envío listo para `client.post`. Cada apertura trae su token."""
    respuesta = client.get(url)
    assert respuesta.status_code == 200, f"{url} respondió {respuesta.status_code}"
    return como_datos(lo_que_manda(respuesta.content.decode(), selector, boton))


def como_datos(pares: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Los pares como los recibe `client.post`: cada nombre con sus valores, en su orden."""
    datos: dict[str, list[str]] = {}
    for nombre, valor in pares:
        datos.setdefault(nombre, []).append(valor)
    return datos
