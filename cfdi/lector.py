"""Lee un CFDI 4.0: de los bytes de su XML, el comprobante con sus conceptos, sus CFDI relacionados
y los documentos que paga; o el motivo por el que no se lee.

Topa el tamaño antes de leer y lee con `defusedxml`, sin DTD: un CFDI nunca la trae, y así no hay
entidades que expandir. Busca por espacio de nombres, no por prefijo: cada emisor elige los suyos;
la dirección de cada espacio de nombres mide a lo más `LARGO_DEL_ESPACIO_DE_NOMBRES`.
No valida contra el XSD ni el sello: lo que el sello protege lo cubre la consulta de estatus. Sí
revisa lo que la app suma y ordena: que ningún importe sea negativo, que el total sea la suma de los
importes (`_que_sume`) y que las fechas vayan de 2022 a 2099 (`_fecha`).
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element, ParseError, TreeBuilder
from zoneinfo import ZoneInfo

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import XMLParser

TAMANO_MAXIMO = 2 * 1024 * 1024  # bytes por XML; un CFDI de unos pocos conceptos pesa unos KB
# Lo más que mide la dirección de un espacio de nombres. Al leer, cada nombre de etiqueta y de
# atributo la lleva adelante, escrita de nuevo cada vez, aunque en el XML vaya una sola; las del
# SAT miden menos de cien caracteres.
LARGO_DEL_ESPACIO_DE_NOMBRES = 1000

_CFDI = "http://www.sat.gob.mx/cfd/4"
_ESPACIOS = {
    "cfdi": _CFDI,
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
    "pago20": "http://www.sat.gob.mx/Pagos20",
    "implocal": "http://www.sat.gob.mx/implocal",
}
# Los complementos que se leen: el timbre, los documentos que paga y los impuestos locales.
_COMPLEMENTOS_QUE_SE_LEEN = frozenset(
    f"{{{_ESPACIOS[prefijo]}" for prefijo in ("tfd", "pago20", "implocal")
)
_CENTAVO = Decimal("0.01")
# Del año en que empezó el CFDI 4.0 a un tope que cabe en la base en cualquier zona horaria.
_DESDE, _HASTA = date(2022, 1, 1), date(2099, 12, 31)
# El timbre trae la hora del centro del país, sin zona.
_CENTRO = ZoneInfo("America/Mexico_City")
# Un entero es de dígitos ASCII y de no más de 18: `str.isdecimal` deja pasar «٣», e `int` lanza
# ValueError, no el rechazo, con más de 4,300 cifras. Con 18 cabe en cualquier entero que se guarde.
_ENTERO = re.compile(r"[0-9]{1,18}")


class CfdiRechazado(Exception):
    """El XML no se lee como un CFDI 4.0 timbrado; el mensaje dice por qué, para quien lo subió."""


@dataclass(frozen=True)
class Impuesto:
    """Un traslado o una retención de un concepto."""

    base: Decimal
    impuesto: str  # 001 ISR, 002 IVA, 003 IEPS
    tipo_factor: str  # Tasa, Cuota o Exento
    tasa_o_cuota: Decimal | None  # un traslado exento no las trae
    importe: Decimal | None


@dataclass(frozen=True)
class Concepto:
    clave_prod_serv: str
    no_identificacion: str
    cantidad: Decimal
    clave_unidad: str
    unidad: str
    descripcion: str
    valor_unitario: Decimal
    importe: Decimal
    descuento: Decimal
    objeto_imp: str
    traslados: tuple[Impuesto, ...]
    retenciones: tuple[Impuesto, ...]


@dataclass(frozen=True)
class Relacionado:
    """Un CFDI al que se refiere el comprobante, como el que sustituye (04) o acredita (01)."""

    tipo_relacion: str
    uuid: str  # en mayúsculas, como el del timbre


@dataclass(frozen=True)
class DocumentoPagado:
    """Una factura que abona un complemento de pago."""

    uuid_factura: str  # en mayúsculas, como el del timbre
    parcialidad: int
    importe_pagado: Decimal
    saldo_insoluto: Decimal


@dataclass(frozen=True)
class Comprobante:
    """Un CFDI leído. Los montos, como vienen en el XML (hasta 6 decimales)."""

    uuid: str  # del timbre, en mayúsculas
    tipo: str  # I ingreso, E egreso, P pago
    rfc_emisor: str
    nombre_emisor: str
    rfc_receptor: str
    nombre_receptor: str
    serie: str
    folio: str
    fecha_emision: datetime  # hora local del emisor, sin zona
    fecha_timbrado: datetime
    metodo_pago: str
    forma_pago: str
    moneda: str
    tipo_cambio: Decimal | None
    subtotal: Decimal
    descuento: Decimal
    total: Decimal  # ya resta lo retenido
    trasladados: Decimal
    retenidos: Decimal
    sello_ultimos_8: str
    conceptos: tuple[Concepto, ...]
    relacionados: tuple[Relacionado, ...]
    documentos_pagados: tuple[DocumentoPagado, ...]  # solo en un complemento de pago

    @property
    def importe_con_iva(self) -> Decimal:
        """Subtotal - descuento + trasladados: el total sin restarle lo retenido."""
        return self.subtotal - self.descuento + self.trasladados


def leer(contenido: bytes) -> Comprobante:
    """El comprobante de un XML de CFDI 4.0; `CfdiRechazado` con el motivo si no se lee."""
    raiz = _raiz(contenido)
    timbre = raiz.find("cfdi:Complemento/tfd:TimbreFiscalDigital", _ESPACIOS)
    if timbre is None:
        raise CfdiRechazado("El XML no trae el timbre fiscal: no está timbrado.")
    emisor = _nodo(raiz, "Emisor")
    receptor = _nodo(raiz, "Receptor")
    impuestos = raiz.find("cfdi:Impuestos", _ESPACIOS)  # no lo trae un complemento de pago
    leido = Comprobante(
        uuid=_texto(timbre, "UUID").upper(),
        tipo=_texto(raiz, "TipoDeComprobante"),
        rfc_emisor=_texto(emisor, "Rfc"),
        nombre_emisor=_texto(emisor, "Nombre"),
        rfc_receptor=_texto(receptor, "Rfc"),
        nombre_receptor=_texto(receptor, "Nombre"),
        serie=raiz.get("Serie", ""),
        folio=raiz.get("Folio", ""),
        fecha_emision=_fecha(raiz, "Fecha"),
        fecha_timbrado=_fecha(timbre, "FechaTimbrado").replace(tzinfo=_CENTRO),
        metodo_pago=raiz.get("MetodoPago", ""),
        forma_pago=raiz.get("FormaPago", ""),
        moneda=_texto(raiz, "Moneda"),
        tipo_cambio=_decimal_o(raiz, "TipoCambio", None),
        subtotal=_importe(raiz, "SubTotal"),
        descuento=_importe_o(raiz, "Descuento", Decimal(0)),
        total=_importe(raiz, "Total"),
        trasladados=_importe_o(impuestos, "TotalImpuestosTrasladados", Decimal(0)),
        retenidos=_importe_o(impuestos, "TotalImpuestosRetenidos", Decimal(0)),
        sello_ultimos_8=_texto(raiz, "Sello")[-8:],
        conceptos=tuple(
            _concepto(nodo) for nodo in raiz.iterfind("cfdi:Conceptos/cfdi:Concepto", _ESPACIOS)
        ),
        relacionados=tuple(
            Relacionado(_texto(nodo, "TipoRelacion"), _texto(relacionado, "UUID").upper())
            for nodo in raiz.iterfind("cfdi:CfdiRelacionados", _ESPACIOS)
            for relacionado in nodo.iterfind("cfdi:CfdiRelacionado", _ESPACIOS)
        ),
        documentos_pagados=tuple(
            _documento_pagado(nodo)
            for nodo in raiz.iterfind(
                "cfdi:Complemento/pago20:Pagos/pago20:Pago/pago20:DoctoRelacionado", _ESPACIOS
            )
        ),
    )
    _que_sume(leido, raiz)
    return leido


def _que_sume(leido: Comprobante, raiz: Element) -> None:
    """Rechaza el comprobante cuyo total no sea su subtotal - descuento + trasladados - retenidos,
    con los impuestos locales si trae ese complemento, a un centavo. Es la regla del Anexo 20 con la
    que se timbra el total, así que lo timbrado la cumple; también un complemento de pago, que va
    en cero y no necesita excepción. Los dos totales de impuestos locales pueden ser negativos (su
    esquema no les pone mínimo) y cuentan con su signo. Ningún otro complemento se suma: si trae
    alguno, el motivo avisa que puede llevar un cargo que no se lee."""
    locales = raiz.findall("cfdi:Complemento/implocal:ImpuestosLocales", _ESPACIOS)
    try:
        suma = leido.importe_con_iva - leido.retenidos
        for nodo in locales:
            suma += _decimal_o(nodo, "TotaldeTraslados", Decimal(0))
            suma -= _decimal_o(nodo, "TotaldeRetenciones", Decimal(0))
        cuadra = abs(leido.total - suma) <= _CENTAVO
    except ArithmeticError:  # una cifra tan grande que `Decimal` no la suma
        raise CfdiRechazado(
            "Sus importes no suman su total: son demasiado grandes para sumarlos."
        ) from None
    if not cuadra:
        y_los_locales = ", con los impuestos locales" if locales else ""
        otro_complemento = any(
            nodo.tag.rpartition("}")[0] not in _COMPLEMENTOS_QUE_SE_LEEN
            for nodo in raiz.iterfind("cfdi:Complemento/*", _ESPACIOS)
        )
        y_el_otro = (
            " Trae otro complemento, que no se lee: si lleva un cargo que entra al total, por eso "
            "no suman."
            if otro_complemento
            else ""
        )
        raise CfdiRechazado(
            "Sus importes no suman su total: subtotal, menos descuento, más impuestos trasladados, "
            f"menos retenidos{y_los_locales}, dan {suma}, y el total dice {leido.total}.{y_el_otro}"
        )


def _raiz(contenido: bytes) -> Element:
    """La raíz del XML, si es un comprobante del CFDI 4.0."""
    if len(contenido) > TAMANO_MAXIMO:
        raise CfdiRechazado(
            f"El archivo pesa más de {TAMANO_MAXIMO // 2**20} MB: no parece un XML del SAT."
        )
    lector = XMLParser(target=TreeBuilder(), forbid_dtd=True)
    lector.parser.StartNamespaceDeclHandler = _exigir_direccion_corta
    try:
        lector.feed(contenido)
        raiz = lector.close()
    except DefusedXmlException:
        raise CfdiRechazado(
            "El XML trae una declaración DOCTYPE, que los del SAT no llevan."
        ) from None
    except ParseError:
        raise CfdiRechazado("El archivo no es un XML válido.") from None
    espacio, _, nombre = raiz.tag.rpartition("}")
    if nombre != "Comprobante" or not espacio.startswith("{http://www.sat.gob.mx/cfd/"):
        raise CfdiRechazado("El XML no es un CFDI: no empieza con un comprobante del SAT.")
    version = raiz.get("Version") or raiz.get("version")  # el 3.2 la escribía en minúsculas
    if espacio != f"{{{_CFDI}" or version != "4.0":
        raise CfdiRechazado(
            f"Es un CFDI {version or 'de otra versión'}: solo se leen los CFDI 4.0."
        )
    return raiz


def _exigir_direccion_corta(_prefijo, direccion) -> None:
    """Rechaza el XML que declara un espacio de nombres con una dirección más larga que
    `LARGO_DEL_ESPACIO_DE_NOMBRES`. El lector de XML avisa de cada uno antes que de la etiqueta
    que lo declara."""
    if direccion and len(direccion) > LARGO_DEL_ESPACIO_DE_NOMBRES:
        raise CfdiRechazado(
            "El XML declara un espacio de nombres con una dirección de más de "
            f"{LARGO_DEL_ESPACIO_DE_NOMBRES:,} caracteres, que los del SAT no llevan."
        )


def _concepto(nodo: Element) -> Concepto:
    return Concepto(
        clave_prod_serv=_texto(nodo, "ClaveProdServ"),
        no_identificacion=nodo.get("NoIdentificacion", ""),
        cantidad=_decimal(nodo, "Cantidad"),
        clave_unidad=_texto(nodo, "ClaveUnidad"),
        unidad=nodo.get("Unidad", ""),
        descripcion=_texto(nodo, "Descripcion"),
        valor_unitario=_importe(nodo, "ValorUnitario"),
        importe=_importe(nodo, "Importe"),
        descuento=_importe_o(nodo, "Descuento", Decimal(0)),
        objeto_imp=_texto(nodo, "ObjetoImp"),
        traslados=_impuestos(nodo, "cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado"),
        retenciones=_impuestos(nodo, "cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion"),
    )


def _impuestos(concepto: Element, ruta: str) -> tuple[Impuesto, ...]:
    return tuple(
        Impuesto(
            base=_importe(nodo, "Base"),
            impuesto=_texto(nodo, "Impuesto"),
            tipo_factor=_texto(nodo, "TipoFactor"),
            tasa_o_cuota=_decimal_o(nodo, "TasaOCuota", None),
            importe=_importe_o(nodo, "Importe", None),
        )
        for nodo in concepto.iterfind(ruta, _ESPACIOS)
    )


def _documento_pagado(nodo: Element) -> DocumentoPagado:
    parcialidad = _texto(nodo, "NumParcialidad")
    if not _ENTERO.fullmatch(parcialidad):
        raise CfdiRechazado(f"NumParcialidad en {_nombre(nodo)} no es un número: «{parcialidad}».")
    return DocumentoPagado(
        uuid_factura=_texto(nodo, "IdDocumento").upper(),
        parcialidad=int(parcialidad),
        importe_pagado=_importe(nodo, "ImpPagado"),
        saldo_insoluto=_importe(nodo, "ImpSaldoInsoluto"),
    )


# Cada dato que falta o no se entiende es un rechazo con su motivo, nunca otro error: la subida lee
# lotes, y un XML así no debe tirar el resto.


def _nombre(nodo: Element) -> str:
    return nodo.tag.rpartition("}")[2]


def _nodo(raiz: Element, nombre: str) -> Element:
    nodo = raiz.find(f"cfdi:{nombre}", _ESPACIOS)
    if nodo is None:
        raise CfdiRechazado(f"Al XML le falta el nodo {nombre}.")
    return nodo


def _texto(nodo: Element, atributo: str) -> str:
    valor = nodo.get(atributo)
    if valor is None:
        raise CfdiRechazado(f"Al XML le falta {atributo} en {_nombre(nodo)}.")
    return valor


def _fecha(nodo: Element, atributo: str) -> datetime:
    valor = _texto(nodo, atributo)
    try:
        fecha = datetime.fromisoformat(valor)
    except ValueError:
        raise CfdiRechazado(f"{atributo} en {_nombre(nodo)} no es una fecha: «{valor}».") from None
    if fecha.tzinfo is not None:  # las del CFDI no la llevan
        raise CfdiRechazado(f"{atributo} en {_nombre(nodo)} trae zona horaria: «{valor}».")
    if not _DESDE <= fecha.date() <= _HASTA:
        raise CfdiRechazado(
            f"{atributo} en {_nombre(nodo)} está fuera de lo que se lee, del {_DESDE} al {_HASTA}: "
            f"«{valor}»."
        )
    return fecha


def _decimal(nodo: Element, atributo: str) -> Decimal:
    valor = _texto(nodo, atributo)
    try:
        numero = Decimal(valor)
    except InvalidOperation:
        numero = None
    if numero is None or not numero.is_finite():
        raise CfdiRechazado(f"{atributo} en {_nombre(nodo)} no es un número: «{valor}».")
    return numero


def _decimal_o(nodo: Element | None, atributo: str, omision: Decimal | None) -> Decimal | None:
    """El atributo como decimal, u `omision` si no viene."""
    if nodo is None or nodo.get(atributo) is None:
        return omision
    return _decimal(nodo, atributo)


def _importe(nodo: Element, atributo: str) -> Decimal:
    """El atributo como importe: un decimal que no es negativo, como los del CFDI."""
    importe = _decimal(nodo, atributo)
    if importe < 0:
        raise CfdiRechazado(f"{atributo} en {_nombre(nodo)} es negativo: «{nodo.get(atributo)}».")
    return importe


def _importe_o(nodo: Element | None, atributo: str, omision: Decimal | None) -> Decimal | None:
    """El atributo como importe, u `omision` si no viene."""
    if nodo is None or nodo.get(atributo) is None:
        return omision
    return _importe(nodo, atributo)
