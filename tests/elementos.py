"""El HTML de un elemento de la página, para que una prueba busque dentro de lo que vigila y no
en la página entera: el menú, el encabezado o un mensaje pueden traer el mismo texto.

El elemento se marca en la plantilla con un `id` (`#contenido`) o con un atributo `data-` propio
(`[data-mis-obras]`, o `[data-renglon=3]` con su valor). Una clase no sirve: es del diseño y
cambia con él.

Supone etiquetas cerradas, como las de las plantillas: un `<li>` o un `<td>` sin su cierre se
extiende hasta el cierre de su padre y arrastra a sus hermanos."""

import re
from html import unescape
from html.parser import HTMLParser

_SELECTOR = re.compile(
    r"#(?P<id>[\w-]+)"
    r"|\[(?P<atributo>data-[\w-]+)(?:=(?P<comilla>[\"']?)(?P<valor>[^\"'\]]*)(?P=comilla))?\]"
)

# Las etiquetas que no se cierran (`<br>`, `<input>`): no abren nada. También las usa el lector de
# `tests/recargar_al_elegir.py`.
VACIAS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}


class _Recortador(HTMLParser):
    def __init__(self, html: str, atributo: str, valor: str | None):
        super().__init__()
        self.html = html
        self.atributo = atributo
        self.valor = valor
        self.inicios_de_linea = [0] + [salto.end() for salto in re.finditer("\n", html)]
        self.abiertos: list[tuple[str, int | None]] = []  # (etiqueta, dónde empieza si es buscado)
        self.hallados: list[tuple[int, int]] = []

    def _aqui(self) -> int:
        linea, columna = self.getpos()
        return self.inicios_de_linea[linea - 1] + columna

    def _es_buscado(self, atributos) -> bool:
        atributos = dict(atributos)
        if self.atributo not in atributos:
            return False
        return self.valor is None or atributos[self.atributo] == self.valor

    def recortar(self) -> list[str]:
        self.feed(self.html)
        self.close()
        self._cerrar(0, len(self.html))
        return [self.html[inicio:fin] for inicio, fin in sorted(self.hallados)]

    def handle_starttag(self, etiqueta, atributos):
        buscado = self._es_buscado(atributos)
        if etiqueta in VACIAS:
            if buscado:
                self._hallar_solo_la_etiqueta()
            return
        self.abiertos.append((etiqueta, self._aqui() if buscado else None))

    def handle_startendtag(self, etiqueta, atributos):
        if self._es_buscado(atributos):
            self._hallar_solo_la_etiqueta()

    def _hallar_solo_la_etiqueta(self) -> None:
        inicio = self._aqui()
        self.hallados.append((inicio, inicio + len(self.get_starttag_text())))

    def handle_endtag(self, etiqueta):
        fin = self.html.index(">", self._aqui()) + 1
        for i in range(len(self.abiertos) - 1, -1, -1):
            if self.abiertos[i][0] == etiqueta:
                self._cerrar(i, fin)
                return

    def _cerrar(self, desde: int, fin: int) -> None:
        """Cierra el elemento abierto en `desde` y los que quedaron abiertos dentro de él."""
        self.hallados += [
            (inicio, fin) for _, inicio in self.abiertos[desde:] if inicio is not None
        ]
        del self.abiertos[desde:]


def elementos(html: str, selector: str) -> list[str]:
    """El HTML de cada elemento marcado con `selector` (`#id`, `[data-x]` o `[data-x=valor]`),
    etiquetas de apertura y cierre incluidas, en el orden de la página."""
    marca = _SELECTOR.fullmatch(selector)
    if marca is None:
        raise ValueError(
            f"«{selector}» no es una marca: usa un id (#nombre) o un atributo data- "
            "([data-nombre] o [data-nombre=valor])."
        )
    if marca["id"]:
        return _Recortador(html, "id", marca["id"]).recortar()
    return _Recortador(html, marca["atributo"], marca["valor"]).recortar()


