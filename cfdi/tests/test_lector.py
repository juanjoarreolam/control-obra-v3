"""El lector de CFDI: de los bytes de un XML, el comprobante leído o el motivo del rechazo.

Los XML de `xml/` son inventados, escritos a mano con la forma del CFDI 4.0: nadie comparte
facturas reales. Las cifras esperadas se sacaron a mano de esos XML.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from cfdi.lector import CfdiRechazado, Concepto, DocumentoPagado, Impuesto, Relacionado, leer

_XML = Path(__file__).parent / "xml"


def _xml(nombre: str) -> bytes:
    return (_XML / f"{nombre}.xml").read_bytes()


INGRESO = _xml("ingreso")


def test_lee_un_ingreso_con_dos_tasas_descuento_y_retencion():
    factura = leer(INGRESO)

    assert factura.uuid == "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    assert factura.tipo == "I"
    assert (factura.rfc_emisor, factura.nombre_emisor) == ("ROGM750312K45", "MARIA ROSALES GOMEZ")
    assert (factura.rfc_receptor, factura.nombre_receptor) == (
        "COD150311QX2",
        "CONSTRUCTORA OBRA DEMO",
    )
    assert (factura.serie, factura.folio) == ("A", "1532")
    # La emisión, en la hora local del emisor, sin zona; el timbrado, en la del centro del país.
    assert factura.fecha_emision == datetime(2026, 10, 31, 23, 47, 5)
    assert factura.fecha_timbrado == datetime(2026, 11, 1, 6, 12, 44, tzinfo=UTC)
    assert (factura.metodo_pago, factura.forma_pago) == ("PPD", "99")
    assert (factura.moneda, factura.tipo_cambio) == ("MXN", None)
    assert factura.subtotal == Decimal("9076.00")
    assert factura.descuento == Decimal("431.00")
    assert factura.total == Decimal("9847.18")
    assert factura.trasladados == Decimal("1310.24")
    assert factura.retenidos == Decimal("108.06")
    assert factura.sello_ultimos_8 == "q7Lw3A=="
    assert factura.conceptos == (
        Concepto(
            clave_prod_serv="30111601",
            no_identificacion="CEM-50",
            cantidad=Decimal("40"),
            clave_unidad="H87",
            unidad="Bulto",
            descripcion="Cemento gris CPC 30 R, bulto de 50 kg",
            valor_unitario=Decimal("215.50"),
            importe=Decimal("8620.00"),
            descuento=Decimal("431.00"),
            objeto_imp="02",
            traslados=(
                Impuesto(Decimal("8189.00"), "002", "Tasa", Decimal("0.16"), Decimal("1310.24")),
            ),
            retenciones=(
                Impuesto(Decimal("8189.00"), "001", "Tasa", Decimal("0.0125"), Decimal("102.36")),
            ),
        ),
        Concepto(
            clave_prod_serv="50202301",
            no_identificacion="",
            cantidad=Decimal("12"),
            clave_unidad="H87",
            unidad="Garrafón",
            descripcion="Agua purificada, garrafón de 20 L",
            valor_unitario=Decimal("38.00"),
            importe=Decimal("456.00"),
            descuento=Decimal("0"),
            objeto_imp="02",
            traslados=(Impuesto(Decimal("456.00"), "002", "Tasa", Decimal("0"), Decimal("0")),),
            retenciones=(
                Impuesto(Decimal("456.00"), "001", "Tasa", Decimal("0.0125"), Decimal("5.70")),
            ),
        ),
    )


def test_el_importe_con_iva_no_resta_lo_retenido_y_el_total_si():
    factura = leer(INGRESO)

    assert factura.importe_con_iva == Decimal("9955.24")  # 9076.00 - 431.00 + 1310.24
    assert factura.total == Decimal("9847.18")  # además - 108.06 retenidos


def test_en_otra_moneda_trae_su_tipo_de_cambio():
    en_dolares = INGRESO.replace(b'Moneda="MXN"', b'Moneda="USD" TipoCambio="18.523400"')

    factura = leer(en_dolares)

    assert (factura.moneda, factura.tipo_cambio) == ("USD", Decimal("18.5234"))


def test_un_traslado_exento_no_trae_tasa_ni_importe():
    exento = INGRESO.replace(
        b'<cfdi:Traslado Base="456.00" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.000000" '
        b'Importe="0.00"/>\n        </cfdi:Traslados>',
        b'<cfdi:Traslado Base="456.00" Impuesto="002" TipoFactor="Exento"/>\n'
        b"        </cfdi:Traslados>",
    )
    assert exento != INGRESO

    agua = leer(exento).conceptos[1]

    assert agua.traslados == (Impuesto(Decimal("456.00"), "002", "Exento", None, None),)


def test_un_egreso_trae_todos_sus_relacionados_con_su_tipo_de_relacion():
    # Tres nodos de relacionados; el primero, con dos facturas. Los UUID, en mayúsculas.
    egreso = leer(_xml("egreso"))

    assert (egreso.tipo, egreso.uuid) == ("E", "0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40")
    assert egreso.relacionados == (
        Relacionado("01", "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"),
        Relacionado("01", "A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73"),
        Relacionado("03", "C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94"),
        Relacionado("07", "E9A4C7F1-2D5B-4F8E-B6A0-3C1D9E7F2A58"),
    )


def test_un_ingreso_que_sustituye_a_otro_trae_la_relacion_04():
    sustituta = leer(_xml("sustitucion"))

    assert sustituta.tipo == "I"
    assert sustituta.relacionados == (Relacionado("04", "D4F7A2C9-8B1E-4D3A-9F6C-7A0E5B2D8C16"),)
    assert leer(INGRESO).relacionados == ()  # el que no sustituye a nada (control)


def test_un_complemento_de_pago_trae_un_renglon_por_documento_pagado():
    # Dos pagos: el primero abona a dos facturas y el segundo liquida la primera.
    pago = leer(_xml("pago"))

    assert (pago.tipo, pago.uuid) == ("P", "F6C1A8E3-5D2B-4C9F-B7E0-9A4D3C2B1F85")
    assert pago.documentos_pagados == (
        DocumentoPagado(
            "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18", 1, Decimal("5000.00"), Decimal("4847.18")
        ),
        DocumentoPagado(
            "B3E8D1A6-9C2F-4A5B-8E7D-6F0A2C9B1E47", 2, Decimal("2000.00"), Decimal("1200.00")
        ),
        DocumentoPagado(
            "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18", 2, Decimal("4847.18"), Decimal("0")
        ),
    )
    # Sin método, forma ni impuestos: vacíos y en cero, no un error.
    assert (pago.metodo_pago, pago.forma_pago) == ("", "")
    assert (pago.total, pago.trasladados, pago.retenidos) == (0, 0, 0)
    assert leer(INGRESO).documentos_pagados == ()  # una factura no paga nada (control)


# Lo que se rechaza, cada uno con su motivo.

DOS_MB = 2 * 1024 * 1024

ACUSE_DE_CANCELACION = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<Acuse xmlns="http://cancelacfd.sat.gob.mx" Fecha="2026-11-02T10:00:00" '
    b'RfcEmisor="ROGM750312K45"><Folios><UUID>5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18</UUID>'
    b"<EstatusUUID>201</EstatusUUID></Folios></Acuse>\n"
)


def _cfdi_33() -> bytes:
    return INGRESO.replace(
        b'xmlns:cfdi="http://www.sat.gob.mx/cfd/4"', b'xmlns:cfdi="http://www.sat.gob.mx/cfd/3"'
    ).replace(b'Version="4.0"', b'Version="3.3"')


def _sin_timbre() -> bytes:
    return re.sub(rb"\s*<cfdi:Complemento>.*</cfdi:Complemento>", b"", INGRESO, flags=re.DOTALL)


def _con_dtd() -> bytes:
    return INGRESO.replace(b"?>", b'?>\n<!DOCTYPE cfdi:Comprobante [<!ENTITY risa "ja">]>', 1)


def _con_dtd_sin_entidades() -> bytes:
    """Una DTD sola, sin nada que expandir: se rechaza por traerla, no por sus entidades."""
    return INGRESO.replace(b"?>", b"?>\n<!DOCTYPE cfdi:Comprobante>", 1)


def _del_4_con_otra_version() -> bytes:
    """El espacio de nombres del CFDI 4, con la versión 3.3: se lee la versión, no solo el
    espacio de nombres."""
    assert INGRESO.count(b'Version="4.0"') == 1
    return INGRESO.replace(b'Version="4.0"', b'Version="3.3"')


def _de_mas_de_2_mb() -> bytes:
    return INGRESO + b" " * (DOS_MB + 1 - len(INGRESO))


@pytest.mark.parametrize(
    ("contenido", "motivo"),
    [
        (ACUSE_DE_CANCELACION, "no es un CFDI"),
        (_cfdi_33(), "Es un CFDI 3.3: solo se leen los CFDI 4.0"),
        (_sin_timbre(), "no trae el timbre fiscal"),
        (_con_dtd(), "DOCTYPE"),
        (_con_dtd_sin_entidades(), "DOCTYPE"),
        (_del_4_con_otra_version(), "Es un CFDI 3.3: solo se leen los CFDI 4.0"),
        (_de_mas_de_2_mb(), "pesa más de 2 MB"),
        (b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj", "no es un XML"),
    ],
    ids=[
        "otra raiz",
        "version 3.3",
        "sin timbre",
        "con DTD",
        "con DTD sin entidades",
        "del 4 con otra version",
        "mas de 2 MB",
        "no es XML",
    ],
)
def test_rechaza_lo_que_no_es_un_cfdi_40_timbrado_con_su_motivo(contenido, motivo):
    assert contenido != INGRESO

    with pytest.raises(CfdiRechazado, match=motivo):
        leer(contenido)


@pytest.mark.parametrize(
    ("xml", "cambio", "motivo"),
    [
        ("ingreso", (b'Total="9847.18"', b'Total="mil"'), "Total en Comprobante no es un número"),
        ("ingreso", (b'Rfc="ROGM750312K45" ', b""), "Al XML le falta Rfc en Emisor"),
        ("ingreso", (b"<cfdi:Emisor ", b"<cfdi:Remitente "), "Al XML le falta el nodo Emisor"),
        ("ingreso", (b'FechaTimbrado="2026-11-01T00:12:44"', b'FechaTimbrado="ayer"'), "fecha"),
        # Las del CFDI no llevan zona: la de emisión es la hora local del emisor.
        (
            "ingreso",
            (b'Fecha="2026-10-31T23:47:05"', b'Fecha="2026-10-31T23:47:05-06:00"'),
            "Fecha en Comprobante trae zona horaria",
        ),
        (
            "ingreso",
            (b'FechaTimbrado="2026-11-01T00:12:44"', b'FechaTimbrado="2026-11-01T00:12:44Z"'),
            "FechaTimbrado en TimbreFiscalDigital trae zona horaria",
        ),
        ("ingreso", (b'TasaOCuota="0.160000" Importe="1310.24"/>', b'TasaOCuota="NaN"/>'), "Tasa"),
        ("pago", (b'NumParcialidad="2"', b'NumParcialidad="segunda"'), "NumParcialidad"),
        # Solo dígitos ASCII y no más de 18: «²» y «٣» son dígitos para `str`, e `int` no lee
        # más de 4,300 cifras (lanzaba ValueError, no el rechazo).
        ("pago", (b'NumParcialidad="2"', 'NumParcialidad="²"'.encode()), "NumParcialidad"),
        ("pago", (b'NumParcialidad="2"', 'NumParcialidad="٣"'.encode()), "NumParcialidad"),
        (
            "pago",
            (b'NumParcialidad="2"', b'NumParcialidad="%s"' % (b"1" * 4301)),
            "NumParcialidad en DoctoRelacionado no es un número: «1{4301}».",
        ),
        (
            "pago",
            (b'NumParcialidad="2"', b'NumParcialidad="1000000000000000000"'),
            "NumParcialidad en DoctoRelacionado no es un número: «1000000000000000000».",
        ),
    ],
    ids=[
        "monto con letra",
        "sin RFC",
        "sin emisor",
        "fecha con letra",
        "emision con zona",
        "timbrado con zona",
        "tasa NaN",
        "parcialidad",
        "parcialidad con superindice",
        "parcialidad con digito arabigo",
        "parcialidad de 4301 cifras",
        "parcialidad de 19 cifras",
    ],
)
def test_un_cfdi_incompleto_o_con_un_dato_ilegible_se_rechaza_con_su_motivo(xml, cambio, motivo):
    # La subida lee lotes: un XML así no debe tirar el lote con un error que no sea el rechazo.
    original = _xml(xml)
    contenido = original.replace(*cambio, 1)
    assert contenido != original

    with pytest.raises(CfdiRechazado, match=motivo):
        leer(contenido)


def test_la_parcialidad_se_lee_con_ceros_a_la_izquierda_y_hasta_18_cifras():
    """Control del rechazo de arriba: lo que sí es un número se sigue leyendo."""
    pago = _xml("pago")
    assert pago.count(b'NumParcialidad="1"') == 1

    def parcialidad(escrita: bytes) -> int:
        leido = leer(pago.replace(b'NumParcialidad="1"', b'NumParcialidad="%s"' % escrita))
        return leido.documentos_pagados[0].parcialidad

    assert parcialidad(b"007") == 7
    assert parcialidad(b"999999999999999999") == 999_999_999_999_999_999


def test_un_xml_de_justo_2_mb_si_se_lee():
    justo = INGRESO + b" " * (DOS_MB - len(INGRESO))
    assert len(justo) == DOS_MB

    assert leer(justo).uuid == "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"


def test_busca_por_espacio_de_nombres_y_no_por_prefijo():
    # El comprobante, en el espacio por omisión (sin prefijo), y el timbre con otro prefijo.
    otros_prefijos = (
        INGRESO.replace(b"xmlns:cfdi=", b"xmlns=")
        .replace(b"cfdi:", b"")
        .replace(b"xmlns:tfd=", b"xmlns:timbre=")
        .replace(b"tfd:", b"timbre:")
    )
    assert b"cfdi:" not in otros_prefijos
    assert b"tfd:" not in otros_prefijos

    assert leer(otros_prefijos) == leer(INGRESO)
