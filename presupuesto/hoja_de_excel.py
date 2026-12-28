"""La hoja de Excel común: un libro de una hoja que se escribe fila por fila, hacia abajo, y su
descarga. La usan el Excel de la explosión de insumos (`presupuesto.excel_de_la_explosion`) y los
de los reportes (`reportes.excel`); vive aquí, en la capa más baja que las dos alcanzan.

    hoja = Hoja("Título"); hoja.fila(*celdas); hoja.vacia(); hoja.bytes() -> bytes
    descarga(libro, "nombre.xlsx") -> HttpResponse
    al_decimo(porcentaje) -> Decimal   # el redondeo de un `PorCiento`, para quien lo escribe en
                                       # texto (`reportes.notas`): la misma cifra que su Excel
    sin_lo_que_no_admite(texto) -> str # un texto para una celda, sin los caracteres que un libro
                                       # de Excel no admite (también `compras.libro_de_previas`)

Cada celda dice qué es por su tipo:

- Un `Decimal`: un importe, a centavos (la mitad hacia arriba) y con formato de importe.
- Una `Cantidad`: completa, sin redondear, con formato de cantidad (cuatro decimales a la vista).
- Un `Factor` (el FSR): completo y sin formato.
- Un `PorCiento`: a un decimal (la mitad hacia arriba); vacío si no hay.
- Una fecha, como fecha.
- Un texto, siempre como texto, aunque empiece con «=»: openpyxl lo tomaría por una fórmula. Sin
  los caracteres que un libro de Excel no admite (los de control, que no se ven), que al escribirlo
  lo harían fallar completo.
- Lo demás, como viene.

Sin «-0.00»: lo que redondea a cero es cero. El redondeo a centavos de la hoja es el único de
esta capa (`cobro.contratos.centavos` queda arriba, donde `presupuesto` no alcanza)."""

import datetime
import io
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
IMPORTE = "#,##0.00"
CANTIDAD = "#,##0.0000"
POR_CIENTO = "0.0"
FECHA = "dd/mm/yyyy"
TEXTO = "s"  # el tipo de una celda de texto en openpyxl
_CENTAVO = Decimal("0.01")
_DECIMO = Decimal("0.1")
# Los de control que rechaza openpyxl y, además, U+FFFE y U+FFFF, que tampoco caben en un XML.
_NO_SE_ADMITEN = re.compile(f"{ILLEGAL_CHARACTERS_RE.pattern}|[{chr(0xFFFE)}{chr(0xFFFF)}]")


@dataclass(frozen=True)
class Cantidad:
    """Una cantidad (jornales, la cantidad de Opus): completa, sin redondear."""

    valor: Decimal


@dataclass(frozen=True)
class Factor:
    """Un factor (el FSR): completo y sin formato."""

    valor: Decimal


@dataclass(frozen=True)
class PorCiento:
    """Un porcentaje, a un decimal; vacío si no hay."""

    valor: Decimal | None


class Hoja:
    """Escribe filas hacia abajo, cada celda según su tipo (el docstring del módulo)."""

    def __init__(self, titulo: str):
        self.libro = Workbook()
        self.hoja = self.libro.active
        self.hoja.title = titulo
        self.filas = 0

    def fila(self, *celdas) -> None:
        self.filas += 1
        for columna, original in enumerate(celdas, start=1):
            celda = self.hoja.cell(self.filas, columna, _valor(original))
            if isinstance(original, str):
                celda.data_type = TEXTO
            formato = _formato(original)
            if formato:
                celda.number_format = formato

    def vacia(self) -> None:
        self.filas += 1

    def bytes(self) -> bytes:
        salida = io.BytesIO()
        self.libro.save(salida)
        return salida.getvalue()


def descarga(libro: bytes, nombre: str) -> HttpResponse:
    """El libro como adjunto, con `nombre` (con su `.xlsx`)."""
    respuesta = HttpResponse(libro, content_type=XLSX)
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta


def al_decimo(porcentaje: Decimal) -> Decimal:
    """A una décima, la mitad hacia arriba (6.25 es 6.3), como Avance; sin «-0.0»."""
    return porcentaje.quantize(_DECIMO, ROUND_HALF_UP) + 0


def sin_lo_que_no_admite(texto: str) -> str:
    """`texto` sin los caracteres que un libro de Excel no admite; el tabulador y el salto de línea
    se quedan."""
    return _NO_SE_ADMITEN.sub("", texto)


def _formato(celda) -> str | None:
    if isinstance(celda, PorCiento):
        return None if celda.valor is None else POR_CIENTO
    if isinstance(celda, Cantidad):
        return CANTIDAD
    if isinstance(celda, Decimal):
        return IMPORTE
    if isinstance(celda, datetime.date):
        return FECHA
    return None


def _valor(celda):
    if isinstance(celda, str):
        return sin_lo_que_no_admite(celda)
    if isinstance(celda, PorCiento):
        celda = None if celda.valor is None else al_decimo(celda.valor)
    elif isinstance(celda, Cantidad | Factor):
        celda = celda.valor
    elif isinstance(celda, Decimal):
        celda = celda.quantize(_CENTAVO, ROUND_HALF_UP)
    # Sin «-0.00»: lo que redondea a cero es cero.
    return celda + 0 if isinstance(celda, Decimal) and not celda else celda
