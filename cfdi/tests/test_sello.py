"""El sello del emisor (`cfdi.sello.verificar`), de verdad: una autoridad y un CSD de prueba
(`cfdi.tests.firmados`) firman la cadena original de los XML inventados del lector, como el
emisor al facturar, y la prueba altera el XML firmado o firma con otro certificado.

La autoridad de prueba se inyecta en lugar de las del SAT (`usar_autoridades`): lo hace la fixture
`sello_de_verdad` (conftest.py), encima del doble que acepta todo.
"""

import base64
import datetime
import re
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from cfdi import lector, sello
from cfdi.__main__ import main as guia_local
from cfdi.sello import SelloInvalido
from cfdi.tests import firmados
from cfdi.tests.firmados import AUTORIDAD, CSD, autoridad, csd, firmar

_XML = Path(__file__).parent / "xml"
INGRESO = (_XML / "ingreso.xml").read_bytes()  # del 2026-10-31T23:47:05, de ROGM750312K45
EGRESO = (_XML / "egreso.xml").read_bytes()
PAGO = (_XML / "pago.xml").read_bytes()
SUSTITUCION = (_XML / "sustitucion.xml").read_bytes()  # de AMA0907223T8

pytestmark = pytest.mark.usefixtures("sello_de_verdad")


def _cambiado(contenido: bytes, antes: str, despues: str) -> bytes:
    assert contenido.count(antes.encode()) == 1, antes
    return contenido.replace(antes.encode(), despues.encode())


def _motivo(contenido: bytes) -> str:
    with pytest.raises(SelloInvalido) as rechazo:
        sello.verificar(contenido)
    assert not rechazo.value.reintentar
    return rechazo.value.motivo


def test_firmado_tal_cual_pasa():
    sello.verificar(firmar(INGRESO, CSD))


# Lo que el emisor firmó, cambiado después de timbrarse.


@pytest.mark.parametrize(
    "antes, despues",
    [
        ('TipoDeComprobante="I"', 'TipoDeComprobante="E"'),
        ('Moneda="MXN"', 'Moneda="USD"'),
        ('Descripcion="Cemento gris CPC 30 R, bulto de 50 kg"', 'Descripcion="Cemento gris"'),
        ('Cantidad="40"', 'Cantidad="400"'),
    ],
)
def test_un_dato_del_comprobante_cambiado_se_rechaza(antes, despues):
    alterado = _cambiado(firmar(INGRESO, CSD), antes, despues)

    lector.leer(alterado)  # el lector solo no lo ve
    assert _motivo(alterado) == sello.NO_COINCIDE


def test_el_total_cambiado_con_subtotal_e_iva_que_cuadran_se_rechaza():
    # 10076.00 - 431.00 + 1470.24 - 108.06 = 11007.18: el lector lo suma bien.
    alterado = firmar(INGRESO, CSD)
    for antes, despues in (
        ('SubTotal="9076.00"', 'SubTotal="10076.00"'),
        ('TotalImpuestosTrasladados="1310.24"', 'TotalImpuestosTrasladados="1470.24"'),
        ('Total="9847.18"', 'Total="11007.18"'),
    ):
        alterado = _cambiado(alterado, antes, despues)

    assert str(lector.leer(alterado).total) == "11007.18"
    assert _motivo(alterado) == sello.NO_COINCIDE


def test_el_uuid_de_un_cfdi_relacionado_cambiado_se_rechaza():
    de_aceros = csd(
        AUTORIDAD, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1), rfc="AMA0907223T8"
    )
    firmado = firmar(SUSTITUCION, de_aceros)
    sello.verificar(firmado)  # control: tal cual pasa

    alterado = _cambiado(
        firmado,
        'UUID="d4f7a2c9-8b1e-4d3a-9f6c-7a0e5b2d8c16"',
        'UUID="d4f7a2c9-8b1e-4d3a-9f6c-7a0e5b2d8c17"',
    )

    assert _motivo(alterado) == sello.NO_COINCIDE


