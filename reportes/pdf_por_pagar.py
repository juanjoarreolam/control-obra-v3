"""El PDF de «Por pagar a contratistas» (spec #909): carta horizontal, con ReportLab, como el PDF de
la estimación al cliente (`cobro.pdf`).

    del_reporte(reporte, generado) -> bytes   # `generado`: el momento en que se arma

Un encabezado con la semana y la fecha y hora de generación; luego una sección por obra con la
tabla de sus renglones de la semana, la de sus «Pendiente de semanas anteriores» si los hay y su
subtotal, que suma las dos, y al final el total general. Las columnas de la tabla, con su rótulo,
su ancho y su dato, son las de `_COLUMNAS`. Sin nada por pagar, una sola línea lo dice, sin
total. Las fechas y los pesos se escriben con `cuentas.fechas` y `cuentas.pesos`.
"""

import datetime
import io
from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from cuentas.fechas import fecha, fecha_y_hora
from cuentas.pesos import pesos
from reportes.por_pagar import DeLaObra, PorPagar, Renglon

TITULO = "Por pagar a contratistas"
ANTERIORES = "Pendiente de semanas anteriores"
NADA_POR_PAGAR = (
    "No hay nada por pagar a contratistas en esta semana ni pendiente de semanas anteriores."
)

PAGINA = landscape(letter)
MARGEN = 1.2 * cm
ANCHO_UTIL = PAGINA[0] - 2 * MARGEN

_NORMAL = ParagraphStyle("normal", fontName="Helvetica", fontSize=9, leading=11)
_CHICO = ParagraphStyle("chico", parent=_NORMAL, fontSize=7, leading=8.5)
_CHICO_DERECHA = ParagraphStyle("chico_derecha", parent=_CHICO, alignment=TA_RIGHT)
_NEGRITA = ParagraphStyle("negrita", parent=_CHICO, fontName="Helvetica-Bold")
_NEGRITA_DERECHA = ParagraphStyle("negrita_derecha", parent=_NEGRITA, alignment=TA_RIGHT)
_TITULO = ParagraphStyle(
    "titulo", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=15, leading=18, spaceAfter=4
)
_OBRA = ParagraphStyle(
    "obra", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=12, leading=15, spaceAfter=4
)
_SECCION = ParagraphStyle(
    "seccion", parent=_NORMAL, fontName="Helvetica-Bold", spaceBefore=6, spaceAfter=3
)
_TOTAL = ParagraphStyle(
    "total", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_RIGHT
)


@dataclass(frozen=True)
class _Columna:
    rotulo: str
    ancho: float | None  # en puntos; None: lo que dejan las demás
    dato: Callable[[Renglon], str]  # el texto de la celda, como lo lee `Paragraph`
    monto: bool = False  # a la derecha


def _texto(valor: str) -> str:
    return escape(valor or "")


# A 7 puntos, para que quepan las doce columnas: un monto de siete cifras, «Devoluciones» y
# «Amortización» en negritas en una línea; el periodo, «Subcontrato» y el folio, también.
_ANCHO_DEL_MONTO = 52
_COLUMNAS = (
    _Columna("Contratista", None, lambda r: _texto(r.contratista)),
    _Columna("Tipo", 46, lambda r: _texto(r.tipo)),
    _Columna("Folio", 46, lambda r: _texto(r.folio)),
    _Columna("Periodo", 88, lambda r: f"{fecha(r.inicio)} al {fecha(r.fin)}"),
    _Columna("Importe", _ANCHO_DEL_MONTO, lambda r: pesos(r.importe), monto=True),
    _Columna("Amortización", _ANCHO_DEL_MONTO, lambda r: pesos(r.amortizacion), monto=True),
    _Columna("Retención", _ANCHO_DEL_MONTO, lambda r: pesos(r.retencion), monto=True),
    _Columna("Devoluciones", _ANCHO_DEL_MONTO, lambda r: pesos(r.devoluciones), monto=True),
    _Columna("IVA", _ANCHO_DEL_MONTO, lambda r: pesos(r.iva), monto=True),
    _Columna("Deducciones", _ANCHO_DEL_MONTO, lambda r: pesos(r.deducciones), monto=True),
    _Columna("Líquido", _ANCHO_DEL_MONTO, lambda r: pesos(r.liquido), monto=True),
    _Columna("Pagado", _ANCHO_DEL_MONTO, lambda r: pesos(r.pagado), monto=True),
    _Columna("Por pagar", _ANCHO_DEL_MONTO, lambda r: f"<b>{pesos(r.por_pagar)}</b>", monto=True),
)
_FIJOS = sum(c.ancho for c in _COLUMNAS if c.ancho is not None)
_ANCHOS = [ANCHO_UTIL - _FIJOS if c.ancho is None else c.ancho for c in _COLUMNAS]


