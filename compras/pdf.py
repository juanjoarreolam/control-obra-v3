"""Los PDF de compras, en carta vertical, con ReportLab (sin dependencias del sistema: funciona
igual en Render y en Windows), en el acomodo «Dos bloques» (#653, la variante B del prototipo):
una banda con la empresa a la izquierda y el folio a la derecha, cerrada por una raya. El pedido
toma la «franja de entrega» (la variante E de su prototipo): debajo, una franja gris con la
entrega, luego «Facturar a» | «Proveedor» en dos recuadros, la tabla y, al pie, las
condiciones y la firma de «Autorizó» a la izquierda de los totales. La solicitud de cotización
lleva la banda y los recuadros, sin franja.

    del_pedido(pedido) -> bytes
    de_la_solicitud_de_cotizacion(datos: SolicitudDeCotizacion) -> bytes

La solicitud de cotización no se guarda: se arma con lo que compras eligió y se descarga. Solo
recibe lo que se imprime (`SolicitudDeCotizacion`), así que ningún dato interno (precios, costos
de Opus, partidas, lotes, folios de requisición) puede colarse al proveedor. No lleva firma.

## El pedido

Lleva un renglón por insumo del pedido (`compras.insumo_del_pedido`, ADR 0027), como lo cotizó el
proveedor: la descripción y, debajo, los folios de sus requisiciones (sin lotes ni partidas), la
cantidad (la suma de sus renglones), la unidad, el precio, la tasa de IVA y el importe, que es la
suma de los importes de sus renglones, cada uno al centavo. El IVA del total es la suma de los IVA
de los renglones más el ajuste de IVA completo del pedido (spec #681), sin renglón propio: el
proveedor solo ve el IVA ya ajustado. Así el subtotal, el IVA y el total son los del pedido al
emitirlo, al centavo. Un pedido viejo
con dos tasas o dos precios para el mismo insumo lleva un renglón por cada combinación, y cada
artículo de la bolsa lleva el suyo, al final.

Se genera en cada descarga a partir de lo guardado en el pedido (descripción, unidad, precio e
IVA se copiaron al emitirlo), así que no cambia aunque cambien la cotización o el insumo. Si
algo vuelve a quedar por pedir (cierre con faltante, devolución), el PDF sigue mostrando lo que
se pidió al emitirlo. Un pedido cancelado o rechazado lo dice bien visible (un aviso bajo el
encabezado y una marca de agua en cada hoja), para que no se mande como si siguiera vigente.

La franja lleva «Entregar en» (el nombre de la obra y el domicilio de su ficha), «Contacto en
obra» (el residente de la ficha y su teléfono) y «Compras» (quien creó el pedido y el suyo). Es
siempre la actual, también en los pedidos ya emitidos (no se copia al emitirlo); sin domicilio o
sin teléfono sale sin ese renglón, y sin residente de alta (`Obra.residente_de_alta`: la ficha
dice si el suyo está de baja) su columna queda en blanco.

En varias hojas, cada una lleva al pie «Página n de N» y repite el encabezado de la tabla; de la
segunda en adelante, un renglón arriba dice de qué pedido es. Ni los totales ni la firma pasan
solos a otra hoja: se llevan por lo menos el último insumo (`_ConSuCierre`).

Quien creó el pedido no lo firma: solo firma «Autorizó», con la firma de autorización de la obra
con que se emitió (su imagen sobre la raya y, debajo, el nombre y el cargo de quien firma, o el
cargo solo); sin ella, quien lo autorizó en la app. Si nadie lo autorizó (salió bajo el umbral,
sin firma), la firma no sale. Un pedido cancelado sale sin la imagen de la firma, aunque se haya
emitido con ella, y su «Autorizó» sigue la regla del pedido sin firma.

## Las imágenes

El logo es siempre el actual de la empresa, también en los pedidos ya emitidos: en la banda, en
lugar de la razón social. Si el almacenamiento no responde o una imagen no se puede leer, no hay
PDF (`PdfRechazado`, con el mensaje para quien lo pidió): nunca sale uno sin la imagen que le
toca.
"""

import datetime
import io
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import Literal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

import archivos
from almacen.cifras import cifra
from compras import imagenes
from compras.insumo_del_pedido import InsumoDelPedido, insumos_del_pedido
from compras.models import (
    CENTAVO,
    EstadoDePedido,
    Pedido,
    RenglonDePedido,
    UsoDelCfdi,
)
from cuentas.fechas import fecha
from cuentas.pesos import pesos
from presupuesto import vigente