def test_solo_el_uuid_del_timbre_cambiado_pasa():
    # El timbre no entra en la cadena original del emisor: lo atrapa la consulta al SAT.
    alterado = _cambiado(
        firmar(INGRESO, CSD),
        'UUID="5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"',
        'UUID="5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f19"',
    )

    sello.verificar(alterado)


# El certificado.


def test_un_certificado_de_otro_rfc_se_rechaza():
    de_aceros = csd(
        AUTORIDAD, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1), rfc="AMA0907223T8"
    )

    assert _motivo(firmar(INGRESO, de_aceros)) == sello.OTRO_RFC


def test_el_rfc_del_emisor_se_compara_en_mayusculas_y_sin_espacios():
    con_espacios = _cambiado(INGRESO, 'Rfc="ROGM750312K45"', 'Rfc=" rogm750312k45 "')

    sello.verificar(firmar(con_espacios, CSD))


def test_un_nocertificado_distinto_del_certificado_se_rechaza():
    # Firmado con ese número en la cadena: solo la comparación con el certificado lo ve.
    firmado = firmar(INGRESO, CSD, numero="00001000000599999999")

    assert _motivo(firmado) == sello.OTRO_NUMERO


def test_sin_el_atributo_certificado_se_rechaza():
    firmado = firmar(INGRESO, CSD)
    sin_certificado = re.sub(rb' Certificado="[^"]*"', b"", firmado)

    assert _motivo(sin_certificado) == sello.CERTIFICADO_ILEGIBLE


def test_una_fecha_fuera_de_la_vigencia_del_csd_se_rechaza():
    vencido = csd(AUTORIDAD, datetime.datetime(2026, 1, 1), datetime.datetime(2026, 6, 30))

    assert _motivo(firmar(INGRESO, vencido)) == sello.FUERA_DE_VIGENCIA


# La Fecha del ingreso, 2026-10-31T23:47:05 en el centro del país, es 2026-11-01T05:47:05 en UTC.
# Leída como UTC, caería seis horas antes.
_UTC = datetime.UTC


@pytest.mark.parametrize(
    "desde, hasta, pasa",
    [
        # Vence un segundo antes, en UTC: leída como UTC, pasaría.
        (datetime.datetime(2026, 1, 1), datetime.datetime(2026, 11, 1, 5, 47, 4), False),
        # Vence en ese mismo segundo: sin holgura, pero dentro.
        (datetime.datetime(2026, 1, 1), datetime.datetime(2026, 11, 1, 5, 47, 5), True),
        # Empieza en ese mismo segundo.
        (datetime.datetime(2026, 11, 1, 5, 47, 5), datetime.datetime(2030, 1, 1), True),
        # Empieza un segundo después.
        (datetime.datetime(2026, 11, 1, 5, 47, 6), datetime.datetime(2030, 1, 1), False),
    ],
)
def test_la_vigencia_se_compara_con_la_fecha_en_la_hora_del_centro_sin_holgura(desde, hasta, pasa):
    firmado = firmar(
        INGRESO, csd(AUTORIDAD, desde.replace(tzinfo=_UTC), hasta.replace(tzinfo=_UTC))
    )

    if pasa:
        sello.verificar(firmado)
    else:
        assert _motivo(firmado) == sello.FUERA_DE_VIGENCIA


def test_una_autoridad_vencida_valida_el_csd_que_emitio_mientras_estaba_vigente():
    # Una autoridad que vence el 2027-05-03, un CSD que emitió en 2026 y una factura del
    # 2027-06-01: la cadena se valida en la fecha en que empezó el CSD.
    vencida = autoridad(
        datetime.datetime(2023, 5, 3), datetime.datetime(2027, 5, 3), nombre="AUTORIDAD AC5"
    )
    del_2026 = csd(vencida, datetime.datetime(2026, 3, 1), datetime.datetime(2030, 3, 1))
    de_junio = _cambiado(INGRESO, 'Fecha="2026-10-31T23:47:05"', 'Fecha="2027-06-01T10:00:00"')
    sello.usar_autoridades([vencida.certificado])

    sello.verificar(firmar(de_junio, del_2026))


