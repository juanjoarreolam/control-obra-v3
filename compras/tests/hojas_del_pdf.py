"""Lo que dibuja cada hoja de un PDF, para las pruebas que miden dónde cae cada cosa: sus rayas
horizontales, sus rellenos y sus trozos de texto, en puntos de la hoja (el origen, abajo a la
izquierda).

Se lee con los visitantes de `pypdf` (`extract_text`): cada raya es un `m`/`l` dentro de su `cm`,
con el grueso de su `w`; cada relleno, un `re` que se rellena (`f`, `f*`, `B`, `B*`) con el
color de su `rg`; `q` y `Q` guardan y regresan el grueso y el color."""

import io
from dataclasses import dataclass

from pypdf import PdfReader

BLANCO = (1.0, 1.0, 1.0)


@dataclass(frozen=True)
class Raya:
    """Una raya horizontal de la hoja, de `x0` a `x1` a la altura `y`, de grueso `grueso`."""

    x0: float
    x1: float
    y: float
    grueso: float


@dataclass(frozen=True)
class Relleno:
    """Un rectángulo relleno de `color` (su `rg`, a 6 decimales), de `x0` a `x1` y de `y0` a
    `y1`."""

    color: tuple[float, ...]
    x0: float
    x1: float
    y0: float
    y1: float

    def contiene(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1


@dataclass(frozen=True)
class Hoja:
    rayas: list[Raya]
    rellenos: list[Relleno]
    textos: list[tuple[float, float, str]]  # (x, y, texto), con sus espacios juntos

    def donde(self, texto: str) -> tuple[float, float]:
        lugares = [(x, y) for x, y, t in self.textos if t == texto]
        assert len(lugares) == 1, f"«{texto}» sale {len(lugares)} veces en la hoja"
        return lugares[0]

    def a_la_altura(self, y: float) -> list[str]:
        """Los textos de la hoja a la altura `y`, de izquierda a derecha."""
        return [t for _x, suya, t in sorted(self.textos) if abs(suya - y) < 0.01]

    def en_la_franja(self, abajo: float, arriba: float) -> list[tuple[float, float, str]]:
        """Los textos entre las dos alturas, ellas incluidas, de izquierda a derecha y, en la misma
        columna, de arriba abajo."""
        return sorted(
            (t for t in self.textos if abajo - 0.01 < t[1] < arriba + 0.01),
            key=lambda t: (round(t[0], 1), -t[1]),
        )

    def raya_sobre(self, texto: str) -> Raya:
        """La raya más cercana encima de `texto` que pasa por donde empieza."""
        x, y = self.donde(texto)
        encima = [r for r in self.rayas if r.x0 <= x <= r.x1 and r.y > y]
        assert encima, f"ninguna raya encima de «{texto}»"
        return min(encima, key=lambda r: r.y)

    def raya_bajo(self, texto: str) -> Raya:
        """La raya más cercana debajo de `texto` que pasa por donde empieza."""
        x, y = self.donde(texto)
        debajo = [r for r in self.rayas if r.x0 <= x <= r.x1 and r.y < y]
        assert debajo, f"ninguna raya debajo de «{texto}»"
        return max(debajo, key=lambda r: r.y)

    def de_grueso(self, grueso: float) -> list[Raya]:
        return [r for r in self.rayas if abs(r.grueso - grueso) < 0.01]


def hojas(pdf: bytes) -> list[Hoja]:
    return [_leer(pagina) for pagina in PdfReader(io.BytesIO(pdf)).pages]


def trozos(pdf: bytes) -> list[str]:
    """Cada texto de todas las hojas por separado (una celda de una tabla, o un renglón de un
    párrafo), con sus espacios juntos. `extract_text` junta en un renglón las celdas que van a la
    misma altura; aquí cada una es la suya."""
    return [texto for hoja in hojas(pdf) for _x, _y, texto in hoja.textos]


def a_la_derecha_de(pdf: bytes, texto: str) -> list[str]:
    """Las celdas a la derecha de `texto`, a su altura, de izquierda a derecha."""
    [hoja] = [h for h in hojas(pdf) if any(t == texto for *_, t in h.textos)]
    x, y = hoja.donde(texto)
    return [t for suya, _y, t in hoja.en_la_franja(y, y) if suya > x]


_CON_CIFRAS = {b"w", b"rg", b"m", b"l", b"re"}


def _leer(pagina) -> Hoja:
    rayas, rellenos, textos = [], [], []
    estado = {"w": 1.0, "rg": (0.0, 0.0, 0.0)}
    guardados, desde, rectangulos = [], None, []

    def en_la_hoja(x, y, cm):
        return x * cm[0] + y * cm[2] + cm[4], x * cm[1] + y * cm[3] + cm[5]

    def visitar(operador, operandos, cm, _tm):
        nonlocal desde, estado
        valores = [float(v) for v in operandos] if operador in _CON_CIFRAS else []
        if operador == b"q":
            guardados.append(dict(estado))
        elif operador == b"Q":
            estado = guardados.pop()
        elif operador == b"w":
            estado["w"] = valores[0]
        elif operador == b"rg":
            estado["rg"] = tuple(valores)
        elif operador == b"m":
            desde = en_la_hoja(*valores, cm)
        elif operador == b"l":
            hasta = en_la_hoja(*valores, cm)
            if desde and abs(desde[1] - hasta[1]) < 0.01:
                x0, x1 = sorted((desde[0], hasta[0]))
                rayas.append(Raya(x0, x1, desde[1], estado["w"]))
            desde = hasta
        elif operador == b"re":
            x, y, ancho, alto = valores
            (xa, ya), (xb, yb) = en_la_hoja(x, y, cm), en_la_hoja(x + ancho, y + alto, cm)
            rectangulos.append((*sorted((xa, xb)), *sorted((ya, yb))))
        elif operador in (b"f", b"f*", b"B", b"B*"):
            color = tuple(round(v, 6) for v in estado["rg"])
            rellenos.extend(Relleno(color, *rectangulo) for rectangulo in rectangulos)
            rectangulos.clear()
        elif operador in (b"n", b"S"):
            rectangulos.clear()

    def visitar_texto(texto, cm, tm, _fuente, _tamano):
        if texto.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            textos.append((x, y, " ".join(texto.split())))

    pagina.extract_text(visitor_operand_before=visitar, visitor_text=visitar_texto)
    return Hoja(rayas, rellenos, textos)