# Lo que queda entre márgenes, menos los 6 puntos de relleno que el marco de la hoja deja a cada
# lado: una tabla de este ancho cae donde caen la tabla de renglones y los totales.
_ANCHO = letter[0] - 3 * cm - 12
_ALTO = letter[1] - 3 * cm - 12  # y lo que mide de alto, igual

_ESTILOS = getSampleStyleSheet()
_NORMAL = ParagraphStyle("normal", parent=_ESTILOS["Normal"], fontSize=9, leading=11)
_CHICO = ParagraphStyle("chico", parent=_NORMAL, fontSize=7.5, leading=9, textColor=colors.grey)
_TITULO = ParagraphStyle(
    "titulo", parent=_NORMAL, fontName="Helvetica-Bold", fontSize=13, leading=17
)
_DERECHA = ParagraphStyle("derecha", parent=_NORMAL, alignment=TA_RIGHT)
_ANULADO = ParagraphStyle("anulado", parent=_TITULO, fontSize=16, leading=20, textColor=colors.red)
_NEGRITA = ParagraphStyle("negrita", parent=_NORMAL, fontName="Helvetica-Bold")
_NEGRITA_CENTRO = ParagraphStyle("negrita-centro", parent=_NEGRITA, alignment=TA_CENTER)
_CHICO_CENTRO = ParagraphStyle("chico-centro", parent=_CHICO, alignment=TA_CENTER)
_ETIQUETA = ParagraphStyle(
    "etiqueta",
    parent=_NORMAL,
    fontName="Helvetica-Bold",
    fontSize=6.5,
    leading=9,
    textColor=colors.grey,
)
_ETIQUETA_DER = ParagraphStyle("etiqueta-der", parent=_ETIQUETA, alignment=TA_RIGHT)
_GRANDE_DER = ParagraphStyle(
    "grande-der", parent=_TITULO, fontSize=16, leading=20, alignment=TA_RIGHT
)
_GRANDE = ParagraphStyle("grande", parent=_NEGRITA, fontSize=12, leading=15)
_TOTAL = ParagraphStyle(
    "total", parent=_DERECHA, fontName="Helvetica-Bold", fontSize=13, leading=17
)
_GRIS_DE_LA_FRANJA = colors.HexColor("#EBEBEB")  # claro: no gasta tinta
# La cifra, a 4 cm: el total en su letra grande cabe hasta en nueve cifras enteras.
_ANCHO_DE_LOS_TOTALES = 6 * cm
_ANCHOS_DE_LOS_TOTALES = [2 * cm, _ANCHO_DE_LOS_TOTALES - 2 * cm]
_ANULADOS = (EstadoDePedido.CANCELADO, EstadoDePedido.RECHAZADO)
_LOGO_ILEGIBLE = (
    "el logo de la empresa no se puede leer. Hay que subirlo de nuevo en la pantalla de la empresa."
)
# Subir otra firma a la obra no la arregla: el pedido conserva la suya.
_FIRMA_ILEGIBLE = "la firma de autorización con que se emitió el pedido no se puede leer."


class PdfRechazado(Exception):
    """No salió el PDF (el almacenamiento no respondió o una imagen no se pudo leer); el mensaje
    es para quien lo pidió."""


@dataclass(frozen=True)
class Membrete:
    """Lo que el PDF imprime de la empresa a cuyo nombre sale: en la banda y en «Facturar a»."""

    nombre: str
    rfc: str = ""
    domicilio: str = ""
    logo: str = ""  # la clave en el bucket de su copia reducida; vacía: sin logo

    @classmethod
    def de(cls, empresa) -> "Membrete":
        return cls(empresa.nombre, empresa.rfc, empresa.domicilio, empresa.logo)