def test_un_csd_que_empezo_cuando_su_autoridad_ya_habia_vencido_se_rechaza():
    # Control de la anterior: la fecha de inicio del CSD sí se compara con la de la autoridad.
    vencida = autoridad(
        datetime.datetime(2020, 1, 1), datetime.datetime(2025, 12, 31), nombre="AUTORIDAD AC4"
    )
    del_2026 = csd(vencida, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1))
    sello.usar_autoridades([vencida.certificado])

    assert _motivo(firmar(INGRESO, del_2026)) == sello.SIN_AUTORIDAD


def test_un_csd_que_firmo_otra_autoridad_con_el_mismo_nombre_se_rechaza():
    # La misma autoridad por su nombre, con otra llave: la firma del CSD no es suya.
    impostora = firmados.con_otra_llave(AUTORIDAD)
    ajeno = csd(impostora, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1))

    assert _motivo(firmar(INGRESO, ajeno)) == sello.SIN_AUTORIDAD


# Las llaves que no son RSA. Ed25519 firma sin algoritmo de hash, que `satcfdi` da por hecho.
_QUE_NO_ES_RSA = {
    "ecdsa": lambda: ec.generate_private_key(ec.SECP256R1()),
    "ed25519": ed25519.Ed25519PrivateKey.generate,
}


@pytest.mark.parametrize("clase", _QUE_NO_ES_RSA)
def test_un_csd_con_el_nombre_de_la_autoridad_y_una_firma_que_no_es_rsa_se_rechaza(clase):
    impostora = firmados.con_otra_llave(AUTORIDAD, _QUE_NO_ES_RSA[clase]())
    ajeno = csd(impostora, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1))

    assert _motivo(firmar(INGRESO, ajeno)) == sello.SIN_AUTORIDAD


def test_un_csd_con_un_algoritmo_de_firma_que_no_se_conoce_se_rechaza():
    # El CSD de la autoridad, con el identificador de su algoritmo de firma (SHA-256 con RSA,
    # 1.2.840.113549.1.1.11) cambiado por uno que no existe (…1.99), en sus dos lugares.
    der = CSD.certificado.public_bytes(serialization.Encoding.DER)
    sha256_con_rsa = bytes.fromhex("2a864886f70d01010b")
    assert der.count(sha256_con_rsa) == 2
    otro = der.replace(sha256_con_rsa, bytes.fromhex("2a864886f70d010163"))
    raro = firmados.Llave(x509.load_der_x509_certificate(otro), CSD.privada)

    assert _motivo(firmar(INGRESO, raro)) == sello.SIN_AUTORIDAD


@pytest.mark.parametrize("clase", _QUE_NO_ES_RSA)
def test_el_sello_de_un_csd_de_la_autoridad_con_una_llave_que_no_es_rsa_no_se_lee(clase):
    # Lo emitió la autoridad, pero su sello no es SHA-256 con RSA.
    de_otra_clase = csd(
        AUTORIDAD,
        datetime.datetime(2026, 1, 1),
        datetime.datetime(2030, 1, 1),
        privada=_QUE_NO_ES_RSA[clase](),
    )

    assert _motivo(firmar(INGRESO, de_otra_clase)) == sello.SELLO_ILEGIBLE


def test_una_autoridad_que_la_app_no_conoce_se_rechaza_para_reintentar():
    nueva = autoridad(
        datetime.datetime(2026, 1, 1), datetime.datetime(2034, 1, 1), nombre="AUTORIDAD AC6"
    )
    firmado = firmar(
        INGRESO, csd(nueva, datetime.datetime(2026, 2, 1), datetime.datetime(2030, 2, 1))
    )

    with pytest.raises(SelloInvalido) as rechazo:
        sello.verificar(firmado)

    assert (rechazo.value.motivo, rechazo.value.reintentar) == (sello.AUTORIDAD_DESCONOCIDA, True)
    assert sello.AUTORIDAD_DESCONOCIDA == (
        "La firmó una autoridad del SAT que esta versión de la app no conoce."
    )


