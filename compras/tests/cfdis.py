"""XML de CFDI para las pruebas de facturas: los inventados del lector (`cfdi/tests/xml/`), con el
UUID, el emisor o el receptor cambiados cuando la prueba necesita otro comprobante, y con otros
`cambios` de texto (la moneda, el folio) si los pide.

Las cifras de cada uno están en el comentario de su archivo. Todos van a la misma empresa
(`RECEPTOR`); el ingreso, el egreso y el pago son del mismo emisor (`EMISOR`) y la sustitución,
de otro (`OTRO_EMISOR`).
"""

import io
import re
import zipfile
from decimal import Decimal
from pathlib import Path

import cfdi

_XML = Path(cfdi.__file__).parent / "tests" / "xml"

EMISOR = "ROGM750312K45"  # MARIA ROSALES GOMEZ
OTRO_EMISOR = "AMA0907223T8"  # ACEROS Y MATERIALES DEL ARBOLEDA
RECEPTOR = "COD150311QX2"  # CONSTRUCTORA OBRA DEMO

# El UUID de cada archivo, como viene en su timbre.
_UUIDS = {
    "ingreso": "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18",
    "egreso": "0b6e3d9a-4f1c-4a7e-9d2b-8c5f1e3a7d40",
    "pago": "f6c1a8e3-5d2b-4c9f-b7e0-9a4d3c2b1f85",
    "sustitucion": "8e2a5c7f-3b9d-4e1a-a6c4-1f8d0b3e5a92",
}
_EMISORES = {"sustitucion": OTRO_EMISOR}


def xml(
    nombre: str,
    *,
    uuid: str = "",
    emisor: str = "",
    receptor: str = "",
    cambios: dict[str, str] | None = None,
) -> bytes:
    """El XML `nombre` (ingreso, egreso, pago o sustitucion), con otro UUID de timbre, otro RFC de
    emisor u otro de receptor si se piden, y cada texto de `cambios` por el suyo."""
    contenido = (_XML / f"{nombre}.xml").read_bytes()
    pedidos = [
        (f'UUID="{_UUIDS[nombre]}"', f'UUID="{uuid}"', uuid),
        (f'Rfc="{_EMISORES.get(nombre, EMISOR)}"', f'Rfc="{emisor}"', emisor),
        (f'Rfc="{RECEPTOR}"', f'Rfc="{receptor}"', receptor),
        *((antes, despues, despues) for antes, despues in (cambios or {}).items()),
    ]
    for antes, despues, pedido in pedidos:
        if pedido:
            assert antes.encode() in contenido, antes
            contenido = contenido.replace(antes.encode(), despues.encode())
    return contenido


def facturas_distintas(desde: int, hasta: int) -> list[tuple[str, bytes]]:
    """Ingresos con un UUID cada uno, nombrados `F<n>.xml`, para n de `desde` a `hasta` - 1."""
    return [
        (f"F{n}.xml", xml("ingreso", uuid=f"5f3c9a1e-7b2d-4c8e-9a41-{n:012d}"))
        for n in range(desde, hasta)
    ]


def uuid_de_la_factura(folio: int) -> str:
    """El UUID de la factura de `factura_por(folio, …)`, como se guarda."""
    return f"9C0E2B7A-1D4F-4E6A-8B3C-{folio:012d}"


def uuid_del_egreso(folio: int) -> str:
    """El UUID del egreso de `egreso_por(folio, …)`, como se guarda."""
    return f"0B6E3D9A-4F1C-4A7E-9D2B-{folio:012d}"