def del_pedido(pedido: Pedido) -> bytes:
    renglones = list(
        pedido.renglones.select_related(
            "renglon_de_requisicion__requisicion",
            "renglon_de_requisicion__insumo",
            *vigente.para_nombrar(
                partida="renglon_de_requisicion__partida", lote="renglon_de_requisicion__lote"
            ),
            "articulo",
        )
    )
    empresa = Membrete.de(pedido.empresa)
    anulado = pedido.estado in _ANULADOS
    lineas = [f"Fecha: {fecha(pedido.emitido_en)}"] if pedido.emitido_en else []
    contenido = _encabezado(empresa, "PEDIDO", pedido.folio, lineas)
    if anulado:
        contenido += [Spacer(0, 0.4 * cm), _aviso_de_anulado(pedido)]
    contenido += [
        Spacer(0, 0.35 * cm),
        _franja_de_entrega(pedido.obra, pedido.creado_por),
        Spacer(0, 0.25 * cm),
        _dos_cajas(_facturar_a(empresa, pedido.uso_del_cfdi), _proveedor(pedido), sombreada=None),
        Spacer(0, 0.4 * cm),
    ]
    totales = _totales(renglones, pedido.ajuste_de_iva)
    condiciones = []
    if pedido.condiciones:
        condiciones = [
            Paragraph("CONDICIONES", _ETIQUETA),
            Paragraph(_texto(pedido.condiciones), _NORMAL),
        ]
    firma = _firma(pedido)
    if condiciones and firma:
        firma = [Spacer(0, 0.7 * cm), *firma]
    contenido += _sin_cierre_suelto(
        _tabla(insumos_del_pedido(renglones)), totales, condiciones + firma
    )
    marca = _marca_de_agua(pedido.get_estado_display().upper()) if anulado else None
    return _construir(
        contenido,
        f"Pedido {pedido.folio}",
        empresa.nombre,
        marca,
        lienzo=partial(_ConPaginas, pedido=f"Pedido {pedido.folio}", resumen=_resumen(pedido)),
    )


def _sin_cierre_suelto(tabla: Table, totales: Table, a_la_izquierda: list) -> list:
    """La tabla y su cierre (las condiciones y la firma junto a los totales), de modo que no pase
    solo a otra hoja. Si con el último renglón no cabe ni en una hoja entera (unas condiciones
    larguísimas), solo los totales van juntos con él, y las condiciones y la firma corren debajo."""
    tabla.wrap(_ANCHO, _ALTO)
    encabezado_y_ultimo = tabla._rowHeights[0] + tabla._rowHeights[-1]
    aire = Spacer(0, 0.35 * cm)
    for junto, despues in (
        ([aire, _lado_a_lado(a_la_izquierda, totales)], []),
        ([aire, totales], a_la_izquierda),
    ):
        if encabezado_y_ultimo + sum(f.wrap(_ANCHO, _ALTO)[1] for f in junto) <= _ALTO:
            return [_ConSuCierre(tabla, junto), *despues]
    return [tabla, aire, totales, *a_la_izquierda]


def _lado_a_lado(izquierda: list, totales: Table) -> Table:
    tabla = Table(
        [[izquierda or "", totales]],
        colWidths=[_ANCHO - _ANCHO_DE_LOS_TOTALES, _ANCHO_DE_LOS_TOTALES],
    )
    tabla.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (0, 0), 24),
            ]
        )
    )
    return tabla


class _ConSuCierre(Flowable):
    """La tabla de renglones seguida de su cierre. Si no caben juntos en lo que queda de la hoja,
    parte la tabla dejando por lo menos su último renglón para la hoja del cierre."""

    def __init__(self, tabla: Table, cierre: list):
        super().__init__()
        self.tabla, self.cierre = tabla, cierre

    def wrap(self, ancho, alto):
        self.medidas = [f.wrap(ancho, alto) for f in (self.tabla, *self.cierre)]
        self.width, self.height = ancho, sum(a for _, a in self.medidas)
        return self.width, self.height

    def split(self, ancho, alto):
        self.wrap(ancho, alto)
        partes = self.tabla.split(ancho, min(alto, sum(self.tabla._rowHeights[:-1])))
        if len(partes) < 2:
            return []  # no hay dónde partirla: todo pasa a la hoja siguiente
        return [partes[0], _ConSuCierre(partes[1], self.cierre)]

    def draw(self):
        y = self.height
        for flowable, (ancho, alto) in zip((self.tabla, *self.cierre), self.medidas, strict=True):
            y -= alto
            # `_sW`, lo que le sobra de ancho: con él, cada uno se alinea como en la hoja.
            flowable.drawOn(self.canv, 0, y, _sW=self.width - ancho)