def test_sin_inyectar_autoridades_valida_contra_las_del_sat():
    # Las del SAT que trae satcfdi no conocen a la autoridad de prueba.
    sello.usar_autoridades(None)

    with pytest.raises(SelloInvalido) as rechazo:
        sello.verificar(firmar(INGRESO, CSD))

    assert (rechazo.value.motivo, rechazo.value.reintentar) == (sello.AUTORIDAD_DESCONOCIDA, True)


# Lo que no se lee: un rechazo con su motivo, nunca otro error.


def _recortado(contenido: bytes, atributo: str, cuantos: int) -> bytes:
    """`contenido` con el valor de `atributo` del comprobante sin sus `cuantos` últimos
    caracteres."""
    patron = re.compile(rf' {atributo}="([^"]*)"'.encode())
    valor = patron.search(contenido).group(1)
    return patron.sub(f' {atributo}="'.encode() + valor[:-cuantos] + b'"', contenido, count=1)


@pytest.mark.parametrize("cuantos", [1, 4, 10, 200])
def test_un_certificado_en_base64_truncado_se_rechaza(cuantos):
    truncado = _recortado(firmar(INGRESO, CSD), "Certificado", cuantos)

    assert _motivo(truncado) == sello.CERTIFICADO_ILEGIBLE


# El sello de una llave de 2048 bits mide 344 caracteres en base64, los dos últimos de relleno. Sin
# 1 o sin 10 ya no es base64 (no quedan de cuatro en cuatro); sin 4 o sin 200 sí lo es, de otra
# firma más corta.
@pytest.mark.parametrize(
    ("cuantos", "motivo"),
    [
        (1, sello.SELLO_ILEGIBLE),
        (4, sello.NO_COINCIDE),
        (10, sello.SELLO_ILEGIBLE),
        (200, sello.NO_COINCIDE),
    ],
)
def test_un_sello_en_base64_truncado_se_rechaza(cuantos, motivo):
    firmado = firmar(INGRESO, CSD)
    assert len(re.search(rb' Sello="([^"]*)"', firmado).group(1)) == 344
    truncado = _recortado(firmado, "Sello", cuantos)

    assert _motivo(truncado) == motivo


def test_un_sello_que_no_es_base64_se_rechaza():
    firmado = firmar(INGRESO, CSD)
    otro = re.sub(rb' Sello="[^"]*"', b' Sello="esto no es base64!"', firmado, count=1)

    assert _motivo(otro) == sello.SELLO_ILEGIBLE


def test_un_xml_que_lxml_no_lee_se_rechaza():
    assert _motivo(b"<cfdi:Comprobante") == sello.XML_ILEGIBLE


def test_sin_el_timbre_se_rechaza():
    # El timbre no entra en la cadena original: sin él, el sello del emisor sigue coincidiendo.
    firmado = firmar(INGRESO, CSD)
    sin_timbre, quitados = re.subn(rb"<tfd:TimbreFiscalDigital [^>]*/>", b"", firmado)
    assert quitados == 1

    assert _motivo(sin_timbre) == sello.SIN_TIMBRE
    assert sello.SIN_TIMBRE == "El XML no trae el timbre fiscal: no está timbrado."


def test_el_timbre_que_llega_en_una_entidad_no_cuenta_el_xml_se_lee_sin_entidades():
    firmado = firmar(INGRESO, CSD)
    sello.verificar(firmado)  # control: con el timbre escrito tal cual, pasa
    timbre = re.search(rb"<tfd:TimbreFiscalDigital [^>]*/>", firmado)[0]
    assert b"'" not in timbre and b"&" not in timbre and b"%" not in timbre
    # La entidad declara sus espacios de nombres: quien la resolviera hallaría el timbre.
    en_la_entidad = timbre.replace(
        b"<tfd:TimbreFiscalDigital ",
        b'<tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" '
        b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" ',
    )
    con_entidad = firmado.replace(timbre, b"&timbre;").replace(
        b"<cfdi:Comprobante ",
        b"<!DOCTYPE comprobante [<!ENTITY timbre '" + en_la_entidad + b"'>]>\n<cfdi:Comprobante ",
        1,
    )

    assert _motivo(con_entidad) == sello.SIN_TIMBRE