def factura_por(
    folio: int,
    subtotal: str,
    iva: str,
    *,
    retenido: str = "0.00",
    fecha: str = "2026-10-31T23:47:05",
    moneda: str = "MXN",
    relaciona: tuple[tuple[str, str], ...] = (),
    locales: tuple[str, str] | None = None,
) -> bytes:
    """El ingreso con el folio A`folio` (y un UUID propio de ese folio, `uuid_de_la_factura`),
    sin descuento y con estas cifras: importe con IVA = `subtotal` + `iva`; total = eso -
    `retenido`. Relaciona los UUID de `relaciona`, cada uno con su tipo de relación (con «04», las
    facturas que sustituye). Con `locales`, trae el complemento de impuestos locales con ese
    total de traslados y ese de retenciones, que entran a su total. Solo cambian las cifras del
    comprobante: sus conceptos siguen como en el archivo."""
    total = Decimal(subtotal) + Decimal(iva) - Decimal(retenido)
    complemento = _de_impuestos_locales(locales)
    if locales is not None:
        total += Decimal(locales[0]) - Decimal(locales[1])
    return xml(
        "ingreso",
        uuid=uuid_de_la_factura(folio).lower(),
        cambios={
            'Folio="1532"': f'Folio="{folio}"',
            'Fecha="2026-10-31T23:47:05"': f'Fecha="{fecha}"',
            'SubTotal="9076.00"': f'SubTotal="{subtotal}"',
            'Descuento="431.00"': 'Descuento="0.00"',
            'Total="9847.18"': f'Total="{total}"',
            'TotalImpuestosRetenidos="108.06"': f'TotalImpuestosRetenidos="{retenido}"',
            'TotalImpuestosTrasladados="1310.24"': f'TotalImpuestosTrasladados="{iva}"',
            'Moneda="MXN"': f'Moneda="{moneda}"'
            + ("" if moneda == "MXN" else ' TipoCambio="18.25"'),
            "<cfdi:Emisor ": f"{_relacionados(relaciona)}<cfdi:Emisor ",
            "<tfd:TimbreFiscalDigital ": f"{complemento}<tfd:TimbreFiscalDigital ",
        },
    )


def egreso_por(
    folio: int,
    subtotal: str,
    iva: str,
    relaciona: tuple[tuple[str, str], ...],
    *,
    retenido: str = "0.00",
    fecha: str = "2026-11-04T10:15:00",
    moneda: str = "MXN",
    locales: tuple[str, str] | None = None,
) -> bytes:
    """El egreso con el folio `folio` (y un UUID propio de ese folio, `uuid_del_egreso`), con
    estas cifras como en `factura_por` (también sus `locales`), que relaciona los UUID de
    `relaciona`, cada uno con su tipo de relación («01», «03», «07»…), en vez de los del archivo."""
    total = Decimal(subtotal) + Decimal(iva) - Decimal(retenido)
    complemento = _de_impuestos_locales(locales)
    if locales is not None:
        total += Decimal(locales[0]) - Decimal(locales[1])
    return xml(
        "egreso",
        uuid=uuid_del_egreso(folio).lower(),
        cambios={
            'Folio="88"': f'Folio="{folio}"',
            'Fecha="2026-11-04T10:15:00"': f'Fecha="{fecha}"',
            'SubTotal="500.00"': f'SubTotal="{subtotal}"',
            'Total="580.00"': f'Total="{total}"',
            '<cfdi:Impuestos TotalImpuestosTrasladados="80.00">': (
                f'<cfdi:Impuestos TotalImpuestosRetenidos="{retenido}" '
                f'TotalImpuestosTrasladados="{iva}">'
            ),
            'Moneda="MXN"': f'Moneda="{moneda}"'
            + ("" if moneda == "MXN" else ' TipoCambio="18.25"'),
            _RELACIONADOS_DEL_EGRESO: _relacionados(relaciona),
            "<tfd:TimbreFiscalDigital ": f"{complemento}<tfd:TimbreFiscalDigital ",
        },
    )


def _de_impuestos_locales(locales: tuple[str, str] | None) -> str:
    """El complemento de impuestos locales con ese total de traslados y ese de retenciones."""
    if locales is None:
        return ""
    trasladados, retenidos = locales
    return (
        '<implocal:ImpuestosLocales xmlns:implocal="http://www.sat.gob.mx/implocal" '
        f'version="1.0" TotaldeRetenciones="{retenidos}" TotaldeTraslados="{trasladados}"/>'
    )


# Los nodos de CFDI relacionados del egreso del archivo, tal cual.
_RELACIONADOS_DEL_EGRESO = re.search(
    r"<cfdi:CfdiRelacionados .*</cfdi:CfdiRelacionados>\s*",
    (_XML / "egreso.xml").read_text(encoding="utf-8"),
    re.S,
).group()


def _relacionados(relaciona: tuple[tuple[str, str], ...]) -> str:
    """Un nodo de CFDI relacionados por cada par de tipo de relación y UUID."""
    return "".join(
        f'<cfdi:CfdiRelacionados TipoRelacion="{tipo}">'
        f'<cfdi:CfdiRelacionado UUID="{uuid}"/></cfdi:CfdiRelacionados>\n  '
        for tipo, uuid in relaciona
    )


def en_zip(*entradas: tuple[str, bytes]) -> bytes:
    """Un ZIP con estas entradas (nombre y contenido), comprimidas y en este orden. Un nombre que
    termina en «/» es una carpeta."""
    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w", zipfile.ZIP_DEFLATED) as zip_:
        for nombre, contenido in entradas:
            zip_.writestr(nombre, contenido)
    return paquete.getvalue()