class _ConPaginas(Canvas):
    """Cuando son varias hojas, pone «Página n de N» al pie de cada una y, de la segunda en
    adelante, arriba de qué pedido es: guarda las hojas y las escribe al final, cuando ya se sabe
    cuántas son."""

    def __init__(self, *args, pedido: str, resumen: str, **kwargs):
        super().__init__(*args, **kwargs)
        self._pedido, self._resumen = pedido, resumen
        self._hojas = []

    def showPage(self):
        self._hojas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for hoja in self._hojas:
            self.__dict__.update(hoja)
            if len(self._hojas) > 1:
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.grey)
                self.drawRightString(
                    letter[0] - 1.5 * cm,
                    0.8 * cm,
                    f"Página {self._pageNumber} de {len(self._hojas)}",
                )
            if self._pageNumber > 1:
                self._identificar()
            super().showPage()
        super().save()

    def _identificar(self):
        """En el margen de arriba: el pedido y, a su derecha, el resumen, cortado si no cabe."""
        izquierda, derecha = 1.5 * cm + 6, letter[0] - 1.5 * cm - 6
        y = letter[1] - 1 * cm
        self.setFillColor(colors.black)
        self.setFont("Helvetica-Bold", 10)
        self.drawString(izquierda, y, self._pedido)
        x = izquierda + stringWidth(self._pedido, "Helvetica-Bold", 10) + 12
        resumen = self._resumen
        while stringWidth(resumen, "Helvetica", 8.5) > derecha - x:
            resumen = resumen[:-2] + "…"
        self.setFont("Helvetica", 8.5)
        self.drawString(x, y, resumen)
        self.setLineWidth(0.8)
        self.line(izquierda, y - 6, derecha, y - 6)


def _construir(contenido: list, titulo: str, autor: str, marca=None, lienzo=Canvas) -> bytes:
    salida = io.BytesIO()
    documento = SimpleDocTemplate(
        salida,
        pagesize=letter,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=titulo,
        author=autor,
    )
    if marca:
        documento.build(contenido, onFirstPage=marca, onLaterPages=marca, canvasmaker=lienzo)
    else:
        documento.build(contenido, canvasmaker=lienzo)
    return salida.getvalue()


def _aviso_de_anulado(pedido: Pedido) -> Table:
    """El estado, en rojo y en un recuadro: el pedido ya no es vigente."""
    detalle = "Este pedido ya no es vigente: no se surte ni se paga."
    if pedido.resuelto_en:
        detalle += f" {pedido.get_estado_display()} el {fecha(pedido.resuelto_en)}."
    datos = [
        Paragraph(f"PEDIDO {_texto(pedido.get_estado_display().upper())}", _ANULADO),
        Paragraph(detalle, _NORMAL),
    ]
    if pedido.motivo:
        datos.append(Paragraph(f"<b>Motivo:</b> {_texto(pedido.motivo)}", _NORMAL))
    tabla = Table([[datos]], colWidths=["100%"])
    tabla.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.5, colors.red)]))
    return tabla


def _marca_de_agua(texto: str):
    """Dibuja `texto` en diagonal, grande y en rojo tenue, detrás de cada hoja."""

    def dibujar(lienzo, documento) -> None:
        ancho, alto = documento.pagesize
        lienzo.saveState()
        lienzo.setFont("Helvetica-Bold", 96)
        lienzo.setFillColor(colors.red, alpha=0.15)
        lienzo.translate(ancho / 2, alto / 2)
        lienzo.rotate(45)
        lienzo.drawCentredString(0, -32, texto)
        lienzo.restoreState()

    return dibujar


def _encabezado(empresa: Membrete, etiqueta: str, en_grande: str, lineas: list[str]) -> list:
    """La banda: el logo (sin él, la razón social) a la izquierda; a la derecha `etiqueta` (si la
    hay), `en_grande` (el folio, o «Solicitud de cotización») y las `lineas`. Una raya la
    cierra."""
    izquierda = (
        _imagen(empresa.logo, imagenes.CAJA_DEL_LOGO, _LOGO_ILEGIBLE)
        if empresa.logo
        else Paragraph(_texto(empresa.nombre), _TITULO)
    )
    derecha = [Paragraph(_texto(etiqueta), _ETIQUETA_DER)] if etiqueta else []
    derecha.append(Paragraph(_texto(en_grande), _GRANDE_DER))
    derecha += [Paragraph(_texto(linea), _DERECHA) for linea in lineas]
    tabla = Table([[izquierda, derecha]], colWidths=[_ANCHO / 2] * 2)
    tabla.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    raya = HRFlowable(width="100%", thickness=1.2, color=colors.black, spaceBefore=0, spaceAfter=0)
    return [tabla, Spacer(0, 0.15 * cm), raya]


