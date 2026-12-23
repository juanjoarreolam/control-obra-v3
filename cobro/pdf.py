"""El PDF de la estimación al cliente (#205): carta horizontal, con ReportLab, en cinco secciones
(Carátula, Estimación, Generador, Croquis y Reporte fotográfico), el encabezado del contrato y el
pie de firmas en cada hoja.

    de_la_estimacion(estimacion, *, definitivo=False, fecha=None) -> bytes   # PdfRechazado
    peso_estimado(contenido) -> int     # bytes; el borrador avisa si rebasa PESO_MAXIMO

- **Borrador** (`definitivo=False`): marca de agua «BORRADOR» en cada hoja; el pie lleva el
  nombre y el cargo de los firmantes, **nunca** su imagen de firma (ADR 0007). Una foto o un
  plano que ya no está en el bucket o que no se puede leer (p. ej. una foto HEIC o en otro formato
  que no sea JPEG, PNG ni WebP, una con un EXIF que no se entiende, o una imagen de más megapíxeles
  que los que abre `compras.imagenes.abrir`, o un plano en PDF con contraseña, dañado o sin
  páginas) sale como un recuadro con el aviso, para que el borrador se pueda revisar igual.
- **Definitivo** (lo genera #206 al emitir, una sola vez): sin marca de agua y con la imagen de
  firma de cada firmante en cada hoja. Ahí una imagen que falta rechaza el PDF (`PdfRechazado`,
  con el concepto) en lugar de salir con un hueco.

Lo que imprime sale de `cobro.estimaciones.de` y `cobro.caratula.de`; las fotos, los planos y
las firmas se leen del bucket (`archivos.leer`). Si el bucket no responde, sale
`archivos.AlmacenamientoNoDisponible` tal cual.

Peso y memoria (instancia de 512 MB: las pantallas lo arman de uno en uno, `archivos.turno`): las
imágenes se leen y se reducen una por una, al dibujarlas, y van a archivos temporales que ReportLab
incrusta por ruta (un plano que sirve a varios conceptos se incrusta una sola vez). Cada foto se
reduce a 1600 px de lado y JPEG; si aun así pesa más de `TOPE_POR_FOTO`, se baja la calidad y luego
el tamaño. Un plano PNG de más del doble de la hoja a 300 dpi, o de más de 25 megapíxeles, se
reduce a la hoja a 300 dpi; se abre hasta de 40 megapíxeles (`imagenes.PIXELES_DE_UN_PLANO`). Un
plano en PDF se pega, vectorial, sobre su hoja del croquis con pypdf al final.
"""

import contextlib
import datetime
import io
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import pypdf
from django.utils import timezone
from PIL import Image
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

import archivos
from almacen.cifras import cifra
from cobro import caratula, estimaciones, firmantes
from cobro.models import EstimacionAlCliente, Papel
from compras import imagenes as imagenes_subidas
from cuentas.fechas import fecha as escrita

# ReportLab guarda las imágenes en ASCII85 por omisión: pesan 25 % más y codificarlas en Python
# puro tarda decenas de segundos con 80 fotos, y un PDF binario no lo necesita. Es un ajuste global,
# así que se apaga una vez para todo el proceso: cambiarlo en cada PDF se cruza entre hilos.
rl_config.useA85 = 0

# Lo que acepta el cliente por correo; el borrador avisa si se rebasa.
PESO_MAXIMO = 20 * archivos.MEGA
TOPE_POR_FOTO = 180 * 1024
LADO_DE_FOTO = 1600
FOTOS_POR_HOJA = 4
_ALTO_MINIMO_DE_UNA_FOTO = 4 * cm
_RELLENO_DE_LA_TABLA = 7  # arriba y abajo de cada renglón, 3 y 3, y un punto de holgura
_PESO_BASE = 300 * 1024  # texto, tablas y fuentes de un PDF sin imágenes, de sobra

PAGINA = landscape(letter)
MARGEN = 1.2 * cm
ANCHO_UTIL = PAGINA[0] - 2 * MARGEN
_DPI_DEL_PLANO = 300

_NORMAL = ParagraphStyle("normal", fontName="Helvetica", fontSize=8, leading=10)
_CHICO = ParagraphStyle("chico", parent=_NORMAL, fontSize=7, leading=8.5)
_CHICO_DERECHA = ParagraphStyle("chico_derecha", parent=_CHICO, alignment=TA_RIGHT)
_CHICO_CENTRO = ParagraphStyle("chico_centro", parent=_CHICO, alignment=TA_CENTER)
_NEGRITA = ParagraphStyle("negrita", parent=_CHICO, fontName="Helvetica-Bold")
_NEGRITA_DERECHA = ParagraphStyle("negrita_derecha", parent=_NEGRITA, alignment=TA_RIGHT)
_SECCION = ParagraphStyle(
    "seccion", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=13, leading=16, spaceAfter=6
)
_SUBTITULO = ParagraphStyle(
    "subtitulo", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=9, leading=11, spaceAfter=3
)
_AVISO = ParagraphStyle("aviso", parent=_NORMAL, textColor=colors.HexColor("#8a5a00"))
_REJILLA = [
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
    ("TOPPADDING", (0, 0), (-1, -1), 1.5),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
]