def del_reporte(reporte: PorPagar, generado: datetime.datetime) -> bytes:
    salida = io.BytesIO()
    documento = SimpleDocTemplate(
        salida,
        pagesize=PAGINA,
        leftMargin=MARGEN,
        rightMargin=MARGEN,
        topMargin=MARGEN,
        bottomMargin=MARGEN,
        title=f"{TITULO} · semana del {fecha(reporte.semana.inicio)}",
    )
    semana = f"Semana del {fecha(reporte.semana.inicio)} al {fecha(reporte.semana.fin)}"
    partes = [
        Paragraph(TITULO, _TITULO),
        Paragraph(semana, _NORMAL),
        Paragraph(f"Generado el {fecha_y_hora(generado)}", _NORMAL),
        Spacer(1, 10),
    ]
    if not reporte.obras:
        partes.append(Paragraph(NADA_POR_PAGAR, _NORMAL))
    for de_la_obra in reporte.obras:
        partes += [Paragraph(_texto(de_la_obra.obra.nombre), _OBRA), *_secciones(de_la_obra)]
        partes.append(Spacer(1, 12))
    if reporte.obras:
        partes.append(Paragraph(f"Total general {pesos(reporte.total)}", _TOTAL))
    documento.build(partes)
    return salida.getvalue()


def _secciones(de_la_obra: DeLaObra) -> list:
    """La tabla de la semana, si tiene renglones, y la de los anteriores, si los hay; la última
    cierra con el subtotal de la obra."""
    subtotal = _subtotal(de_la_obra)
    partes = []
    if de_la_obra.renglones:
        partes.append(
            _tabla(de_la_obra.renglones, cierre=None if de_la_obra.anteriores else subtotal)
        )
    if de_la_obra.anteriores:
        partes += [Paragraph(ANTERIORES, _SECCION), _tabla(de_la_obra.anteriores, cierre=subtotal)]
    return partes


def _subtotal(de_la_obra: DeLaObra) -> list:
    """El renglón del subtotal de la obra: su nombre y, en la última columna, lo que suma."""
    return [
        Paragraph(f"Subtotal de {_texto(de_la_obra.obra.nombre)}", _NEGRITA),
        *[""] * (len(_COLUMNAS) - 2),
        Paragraph(pesos(de_la_obra.subtotal), _NEGRITA_DERECHA),
    ]


def _tabla(renglones: list[Renglon], *, cierre: list | None) -> Table:
    """Los renglones bajo los rótulos de `_COLUMNAS`; con `cierre`, ese renglón al final."""
    filas = [[Paragraph(c.rotulo, _NEGRITA_DERECHA if c.monto else _NEGRITA) for c in _COLUMNAS]]
    filas += [
        [Paragraph(c.dato(r), _CHICO_DERECHA if c.monto else _CHICO) for c in _COLUMNAS]
        for r in renglones
    ]
    estilo = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    if cierre is not None:
        filas.append(cierre)
        estilo += [
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f5f5f5")),
            ("SPAN", (0, -1), (-2, -1)),
        ]
    tabla = Table(filas, colWidths=_ANCHOS, repeatRows=1)
    tabla.setStyle(TableStyle(estilo))
    return tabla