def _facturar_a(empresa: Membrete, uso_del_cfdi: str) -> list:
    """La razón social, el RFC, el domicilio y, si lo hay, el uso del CFDI («clave
    descripción»)."""
    datos = [Paragraph("FACTURAR A", _ETIQUETA), Paragraph(_texto(empresa.nombre), _NEGRITA)]
    if empresa.rfc:
        datos.append(Paragraph(f"RFC {_texto(empresa.rfc)}", _NORMAL))
    if empresa.domicilio:
        datos.append(Paragraph(_texto(empresa.domicilio), _NORMAL))
    if uso_del_cfdi:
        uso = _texto(UsoDelCfdi(uso_del_cfdi).label)
        datos += [Spacer(0, 0.1 * cm), Paragraph(f"Uso del CFDI: <b>{uso}</b>", _NORMAL)]
    return datos


def _proveedor(pedido: Pedido) -> list:
    proveedor = pedido.proveedor
    datos = [Paragraph("PROVEEDOR", _ETIQUETA), Paragraph(_texto(proveedor.nombre), _NEGRITA)]
    if proveedor.correo:
        datos.append(Paragraph(_texto(proveedor.correo), _NORMAL))
    return datos


def _franja_de_entrega(obra, quien_compra) -> Table:
    """A dónde se entrega, a quién buscar en la obra y quién compra, en una franja gris."""
    entrega = [Paragraph("ENTREGAR EN", _ETIQUETA), Paragraph(_texto(obra.nombre), _GRANDE)]
    if obra.domicilio:
        entrega.append(Paragraph(_texto(obra.domicilio), _NORMAL))
    en_obra = []
    if residente := obra.residente_de_alta:
        en_obra = _persona("CONTACTO EN OBRA", residente, _GRANDE)
    franja = Table(
        [[entrega, en_obra, _persona("COMPRAS", quien_compra, _NORMAL)]],
        colWidths=[_ANCHO * 0.46, _ANCHO * 0.29, _ANCHO * 0.25],
    )
    franja.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _GRIS_DE_LA_FRANJA),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return franja


def _persona(etiqueta: str, usuario, estilo_del_telefono: ParagraphStyle) -> list:
    """El nombre y, si lo tiene, el teléfono."""
    datos = [Paragraph(etiqueta, _ETIQUETA), Paragraph(_texto(_nombre(usuario)), _NORMAL)]
    if usuario.telefono:
        datos.append(Paragraph(_texto(usuario.telefono), estilo_del_telefono))
    return datos


def _resumen(pedido: Pedido) -> str:
    """Lo que identifica al pedido en una hoja suelta, además de su folio."""
    partes = [pedido.proveedor.nombre, f"entregar en {pedido.obra.nombre}"]
    if residente := pedido.obra.residente_de_alta:
        contacto = f"contacto en obra {_nombre(residente)}"
        if residente.telefono:
            contacto += f", {residente.telefono}"
        partes.append(contacto)
    return " · ".join(partes)


def _dos_cajas(
    izquierda: list, derecha: list, sombreada: Literal["izquierda"] | None = "izquierda"
) -> Table:
    """Dos recuadros lado a lado; `sombreada` dice cuál lleva fondo (`None`, ninguno)."""
    lado = (_ANCHO - 0.4 * cm) / 2
    tabla = Table([[izquierda, "", derecha]], colWidths=[lado, 0.4 * cm, lado])
    fondo = [("BACKGROUND", (0, 0), (0, 0), colors.whitesmoke)] if sombreada else []
    tabla.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (0, 0), 0.5, colors.grey),
                ("BOX", (2, 0), (2, 0), 0.5, colors.grey),
                *fondo,
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return tabla


def _con_la_descripcion(antes: list[float], despues: list[float]) -> list[float]:
    """Los anchos de las columnas de una tabla que mide `_ANCHO`, lo que la franja, las cajas y los
    totales (spec #92): la descripción, entre `antes` y `despues`, toma lo que ellas le dejan, así
    que una columna nueva le resta sola."""
    return [*antes, _ANCHO - sum(antes) - sum(despues), *despues]