_INSTRUCTIVO = [
    "Importe: volumen de esta estimación por el precio alzado (P.A.) de cada concepto del "
    "catálogo del contrato.",
    "Avance financiero y físico: importe de la estimación entre el monto vigente del contrato "
    "(monto original más convenios modificatorios).",
    "Amortización: cada anticipo y el apoyo complementario amortizan su parte del monto vigente "
    "sobre el importe, hasta agotar su saldo por amortizar.",
    "Retenciones: el porcentaje de retención del contrato sobre el importe; una liberación es una "
    "retención negativa y se explica en las notas.",
    "Líquido a pagar: importe menos amortizaciones, retenciones, deducciones y penalizaciones. "
    "Sin IVA.",
]


class PdfRechazado(Exception):
    """El PDF definitivo no se puede armar; el mensaje es para quien emite."""


def de_la_estimacion(
    estimacion: EstimacionAlCliente,
    *,
    definitivo: bool = False,
    fecha: datetime.date | None = None,
) -> bytes:
    """El PDF de la estimación. `fecha` es la de la estimación (la de hoy si no se da)."""
    contenido = estimaciones.de(estimacion)
    la_caratula = caratula.de(estimacion, contenido)
    with tempfile.TemporaryDirectory(prefix="estimacion-") as carpeta:
        imagenes = _Imagenes(Path(carpeta), definitivo)
        armado = _Armado(
            estimacion, contenido, la_caratula, imagenes, fecha or timezone.localdate()
        )
        salida = armado.construir()
    if imagenes.planos_en_pdf:
        salida = _pegar_planos(salida, imagenes.planos_en_pdf)
    return salida


def peso_estimado(contenido: estimaciones.Contenido) -> int:
    """Cuánto pesaría el PDF, de sobra: el tope de cada foto más lo que pesan sus planos en el
    bucket (cada uno una vez). Pide al bucket el tamaño de los planos (no los baja); un plano que
    ya no está no cuenta."""
    fotos = sum(len(c.fotos) for c in contenido.estimados)
    planos = {p.archivo for c in contenido.estimados for p in c.concepto.planos.all()}
    peso = _PESO_BASE + fotos * TOPE_POR_FOTO
    for clave in planos:
        with contextlib.suppress(archivos.ArchivoInexistente):
            peso += archivos.tamano(clave)
    return peso


# El armado.


