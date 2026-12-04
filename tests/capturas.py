"""Lo que una captura de material con tope trae en la página para `static/js/capturas.js`: por
cada unidad que ofrece (`data-en-unidad`), su cifra principal, su tope y su equivalente en
unidad de Opus, ya convertidos por el servidor."""

from html.parser import HTMLParser


class _Lector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.capturas: list[list[dict[str, str]]] = []

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        if "data-captura" in atributos:
            self.capturas.append([])
        if "data-en-unidad" in atributos:
            self.capturas[-1].append(
                {
                    nombre.removeprefix("data-"): valor or ""
                    for nombre, valor in atributos.items()
                    if nombre.startswith("data-") and nombre != "data-en-unidad"
                }
            )


def capturas(html: str) -> list[list[dict[str, str]]]:
    """Cada captura de la página (`data-captura`), con los datos de cada una de sus unidades
    (`data-en-unidad`, sin el prefijo `data-`), en orden."""
    lector = _Lector()
    lector.feed(html)
    return lector.capturas


def topes(html: str) -> list[dict[str, str]]:
    """El tope de cada unidad de cada captura de la página: [{opción del selector: tope}]."""
    return [{u["opcion"]: u["tope"] for u in unidades} for unidades in capturas(html)]


def botones_de_maximo(html: str) -> int:
    """Cuántos botones «Máx» trae la página."""
    return html.count("data-maximo")