# Una palabra que no cabe en su celda sale partida a media palabra. La columna del SKU (spec #86)
# toma su ancho de la descripción, que se parte entre palabras: en ella caben enteros un código
# de barras de 13 dígitos y una clave de diez mayúsculas («CMX-CPC30R»). En la de la unidad, un
# nombre como «Kilogramo» o «Tonelada».
_ANCHOS = _con_la_descripcion(
    [0.8 * cm, 2.8 * cm], [2 * cm, 1.9 * cm, 2.3 * cm, 1.2 * cm, 2.8 * cm]
)


# El relleno que `Table` deja en una celda, entre los dos lados.
_RELLENO_DE_LA_CELDA = 12
# Lo más que ocupa de alto una descripción. La del insumo no tiene tope (la de Opus), y un renglón
# de la tabla no se parte entre dos hojas: con este tope siempre cabe en una, junto al encabezado
# de la tabla y a los folios de sus requisiciones.
_LINEAS_DE_LA_DESCRIPCION = 40


def _descripcion(descripcion: str, ancho_de_la_columna: float) -> Paragraph:
    """La descripción para su celda: completa o, si pasa de `_LINEAS_DE_LA_DESCRIPCION` líneas,
    hasta donde cabe y con «…»."""
    ancho = ancho_de_la_columna - _RELLENO_DE_LA_CELDA
    tope = _LINEAS_DE_LA_DESCRIPCION * _NORMAL.leading

    def cabe(parrafo: Paragraph) -> bool:
        return parrafo.wrap(ancho, _ALTO)[1] <= tope

    def recortada(largo: int) -> Paragraph:
        return Paragraph(_texto(descripcion[:largo].rstrip() + "…"), _NORMAL)

    completa = Paragraph(_texto(descripcion), _NORMAL)
    if cabe(completa):
        return completa
    # El recorte más largo que cabe, por bisección: `cabe_hasta` cabe y `no_cabe` no.
    cabe_hasta, no_cabe = 0, len(descripcion)
    while no_cabe - cabe_hasta > 1:
        a_la_mitad = (cabe_hasta + no_cabe) // 2
        if cabe(recortada(a_la_mitad)):
            cabe_hasta = a_la_mitad
        else:
            no_cabe = a_la_mitad
    return recortada(cabe_hasta)


def _tabla(insumos: list[InsumoDelPedido]) -> Table:
    """Un renglón por insumo del pedido, como lo cotizó el proveedor: su SKU (vacío si no lleva,
    spec #86); bajo su descripción, los folios de sus requisiciones (sin lotes); su importe, la
    suma de los de sus renglones."""
    filas = [
        [
            Paragraph(f"<b>{titulo}</b>", _DERECHA if alineado else _NORMAL)
            for titulo, alineado in (
                ("#", False),
                ("SKU", False),
                ("Descripción", False),
                ("Cantidad", True),
                ("Unidad", False),
                ("P. unitario", True),
                ("IVA", True),
                ("Importe", True),
            )
        ]
    ]
    for numero, insumo in enumerate(insumos, start=1):
        filas.append(
            [
                Paragraph(str(numero), _NORMAL),
                Paragraph(_texto(insumo.sku), _NORMAL),
                [
                    _descripcion(insumo.descripcion, _ANCHOS[2]),
                    Paragraph(_texto(_origen(insumo)), _CHICO),
                ],
                Paragraph(cifra(insumo.cantidad), _DERECHA),
                Paragraph(_texto(insumo.unidad), _NORMAL),
                Paragraph(_precio(insumo.precio), _DERECHA),
                Paragraph(f"{insumo.tasa_de_iva} %", _DERECHA),
                Paragraph(pesos(_importe_del_insumo(insumo)), _DERECHA),
            ]
        )
    tabla = Table(filas, colWidths=_ANCHOS, repeatRows=1)
    tabla.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.lightgrey),
            ]
        )
    )
    return tabla