class _Armado:
    def __init__(self, estimacion, contenido, la_caratula, imagenes, fecha):
        self.estimacion = estimacion
        self.contrato = estimacion.contrato
        self.contenido = contenido
        self.caratula = la_caratula
        self.imagenes = imagenes
        self.fecha = fecha
        self.importes_por_hoja: dict[int, Decimal] = defaultdict(Decimal)
        self._acumulado = Decimal(0)

    def construir(self) -> bytes:
        self.encabezado = self._encabezado()
        _, self.alto_del_encabezado = self.encabezado.wrap(ANCHO_UTIL, PAGINA[1])
        self.pie = self._pie()
        _, self.alto_del_pie = self.pie.wrap(ANCHO_UTIL, PAGINA[1])
        arriba = MARGEN + 12 + self.alto_del_encabezado + 6
        abajo = MARGEN + self.alto_del_pie + 16  # y una línea para el total de la hoja
        marco = Frame(
            MARGEN,
            abajo,
            ANCHO_UTIL,
            PAGINA[1] - arriba - abajo,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        self.alto_del_marco = marco._aH
        salida = io.BytesIO()
        documento = BaseDocTemplate(
            salida,
            pagesize=PAGINA,
            leftMargin=MARGEN,
            rightMargin=MARGEN,
            topMargin=arriba,
            bottomMargin=abajo,
            title=f"Estimación {self.estimacion.numero} del contrato {self.contrato.numero}",
            author=self.contrato.empresa.nombre,
        )
        documento.addPageTemplates(
            [
                PageTemplate(
                    id="hoja", frames=[marco], onPage=self._al_empezar, onPageEnd=self._al_terminar
                )
            ]
        )
        documento.build(
            [
                *self._caratula(),
                PageBreak(),
                *self._estimacion(),
                PageBreak(),
                *self._generador(),
                *self._croquis(),
                *self._reporte_fotografico(),
            ],
            canvasmaker=_Hojas,
        )
        return salida.getvalue()

    # Lo que se repite en cada hoja.

    def _al_empezar(self, lienzo, documento) -> None:
        alto = PAGINA[1]
        lienzo.setFont("Helvetica-Bold", 9)
        lienzo.drawString(
            MARGEN, alto - MARGEN - 8, f"Estimación al cliente · Contrato {self.contrato.numero}"
        )
        self.encabezado.drawOn(lienzo, MARGEN, alto - MARGEN - 12 - self.alto_del_encabezado)
        self.pie.drawOn(lienzo, MARGEN, MARGEN)

    def _al_terminar(self, lienzo, documento) -> None:
        """La marca de agua del borrador, encima de todo (también de fotos y planos), y al pie
        de cada hoja de la sección Estimación el total de la hoja y el acumulado."""
        if not self.imagenes.definitivo:
            lienzo.saveState()
            lienzo.setFont("Helvetica-Bold", 110)
            lienzo.setFillColor(colors.red, alpha=0.15)
            lienzo.translate(PAGINA[0] / 2, PAGINA[1] / 2)
            lienzo.rotate(30)
            lienzo.drawCentredString(0, -40, "BORRADOR")
            lienzo.restoreState()
        del_la_hoja = self.importes_por_hoja.get(lienzo.getPageNumber())
        if del_la_hoja is None:
            return
        self._acumulado += del_la_hoja
        lienzo.setFont("Helvetica-Bold", 8)
        lienzo.drawRightString(
            PAGINA[0] - MARGEN,
            MARGEN + self.alto_del_pie + 5,
            f"Total de esta hoja {_pesos(del_la_hoja)} · Acumulado {_pesos(self._acumulado)}",
        )

    def _encabezado(self) -> Table:
        contrato, obra = self.contrato, self.contrato.obra
        vigente = self.caratula.monto_vigente
        por_vivienda = self.caratula.monto_por_vivienda
        anticipos = list(contrato.anticipos.all())
        convenios = list(contrato.convenios.all())
        apoyo = (
            f"{_pesos(contrato.apoyo_complementario)} del {escrita(contrato.fecha_del_apoyo)}"
            if contrato.apoyo_complementario is not None
            else "Sin apoyo complementario"
        )
        columnas = [
            [
                _dato("Proyecto", obra.nombre),
                _dato("Empresa", contrato.empresa.nombre),
                _dato("Ubicación", obra.domicilio or "Sin domicilio"),
            ],
            [
                Paragraph(f"<b>Contrato {_texto(contrato.numero)}</b>", _CHICO),
                _dato("Periodo", f"{escrita(contrato.inicio)} al {escrita(contrato.fin)}"),
                _dato("Monto del contrato", _pesos(contrato.monto_original)),
                *(
                    [_dato("Monto vigente", _pesos(vigente))]
                    if vigente != contrato.monto_original
                    else []
                ),
                _dato("Viviendas contractuales", str(contrato.viviendas)),
                _dato(
                    "Monto por vivienda", _pesos(por_vivienda) if por_vivienda is not None else "-"
                ),
                _dato("Apoyo complementario", apoyo),
            ],
            [
                Paragraph("<b>Anticipos</b>", _CHICO),
                *[
                    Paragraph(
                        f"{_texto(a.numero)} · {escrita(a.fecha)} · {_pesos(a.monto)}", _CHICO
                    )
                    for a in anticipos
                ],
                *([] if anticipos else [Paragraph("Sin anticipos", _CHICO)]),
                Paragraph("<b>Convenios modificatorios</b>", _CHICO),
                *[
                    Paragraph(
                        f"{_texto(c.numero)} · {escrita(c.inicio)} al {escrita(c.fin)} · "
                        f"{_pesos(c.monto)} · {_texto(c.tipos_legibles)}",
                        _CHICO,
                    )
                    for c in convenios
                ],
                *([] if convenios else [Paragraph("Sin convenios", _CHICO)]),
            ],
            [
                Paragraph(f"<b>Estimación {self.estimacion.numero}</b>", _CHICO),
                _dato(
                    "Periodo",
                    f"{escrita(self.estimacion.inicio)} al {escrita(self.estimacion.fin)}",
                ),
                _dato("Fecha", escrita(self.fecha)),
                _dato("Viviendas a construir en el periodo", str(self.contenido.viviendas)),
            ],
        ]
        tabla = Table([columnas], colWidths=[ANCHO_UTIL * p for p in (0.24, 0.26, 0.30, 0.20)])
        tabla.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
                    ("LINEBEFORE", (1, 0), (-1, -1), 0.25, colors.grey),
                ]
            )
        )
        return tabla

    def _pie(self) -> Table:
        """Realizó y Autorizó: la imagen de firma (solo en el definitivo), la raya, el nombre y
        el cargo."""
        celdas = []
        for papel, firmante in firmantes.de(self.contrato):
            firma = Spacer(0, 1.1 * cm)
            if firmante is not None and self.imagenes.definitivo:
                firma = _Imagen(4.5 * cm, 1.1 * cm, lambda f=firmante: self.imagenes.firma(f))
            celdas.append(
                [
                    Paragraph(Papel(papel).label, _CHICO_CENTRO),
                    firma,
                    HRFlowable(width=6 * cm, thickness=0.5, color=colors.black, spaceAfter=2),
                    Paragraph(_texto(firmante.nombre) if firmante else "&nbsp;", _NEGRITA_CENTRO),
                    Paragraph(
                        _texto(firmante.cargo) if firmante else "Sin firmante", _CHICO_CENTRO
                    ),
                ]
            )
        tabla = Table([celdas], colWidths=[ANCHO_UTIL / 2] * 2)
        tabla.setStyle(
            TableStyle(
                [
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        return tabla

    # 1. Carátula.

    def _caratula(self) -> list:
        la_caratula = self.caratula
        titulos = [
            "Núm.",
            "Periodo",
            "Avance",
            "Importe",
            "%",
            "Amortización de anticipo",
            "Amortización del apoyo",
            "Deducciones",
            "Retenciones",
            "Penalizaciones",
            "Total de descuentos",
            "Líquido a pagar",
        ]
        filas = [[Paragraph(f"<b>{t}</b>", _CHICO) for t in titulos]]
        estilo = list(_REJILLA)
        for fila in la_caratula.filas:
            e = fila.estimacion
            numero = f"<b>{e.numero}</b>"
            if e.es_borrador and not self.imagenes.definitivo:
                numero += "<br/>borrador"
            arriba = len(filas)
            filas.append(
                [
                    Paragraph(numero, _CHICO),
                    Paragraph(f"{escrita(e.inicio)} al {escrita(e.fin)}", _CHICO),
                    Paragraph("Financiero", _CHICO),
                    _derecha(_pesos(fila.importe)),
                    _derecha(f"{fila.porcentaje} %"),
                    _derecha(_pesos(fila.amortizacion_de_anticipos)),
                    _derecha(_pesos(fila.amortizacion_del_apoyo)),
                    _derecha(_pesos(fila.deducciones)),
                    _derecha(_pesos(fila.retenciones)),
                    _derecha(_pesos(fila.penalizaciones)),
                    _derecha(_pesos(fila.total_de_descuentos)),
                    Paragraph(f"<b>{_pesos(fila.liquido)}</b>", _CHICO_DERECHA),
                ]
            )
            filas.append(
                ["", "", Paragraph("Físico", _CHICO), "", _derecha(f"{fila.porcentaje} %")]
                + [""] * 7
            )
            estilo += [
                ("SPAN", (0, arriba), (0, arriba + 1)),
                ("SPAN", (1, arriba), (1, arriba + 1)),
            ]
        importe = la_caratula.importe_acumulado
        filas.append(
            [
                Paragraph("<b>Total</b>", _CHICO),
                "",
                "",
                _derecha(f"<b>{_pesos(importe)}</b>"),
                _derecha(f"<b>{la_caratula.porcentaje_acumulado} %</b>"),
                *[
                    _derecha(_pesos(sum((que(f) for f in la_caratula.filas), Decimal(0))))
                    for que in (
                        lambda f: f.amortizacion_de_anticipos,
                        lambda f: f.amortizacion_del_apoyo,
                        lambda f: f.deducciones,
                        lambda f: f.retenciones,
                        lambda f: f.penalizaciones,
                        lambda f: f.total_de_descuentos,
                    )
                ],
                _derecha(f"<b>{_pesos(la_caratula.liquido_acumulado)}</b>"),
            ]
        )
        anchos = [1.9, 3.4, 1.9, 2.6, 1.5, 2.6, 2.6, 2.4, 2.4, 2.6, 2.6, 2.6]
        escala = ANCHO_UTIL / (sum(anchos) * cm)
        tabla = Table(filas, colWidths=[a * cm * escala for a in anchos], repeatRows=1)
        tabla.setStyle(TableStyle(estilo))

        saldos = [
            ("Monto vigente del contrato", la_caratula.monto_vigente),
            ("Saldo por ejercer", la_caratula.saldo_por_ejercer),
            ("Saldo por amortizar de anticipos", la_caratula.saldo_por_amortizar),
        ]
        if la_caratula.saldo_del_apoyo is not None:
            saldos.append(
                ("Saldo por amortizar del apoyo complementario", la_caratula.saldo_del_apoyo)
            )
        tabla_de_saldos = Table(
            [[Paragraph(f"<b>{n}</b>", _CHICO), _derecha(_pesos(m))] for n, m in saldos],
            colWidths=[7 * cm, 3.5 * cm],
            hAlign="LEFT",
        )
        tabla_de_saldos.setStyle(TableStyle(_REJILLA[:2] + _REJILLA[3:]))
        return [
            Paragraph("Carátula", _SECCION),
            tabla,
            Spacer(0, 0.3 * cm),
            tabla_de_saldos,
            Spacer(0, 0.3 * cm),
            Paragraph("Notas", _SUBTITULO),
            *self._notas(),
            Spacer(0, 0.2 * cm),
            Paragraph("Instructivo", _SUBTITULO),
            *[Paragraph(f"{n}. {_texto(t)}", _CHICO) for n, t in enumerate(_INSTRUCTIVO, 1)],
        ]

    def _notas(self) -> list:
        notas = [
            n.redactada + (f" ({n.monto_en_pesos})" if n.monto is not None else "")
            for n in self.caratula.notas_al_pie
        ] or [self.caratula.sin_notas]
        return [Paragraph(_texto(n), _CHICO) for n in notas]

    # 2. Estimación.

    def _estimacion(self) -> list:
        titulos = [
            ("Clave", False),
            ("Concepto", False),
            ("Unidad", False),
            ("Contractual", True),
            ("P.A.", True),
            ("Importe presupuestado", True),
            ("Estimación anterior", True),
            ("Acumulado anterior", True),
            ("Esta estimación", True),
            ("Acumulado", True),
            ("Importe", True),
        ]
        filas = [
            [Paragraph(f"<b>{t}</b>", _NEGRITA_DERECHA if d else _NEGRITA) for t, d in titulos]
        ]
        estilo = list(_REJILLA)
        for grupo in self.contenido.grupos:
            estilo += [
                ("SPAN", (0, len(filas)), (-1, len(filas))),
                ("BACKGROUND", (0, len(filas)), (-1, len(filas)), colors.HexColor("#f6f6f6")),
            ]
            filas.append([Paragraph(f"<b>{_texto(grupo.etiqueta)}</b>", _CHICO)] + [""] * 10)
            for c in grupo.filas:
                filas.append(self._renglon_de_la_estimacion(c))
            # El subtotal no es un `_Importe`: no cuenta otra vez en el total de la hoja.
            estilo.append(("SPAN", (0, len(filas)), (-2, len(filas))))
            filas.append(
                [_derecha(f"<b>Subtotal de {_texto(grupo.etiqueta)}</b>")]
                + [""] * 9
                + [_derecha(f"<b>{_pesos(grupo.subtotal)}</b>")]
            )
        filas.append(
            [Paragraph("<b>Total de la estimación</b>", _CHICO)]
            + [""] * 9
            + [_derecha(f"<b>{_pesos(self.contenido.importe)}</b>")]
        )
        estilo.append(("SPAN", (0, len(filas) - 1), (-2, len(filas) - 1)))
        anchos = [2.6, 5.6, 1.9, 2.0, 2.2, 2.6, 2.1, 2.1, 2.1, 2.1, 2.6]
        escala = ANCHO_UTIL / (sum(anchos) * cm)
        # `splitInRow`: la descripción de un concepto no tiene tope, y el renglón que no cabe en una
        # hoja sigue en la otra. Su importe se dibuja (y se suma) una vez, donde empieza.
        tabla = Table(
            filas, colWidths=[a * cm * escala for a in anchos], repeatRows=1, splitInRow=1
        )
        tabla.setStyle(TableStyle(estilo))
        return [Paragraph("Estimación", _SECCION), tabla]

    def _renglon_de_la_estimacion(self, c) -> list:
        concepto = c.concepto
        return [
            Paragraph(_texto(concepto.clave), _CHICO),
            Paragraph(_texto(concepto.descripcion), _CHICO),
            Paragraph(_texto(concepto.unidad), _CHICO),
            _derecha(cifra(concepto.cantidad)),
            _derecha(_pesos(concepto.precio_alzado)),
            _derecha(_pesos(c.importe_presupuestado)),
            _derecha(cifra(c.volumen_anterior)),
            _derecha(cifra(c.acumulado_anterior)),
            _derecha(f"<b>{cifra(c.de_esta)}</b>"),
            _derecha(cifra(c.acumulado)),
            _Importe(c.importe, self.importes_por_hoja),
        ]

    # 3. Generador.

    def _generador(self) -> list:
        partes: list = [Paragraph("Generador", _SECCION)]
        if not self.contenido.estimados:
            partes.append(Paragraph("Ningún concepto lleva volumen en esta estimación.", _NORMAL))
        for c in self.contenido.estimados:
            concepto = c.concepto
            partes.append(
                Paragraph(
                    f"{_texto(concepto.clave)} · {_texto(concepto.descripcion)} · "
                    f"{cifra(c.de_esta)} {_texto(concepto.unidad)}",
                    _SUBTITULO,
                )
            )
            if c.unidades:
                titulos = ["Manzana", "Edificio", "Nivel", "Orientación", "Cantidad"]
                filas = [
                    [u.manzana, u.nombre_del_lote, u.etiqueta, u.orientacion, "1"]
                    for u in c.unidades
                ]
                anchos = [4, 9, 3, 4, 3]
            else:
                titulos = ["Dónde", "Cantidad"]
                filas = [[r.texto, cifra(r.cantidad)] for r in c.generador_a_mano]
                anchos = [20, 3]
            datos = [[Paragraph(f"<b>{t}</b>", _NEGRITA) for t in titulos]]
            datos += [
                [Paragraph(_texto(v), _CHICO) for v in fila[:-1]] + [_derecha(fila[-1])]
                for fila in filas
            ]
            datos.append(
                [Paragraph("<b>Total</b>", _CHICO)]
                + [""] * (len(titulos) - 2)
                + [_derecha(f"<b>{cifra(c.de_esta)}</b>")]
            )
            tabla = Table(datos, colWidths=[a * cm for a in anchos], repeatRows=1, hAlign="LEFT")
            tabla.setStyle(TableStyle(_REJILLA))
            partes += [tabla, Spacer(0, 0.3 * cm)]
        return partes

    # 4. Croquis.

    def _croquis(self) -> list:
        partes: list = []
        for c in self.contenido.estimados:
            planos = list(c.concepto.planos.all()) or [None]
            for plano in planos:
                partes += [
                    PageBreak(),
                    *self._titulo_por_concepto("Croquis", c, partes),
                    Paragraph(
                        f"Plano de conjunto: {_texto(plano.nombre)}"
                        if plano
                        else "El concepto no tiene plano de conjunto asignado.",
                        _NORMAL if plano else _AVISO,
                    ),
                ]
                if plano:
                    partes.append(_Plano(plano, c.concepto, self.imagenes))
        return partes

    # 5. Reporte fotográfico.

    def _reporte_fotografico(self) -> list:
        partes: list = []
        for c in self.contenido.estimados:
            grupos = [
                c.fotos[i : i + FOTOS_POR_HOJA] for i in range(0, len(c.fotos), FOTOS_POR_HOJA)
            ]
            for numero, fotos in enumerate(grupos or [[]], start=1):
                titulo = self._titulo_por_concepto("Reporte fotográfico", c, partes)
                partes.append(PageBreak())
                if not fotos:
                    partes += [*titulo, Paragraph("El concepto no tiene fotos.", _AVISO)]
                    continue
                if len(grupos) > 1:
                    titulo.append(Paragraph(f"Fotos, hoja {numero} de {len(grupos)}", _CHICO))
                partes += [*titulo, *self._cuadricula(c, fotos, titulo)]
        return partes

    def _cuadricula(self, c, fotos, titulo: list) -> list:
        """Las fotos de una hoja, a lo más `FOTOS_POR_HOJA`, en lo que deja libre su `titulo`; si la
        descripción es tan larga que deja muy poco, en la hoja siguiente, para ellas solas."""
        ocupado = sum(
            p.wrap(ANCHO_UTIL, self.alto_del_marco)[1] + p.getSpaceAfter() for p in titulo
        )
        libre = self.alto_del_marco - ocupado
        aparte = libre < 2 * _ALTO_MINIMO_DE_UNA_FOTO
        if aparte:
            libre = self.alto_del_marco
        # Cada renglón lleva el relleno de la tabla; de más de lo de siempre no crece.
        alto = min((self.alto_del_marco - 2.2 * cm) / 2, libre / 2 - _RELLENO_DE_LA_TABLA)
        ancho = ANCHO_UTIL / 2 - 0.4 * cm
        celdas = [
            _Imagen(ancho, alto, lambda f=f: self.imagenes.foto(f.clave, c.concepto)) for f in fotos
        ]
        celdas += [""] * (FOTOS_POR_HOJA - len(celdas))
        tabla = Table([celdas[:2], celdas[2:]], colWidths=[ANCHO_UTIL / 2] * 2)
        tabla.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER")]))
        return [PageBreak(), tabla] if aparte else [tabla]

    def _titulo_por_concepto(self, seccion: str, c, partes: list) -> list:
        """El nombre de la sección (solo en su primera hoja) y el del concepto."""
        concepto = c.concepto
        titulo = (
            []
            if any(getattr(p, "seccion", None) == seccion for p in partes)
            else [_Seccion(seccion)]
        )
        return [
            *titulo,
            Paragraph(
                f"{_texto(concepto.clave)} · {_texto(concepto.descripcion)} · "
                f"{cifra(c.de_esta)} {_texto(concepto.unidad)}",
                _SUBTITULO,
            ),
        ]


class _Seccion(Paragraph):
    def __init__(self, seccion: str):
        super().__init__(seccion, _SECCION)
        self.seccion = seccion


# Las imágenes: se leen del bucket y se preparan al dibujarlas.


@dataclass(frozen=True)
class _PlanoEnPdf:
    hoja: int  # desde 0
    caja: tuple[float, float, float, float]  # x, y, ancho, alto
    datos: bytes


class _Imagenes:
    """Lee del bucket y deja en `carpeta` lo que ReportLab incrusta por ruta."""

    def __init__(self, carpeta: Path, definitivo: bool):
        self.carpeta = carpeta
        self.definitivo = definitivo
        self.planos_en_pdf: list[_PlanoEnPdf] = []
        self._planos: dict[str, Path | bytes | None] = {}
        self._firmas: dict[str, Path | None] = {}
        self._contador = 0

    def foto(self, clave: str, concepto) -> Path | None:
        datos = self._leer(clave, f"Una foto de {concepto.clave}")
        if datos is None:
            return None
        try:
            imagen = imagenes_subidas.abrir(
                datos,
                formatos=imagenes_subidas.FORMATOS_DE_FOTO,
                lado=LADO_DE_FOTO,
                derecha=True,
            )
            imagen = imagen.convert("RGB")
            imagen.thumbnail(
                (LADO_DE_FOTO, LADO_DE_FOTO), Image.Resampling.LANCZOS, reducing_gap=None
            )
        except (imagenes_subidas.ImagenIlegible, OSError) as error:
            return self._ilegible(f"Una foto de {concepto.clave}", error)
        return self._escribir(_jpeg_de_hasta(imagen, TOPE_POR_FOTO), "jpg")

    def plano(self, plano, concepto) -> Path | bytes | None:
        """La ruta del PNG, o los bytes del PDF (se pega al final)."""
        if plano.archivo not in self._planos:
            self._planos[plano.archivo] = self._preparar_plano(plano, concepto)
        return self._planos[plano.archivo]

    def firma(self, firmante) -> Path | None:
        if firmante.firma not in self._firmas:
            self._firmas[firmante.firma] = self._preparar_firma(firmante)
        return self._firmas[firmante.firma]

    def _preparar_firma(self, firmante) -> Path | None:
        datos = self._leer(firmante.firma, f"La firma de {firmante.nombre}")
        if datos is None:
            return None
        try:
            imagenes_subidas.abrir(datos)  # ReportLab la vuelve a decodificar al dibujarla
        except imagenes_subidas.ImagenIlegible as error:
            return self._ilegible(f"La firma de {firmante.nombre}", error)
        return self._escribir(datos, "png" if _es_png(datos) else "jpg")

    def _preparar_plano(self, plano, concepto):
        que = f"El plano «{plano.nombre}» de {concepto.clave}"
        datos = self._leer(plano.archivo, que)
        if datos is None:
            return None
        if plano.es_pdf:
            # Se abre aquí, donde todavía puede salir su recuadro; se pega al final.
            try:
                caja = _primera_pagina(datos).mediabox
                if caja.width <= 0 or caja.height <= 0:
                    raise ValueError("La primera página no tiene medidas.")
            except Exception as error:  # pypdf lanza de todo con un archivo dañado
                return self._ilegible(que, error, "¿pide contraseña o está dañado?")
            return datos
        try:
            imagen = imagenes_subidas.abrir(
                datos,
                formatos=imagenes_subidas.FORMATOS_DE_PLANO,
                pixeles=imagenes_subidas.PIXELES_DE_UN_PLANO,
            )
        except imagenes_subidas.ImagenIlegible as error:
            return self._ilegible(que, error)
        tope = (
            int(ANCHO_UTIL / 72 * _DPI_DEL_PLANO),
            int(PAGINA[1] / 72 * _DPI_DEL_PLANO),
        )
        # Hasta el doble de 300 dpi se queda como está (reducirlo poco cuesta y no aligera); más
        # que eso se reduce a 300 dpi. También el que pasa del tope de las demás imágenes: lo que
        # ReportLab vuelve a decodificar al dibujarlo no pasa de ahí.
        muchos_pixeles = imagen.width * imagen.height > imagenes_subidas.PIXELES_MAXIMOS
        if imagen.width > 2 * tope[0] or imagen.height > 2 * tope[1] or muchos_pixeles:
            imagen.thumbnail(tope, Image.Resampling.LANCZOS)
            salida = io.BytesIO()
            imagen.save(salida, "PNG", compress_level=1)
            datos = salida.getvalue()
        return self._escribir(datos, "png")

    def _leer(self, clave: str, que: str) -> bytes | None:
        try:
            return archivos.leer(clave)
        except archivos.ArchivoInexistente:
            if self.definitivo:
                raise PdfRechazado(f"{que} ya no está en el almacenamiento.") from None
            return None

    def _ilegible(
        self, que: str, error: Exception, por_que: str = "¿HEIC, dañada o demasiado grande?"
    ) -> None:
        if self.definitivo:
            raise PdfRechazado(f"{que} no se puede leer ({por_que}).") from error
        return None

    def _escribir(self, datos: bytes, extension: str) -> Path:
        self._contador += 1
        ruta = self.carpeta / f"{self._contador}.{extension}"
        ruta.write_bytes(datos)
        return ruta


def _jpeg_de_hasta(imagen: Image.Image, tope: int) -> bytes:
    """El JPEG de la imagen que pesa a lo más `tope`: baja la calidad y, si no basta, el
    tamaño."""
    for calidad in (75, 55):
        salida = io.BytesIO()
        imagen.save(salida, "JPEG", quality=calidad)
        if salida.tell() <= tope:
            return salida.getvalue()
    while True:
        escala = (tope / salida.tell()) ** 0.5 * 0.95
        imagen = imagen.resize(
            (max(int(imagen.width * escala), 1), max(int(imagen.height * escala), 1)),
            Image.Resampling.LANCZOS,
        )
        salida = io.BytesIO()
        imagen.save(salida, "JPEG", quality=55)
        if salida.tell() <= tope:
            return salida.getvalue()


def _es_png(datos: bytes) -> bool:
    return datos.startswith(b"\x89PNG")


class _Imagen(Flowable):
    """Una imagen en una caja fija: `fuente()` da la ruta al dibujarla (None: no se pudo leer)."""

    def __init__(self, ancho: float, alto: float, fuente):
        super().__init__()
        self.ancho, self.alto, self.fuente = ancho, alto, fuente

    def wrap(self, *_):
        return self.ancho, self.alto

    def draw(self):
        ruta = self.fuente()
        if ruta is None:
            _hueco(self.canv, self.ancho, self.alto, "No se pudo leer la imagen.")
            return
        self.canv.drawImage(
            str(ruta), 0, 0, self.ancho, self.alto, preserveAspectRatio=True, mask="auto"
        )


class _Plano(Flowable):
    """El plano de conjunto en lo que queda de la hoja. Un PNG se dibuja; un PDF se pega al final
    sobre esta caja (`_pegar_planos`)."""

    def __init__(self, plano, concepto, imagenes: _Imagenes):
        super().__init__()
        self.plano, self.concepto, self.imagenes = plano, concepto, imagenes

    def wrap(self, ancho, alto):
        self.ancho, self.alto = ancho, alto - 6
        return self.ancho, self.alto

    def drawOn(self, lienzo, x, y, _sW=0):
        self._en = (x, y)
        super().drawOn(lienzo, x, y, _sW)

    def draw(self):
        fuente = self.imagenes.plano(self.plano, self.concepto)
        if fuente is None:
            _hueco(self.canv, self.ancho, self.alto, "No se pudo leer el plano.")
        elif isinstance(fuente, bytes):
            x, y = self._en
            self.imagenes.planos_en_pdf.append(
                _PlanoEnPdf(self.canv.getPageNumber() - 1, (x, y, self.ancho, self.alto), fuente)
            )
        else:
            self.canv.drawImage(
                str(fuente), 0, 0, self.ancho, self.alto, preserveAspectRatio=True, mask="auto"
            )


def _hueco(lienzo, ancho, alto, aviso: str) -> None:
    lienzo.saveState()
    lienzo.setStrokeColor(colors.grey)
    lienzo.rect(0, 0, ancho, alto)
    lienzo.setFont("Helvetica", 8)
    lienzo.drawCentredString(ancho / 2, alto / 2, aviso)
    lienzo.restoreState()


def _primera_pagina(datos: bytes) -> pypdf.PageObject:
    """La primera página de un plano en PDF. Uno girado se pega como se ve."""
    pagina = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(datos))).pages[0]
    if pagina.rotation:
        pagina.transfer_rotation_to_content()
    return pagina


def _pegar_planos(pdf: bytes, planos: list[_PlanoEnPdf]) -> bytes:
    """Pega la primera página de cada plano en PDF, vectorial, centrada en su caja."""
    escritor = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(pdf)))
    leidos: dict[bytes, pypdf.PageObject] = {}
    for plano in planos:
        if plano.datos not in leidos:
            leidos[plano.datos] = _primera_pagina(plano.datos)
        pagina = leidos[plano.datos]
        caja = pagina.mediabox
        x, y, ancho, alto = plano.caja
        escala = min(ancho / float(caja.width), alto / float(caja.height))
        mover_x = x + (ancho - float(caja.width) * escala) / 2 - float(caja.left) * escala
        mover_y = y + (alto - float(caja.height) * escala) / 2 - float(caja.bottom) * escala
        escritor.pages[plano.hoja].merge_transformed_page(
            pagina, pypdf.Transformation().scale(escala).translate(mover_x, mover_y)
        )
    salida = io.BytesIO()
    escritor.write(salida)
    return salida.getvalue()