def test_un_sellocfd_distinto_del_sello_se_rechaza():
    firmado = firmar(INGRESO, CSD)
    otro = base64.b64encode(b"otro sello" * 25).decode()
    alterado = re.sub(rb'SelloCFD="[^"]*"', f'SelloCFD="{otro}"'.encode(), firmado)

    assert _motivo(alterado) == sello.OTRO_SELLO_EN_EL_TIMBRE


# Egresos, complementos de pago e impuestos locales.


@pytest.mark.parametrize(
    "contenido, antes, despues",
    [
        (EGRESO, 'Descripcion="Bonificación por pronto pago"', 'Descripcion="Bonificación"'),
        (EGRESO, 'TipoRelacion="03"', 'TipoRelacion="04"'),
        (PAGO, 'ImpPagado="5000.00"', 'ImpPagado="7000.00"'),
        (PAGO, 'Monto="4847.18"', 'Monto="9847.18"'),
    ],
)
def test_un_egreso_y_un_complemento_firmados_pasan_y_alterados_no(contenido, antes, despues):
    firmado = firmar(contenido, CSD)
    sello.verificar(firmado)

    alterado = _cambiado(firmado, antes, despues)

    lector.leer(alterado)
    assert _motivo(alterado) == sello.NO_COINCIDE


# El ingreso con el complemento de impuestos locales: 9847.18 + 90.76 de traslados locales.
_LOCALES = (
    '<implocal:ImpuestosLocales xmlns:implocal="http://www.sat.gob.mx/implocal" version="1.0" '
    'TotaldeRetenciones="0.00" TotaldeTraslados="90.76"><implocal:TrasladosLocales '
    'ImpLocTrasladado="ISH" TasadeTraslado="1.00" Importe="90.76"/></implocal:ImpuestosLocales>'
)
CON_LOCALES = _cambiado(
    _cambiado(INGRESO, "<tfd:TimbreFiscalDigital ", f"{_LOCALES}<tfd:TimbreFiscalDigital "),
    'Total="9847.18"',
    'Total="9937.94"',
)


def test_un_ingreso_con_impuestos_locales_firmado_pasa_y_alterados_no():
    firmado = firmar(CON_LOCALES, CSD)
    sello.verificar(firmado)
    alterado = firmado
    for antes, despues in (
        ('TotaldeTraslados="90.76"', 'TotaldeTraslados="190.76"'),
        ('Total="9937.94"', 'Total="10037.94"'),
    ):
        alterado = _cambiado(alterado, antes, despues)

    lector.leer(alterado)  # suma con los locales
    assert _motivo(alterado) == sello.NO_COINCIDE


# La guía local: `python -m cfdi <carpeta>`.


def test_la_guia_local_dice_de_cada_xml_si_pasa_o_por_que_no_sin_tocar_la_carpeta(tmp_path, capsys):
    firmado = firmar(INGRESO, CSD)
    archivos = {
        "A1532.xml": firmado,
        "A1532-moneda.XML": _cambiado(firmado, 'Moneda="MXN"', 'Moneda="USD"'),
        "nota.txt": b"no es un XML",
        "roto.xml": b"<cfdi:Comprobante",
    }
    for nombre, contenido in archivos.items():
        (tmp_path / nombre).write_bytes(contenido)

    codigo = guia_local([str(tmp_path)])

    assert capsys.readouterr().out.splitlines() == [
        "A1532-moneda.XML: " + sello.NO_COINCIDE,
        "A1532.xml: pasa",
        "roto.xml: El archivo no es un XML válido.",
    ]
    assert codigo == 1
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == archivos


def test_la_guia_local_sale_con_cero_si_todos_pasan(tmp_path, capsys):
    (tmp_path / "A1532.xml").write_bytes(firmar(INGRESO, CSD))

    assert guia_local([str(tmp_path)]) == 0
    assert capsys.readouterr().out == "A1532.xml: pasa\n"