def _totales(renglones: list[RenglonDePedido], ajuste_de_iva: Decimal) -> Table:
    """Lo emitido: el subtotal, el IVA calculado más el ajuste completo, y el total."""
    subtotal = sum((_importe(r) for r in renglones), Decimal(0))
    calculado = sum((r.iva_de(r.cantidad) for r in renglones), Decimal(0))
    iva = calculado + ajuste_de_iva
    filas = [
        ["Subtotal", pesos(subtotal)],
        ["IVA", pesos(iva)],
        ["Total", pesos(subtotal + iva)],
    ]
    estilos = [_DERECHA, _DERECHA, _TOTAL]
    tabla = Table(
        [[Paragraph(a, e), Paragraph(b, e)] for (a, b), e in zip(filas, estilos, strict=True)],
        colWidths=_ANCHOS_DE_LOS_TOTALES,
        hAlign="RIGHT",
    )
    tabla.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 2), (-1, 2), 1.2, colors.black),
                ("RIGHTPADDING", (1, 0), (1, -1), 0),
            ]
        )
    )
    return tabla


def _firma(pedido: Pedido) -> list:
    """«Autorizó» (con la firma del pedido, o quien lo autorizó en la app), centrada sobre su raya
    y pegada a la izquierda de la hoja; vacía si no hay «Autorizó»."""
    if pedido.firma and pedido.estado not in _ANULADOS:
        autorizo = _firmado("Autorizó", pedido)
    elif pedido.autorizado_por:
        autorizo = _con_raya("Autorizó", _nombre(pedido.autorizado_por))
    else:
        return []
    firma = Table([[autorizo]], colWidths=[7.5 * cm], hAlign="LEFT")
    firma.setStyle(
        TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "TOP")])
    )
    return [firma]


def _con_raya(rotulo: str, nombre: str) -> list:
    """El rótulo, el hueco de la firma, la raya y debajo quien firma, todo centrado."""
    return [
        Paragraph(rotulo, _CHICO_CENTRO),
        Spacer(0, imagenes.CAJA_DE_LA_FIRMA[1]),
        _raya_de_firma(),
        Paragraph(_texto(nombre), _NEGRITA_CENTRO),
    ]


def _firmado(rotulo: str, pedido: Pedido) -> list:
    """El rótulo, la imagen de la firma sobre la raya y debajo el nombre y el cargo de quien
    firma; sin nombre, el cargo toma su lugar."""
    imagen = _imagen(pedido.firma, imagenes.CAJA_DE_LA_FIRMA, _FIRMA_ILEGIBLE)
    if pedido.nombre_de_la_firma:
        quien = [
            Paragraph(_texto(pedido.nombre_de_la_firma), _NEGRITA_CENTRO),
            Paragraph(_texto(pedido.cargo_de_la_firma), _CHICO_CENTRO),
        ]
    else:
        quien = [Paragraph(_texto(pedido.cargo_de_la_firma), _NEGRITA_CENTRO)]
    return [Paragraph(rotulo, _CHICO_CENTRO), imagen, _raya_de_firma(), *quien]


def _raya_de_firma() -> HRFlowable:
    return HRFlowable(
        width=6.5 * cm, thickness=0.5, color=colors.black, spaceBefore=1, spaceAfter=2
    )


def _imagen(clave: str, caja: tuple[float, float], ilegible: str) -> Image:
    """La imagen completa dentro de su caja, sin deformarla; `PdfRechazado` si no se puede, con
    `ilegible` si es la imagen la que no se puede leer."""
    try:
        datos = archivos.leer(clave)
    except archivos.ArchivoRechazado as error:
        raise PdfRechazado(f"No salió el PDF. {error}") from error
    try:
        ancho, alto = imagenes.abrir(datos).size
    except imagenes.ImagenIlegible:
        raise PdfRechazado(f"No salió el PDF: {ilegible}") from None
    escala = min(caja[0] / ancho, caja[1] / alto)
    return Image(io.BytesIO(datos), width=ancho * escala, height=alto * escala)


def _importe(renglon: RenglonDePedido) -> Decimal:
    """Lo pedido al emitir (sin descontar lo que después volvió a quedar por pedir)."""
    return renglon.importe_de(renglon.cantidad)


def _importe_del_insumo(insumo: InsumoDelPedido) -> Decimal:
    """La suma de los importes de sus renglones, cada uno al centavo: no se redondea sobre la
    suma, para que el subtotal sea el del pedido."""
    return sum((_importe(r) for r in insumo.renglones), Decimal(0))


def _origen(insumo: InsumoDelPedido) -> str:
    """Los folios de sus requisiciones, de la más antigua a la más nueva; el del artículo, con su
    bolsa."""
    if insumo.es_de_la_bolsa:
        return insumo.articulo.con_su_bolsa
    return ", ".join(insumo.folios)