class _Importe(Paragraph):
    """El importe de un concepto en la sección Estimación: al dibujarse se suma al total de su
    hoja (lo escribe `_Armado._al_terminar`)."""

    def __init__(self, monto: Decimal, por_hoja: dict[int, Decimal]):
        super().__init__(_pesos(monto), _CHICO_DERECHA)
        self.monto, self.por_hoja = monto, por_hoja

    def drawOn(self, lienzo, x, y, _sW=0):
        self.por_hoja[lienzo.getPageNumber()] += self.monto
        super().drawOn(lienzo, x, y, _sW)


class _Hojas(Canvas):
    """Escribe «Hoja n de N» en cada hoja al final, cuando ya se sabe N."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._hojas: list[dict] = []

    def showPage(self):
        self._hojas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._hojas)
        for numero, estado in enumerate(self._hojas, start=1):
            self.__dict__.update(estado)
            self.setFont("Helvetica-Bold", 9)
            self.drawRightString(
                PAGINA[0] - MARGEN, PAGINA[1] - MARGEN - 8, f"Hoja {numero:02d} de {total:02d}"
            )
            super().showPage()
        super().save()


# Formato.

_NEGRITA_CENTRO = ParagraphStyle("negrita_centro", parent=_NEGRITA, alignment=TA_CENTER)


def _dato(nombre: str, valor: str) -> Paragraph:
    return Paragraph(f"<b>{nombre}:</b> {_texto(valor)}", _CHICO)


def _derecha(texto: str) -> Paragraph:
    return Paragraph(texto, _CHICO_DERECHA)


_pesos = caratula.pesos


def _texto(valor) -> str:
    return escape(str(valor or "")).replace("\n", "<br/>")