def elemento(html: str, selector: str) -> str:
    """El HTML del único elemento marcado con `selector`. Falla si no hay ninguno o hay más de
    uno: buscar dentro de nada pasaría cualquier negativa."""
    hallados = elementos(html, selector)
    if len(hallados) != 1:
        raise AssertionError(
            f"Se esperaba un elemento {selector} en la página; hay {len(hallados)}."
        )
    return hallados[0]


class _Apertura(HTMLParser):
    def __init__(self):
        super().__init__()
        self.etiqueta: str | None = None
        self.atributos: dict[str, str | None] = {}

    def handle_starttag(self, etiqueta, atributos):
        if self.etiqueta is None:
            self.etiqueta = self.get_starttag_text()
            self.atributos = dict(atributos)

    handle_startendtag = handle_starttag


def etiqueta(html: str, selector: str) -> str:
    """La etiqueta que abre el único elemento marcado con `selector`, con sus atributos: para
    afirmar una marca del elemento sin mirar lo que trae dentro. Falla como `elemento`."""
    lector = _Apertura()
    lector.feed(elemento(html, selector))
    lector.close()
    return lector.etiqueta


def opciones(select: str) -> list[tuple[str, str]]:
    """Las opciones de un `<select>` (o de lo que lo contenga), en su orden: su valor y su texto,
    como se lee."""
    return [
        (unescape(valor), unescape(texto))
        for valor, texto in re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)</option>', select)
    ]


def elegida(select: str) -> str:
    """El valor de la opción elegida de un `<select>` (o de lo que lo contenga). Falla si no hay
    una sola."""
    (valor,) = re.findall(r'<option value="([^"]*)" selected>', select)
    return unescape(valor)


def columnas(tabla: str) -> list[str]:
    """Los encabezados de columna (`<th scope="col">`) de `tabla` (o de lo que la contenga), en
    su orden y como se leen."""
    return [texto(th) for th in re.findall(r'<th scope="col"[^>]*>.*?</th>', tabla, re.S)]


def mensajes(html: str) -> list[str]:
    """Los mensajes de la página (los de `messages`, que pinta `base.html`), en su orden y como
    se leen: sin etiquetas ni entidades y con los espacios juntos. Falla si la página no trae la
    lista de mensajes, como `elemento`."""
    lista = elemento(html, "[data-mensajes]")
    return [texto(mensaje) for mensaje in elementos(lista, "[data-mensaje]")]


def mensajes_con_su_nivel(html: str) -> list[tuple[str, str]]:
    """Los mensajes de la página como `mensajes`, cada uno con su nivel (`info`, `success`,
    `warning`, `error`): `[(texto, nivel)]`. El nivel se lee de la marca propia de cada mensaje
    (`data-nivel`, que pinta `base.html`), no de su clase; y solo de la lista de mensajes: una
    nota de la pantalla con la misma clase no es un mensaje. Falla como `mensajes`."""
    lista = elemento(html, "[data-mensajes]")
    leidos = []
    for mensaje in elementos(lista, "[data-mensaje]"):
        lector = _Apertura()
        lector.feed(mensaje)
        lector.close()
        nivel = lector.atributos.get("data-nivel")
        assert nivel, f"Un mensaje sin su nivel (data-nivel): {lector.etiqueta}"
        leidos.append((texto(mensaje), nivel))
    return leidos


def a_la_vista(html: str) -> str:
    """El HTML como se ve: como `texto`, sin lo que solo oye el lector de pantalla (lo marcado
    `data-al-lector`, como en el nombre en cascada)."""
    return texto(re.sub(r"<span[^>]*data-al-lector[^>]*>.*?</span>", "", html))


def abarca(celda: str) -> int:
    """Cuántos renglones abarca la celda (su `rowspan`): el agrupador del nombre en cascada."""
    return int(re.search(r'rowspan="(\d+)"', celda)[1])


def texto(html: str) -> str:
    """El HTML como se lee: sin etiquetas ni entidades y con los espacios juntos."""
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def texto_corrido(html: str) -> str:
    """`texto` sin el espacio que deja donde había una etiqueta: «Cemento gris: 4 bulto», no
    «Cemento gris : 4 bulto»."""
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())