def _nombre(usuario) -> str:
    return usuario.get_full_name() or usuario.get_username()


def _precio(valor: Decimal) -> str:
    """Con 2 decimales, o hasta 4 si los tiene."""
    if valor == valor.quantize(CENTAVO):
        return pesos(valor)
    return f"${valor.normalize():,f}"


def _texto(valor: str) -> str:
    return escape(valor or "").replace("\n", "<br/>")


# La solicitud de cotización.


@dataclass(frozen=True)
class RenglonPorCotizar:
    descripcion: str
    cantidad: Decimal
    unidad: str


@dataclass(frozen=True)
class SolicitudDeCotizacion:
    """Todo lo que imprime la solicitud de cotización, y nada más."""

    empresa: Membrete
    obra: str
    fecha: datetime.date
    renglones: list[RenglonPorCotizar]
    lugar_de_entrega: str
    fecha_limite: datetime.date
    contacto: str
    proveedor: str = ""  # vacío: la misma solicitud de cotización para varios proveedores
    condiciones: str = ""
    uso_del_cfdi: str = ""  # una clave de `UsoDelCfdi`; vacío: sin uso


def de_la_solicitud_de_cotizacion(datos: SolicitudDeCotizacion) -> bytes:
    proveedor = [
        Paragraph("PROVEEDOR", _ETIQUETA),
        Paragraph(_texto(datos.proveedor or "A quien corresponda"), _NEGRITA),
        Spacer(0, 0.1 * cm),
        Paragraph(f"Cotizar a más tardar el <b>{fecha(datos.fecha_limite)}</b>", _NORMAL),
        Paragraph("Precio unitario sin IVA", _NORMAL),
    ]
    contenido = [
        *_encabezado(
            datos.empresa,
            "",
            "Solicitud de cotización",
            [f"Fecha: {fecha(datos.fecha)}", f"Obra: {datos.obra}"],
        ),
        Spacer(0, 0.35 * cm),
        _dos_cajas(_facturar_a(datos.empresa, datos.uso_del_cfdi), proveedor),
        Spacer(0, 0.4 * cm),
        _tabla_por_cotizar(datos.renglones),
        Spacer(0, 0.4 * cm),
        Paragraph("<b>Lugar de entrega</b>", _NORMAL),
        Paragraph(_texto(datos.lugar_de_entrega), _NORMAL),
    ]
    if datos.condiciones:
        contenido += [
            Spacer(0, 0.3 * cm),
            Paragraph("<b>Condiciones</b>", _NORMAL),
            Paragraph(_texto(datos.condiciones), _NORMAL),
        ]
    contenido += [
        Spacer(0, 0.3 * cm),
        Paragraph("<b>Contacto</b>", _NORMAL),
        Paragraph(_texto(datos.contacto), _NORMAL),
    ]
    return _construir(contenido, "Solicitud de cotización", datos.empresa.nombre)


_ANCHOS_POR_COTIZAR = _con_la_descripcion([0.8 * cm], [2 * cm, 1.8 * cm, 2.6 * cm, 3.1 * cm])


def _tabla_por_cotizar(renglones: list[RenglonPorCotizar]) -> Table:
    """Descripción, cantidad y unidad; el precio y el importe, en blanco para el proveedor."""
    filas = [
        [
            Paragraph(f"<b>{titulo}</b>", _DERECHA if alineado else _NORMAL)
            for titulo, alineado in (
                ("#", False),
                ("Descripción", False),
                ("Cantidad", True),
                ("Unidad", False),
                ("P. unitario", True),
                ("Importe", True),
            )
        ]
    ]
    for numero, renglon in enumerate(renglones, start=1):
        filas.append(
            [
                Paragraph(str(numero), _NORMAL),
                _descripcion(renglon.descripcion, _ANCHOS_POR_COTIZAR[1]),
                Paragraph(cifra(renglon.cantidad), _DERECHA),
                Paragraph(_texto(renglon.unidad), _NORMAL),
                "",
                "",
            ]
        )
    tabla = Table(filas, colWidths=_ANCHOS_POR_COTIZAR, repeatRows=1)
    tabla.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.lightgrey),
                ("BOTTOMPADDING", (0, 1), (-1, -1), 10),
            ]
        )
    )
    return tabla
