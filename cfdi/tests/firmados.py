"""Comprobantes firmados de verdad para las pruebas del sello (`cfdi.sello`): una autoridad y un
certificado de sello digital (CSD) de prueba, generados con `cryptography`, firman la cadena
original de un XML, como el emisor al facturar. Ningún certificado ni comprobante real.

    AUTORIDAD, CSD                               # la autoridad de prueba, vigente de 2020 a
                                                 # 2035, y un CSD de EMISOR que ella emitió,
                                                 # vigente de 2026 a 2030
    autoridad(desde, hasta) -> Llave             # una autoridad certificadora, raíz
    csd(autoridad, desde, hasta, *, rfc, numero) -> Llave  # un CSD que esa autoridad emitió
    firmar(contenido, csd, *, numero=None) -> bytes  # el XML con su NoCertificado, su
                                                 # Certificado, su Sello y el SelloCFD del timbre

La fixture `sello_de_verdad` (conftest.py) verifica el sello de verdad, contra `AUTORIDAD` en
lugar de las del SAT. Las llaves RSA se generan una vez por proceso: generarlas es lo que tarda.
"""

import base64
import datetime
import functools
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.name import _ASN1Type
from cryptography.x509.oid import NameOID
from lxml import etree

EMISOR = "ROGM750312K45"  # el de los XML inventados del lector
NUMERO = "00001000000512345678"  # el NoCertificado de los XML inventados del lector

_UTC = datetime.UTC
_CFDI = "http://www.sat.gob.mx/cfd/4"
_TFD = "http://www.sat.gob.mx/TimbreFiscalDigital"


@dataclass(frozen=True)
class Llave:
    """Un certificado con su llave privada."""

    certificado: x509.Certificate
    privada: rsa.RSAPrivateKey


@functools.cache
def _llave_privada(cual: str) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _utc(fecha: datetime.datetime) -> datetime.datetime:
    return fecha if fecha.tzinfo is not None else fecha.replace(tzinfo=_UTC)


def autoridad(
    desde: datetime.datetime,
    hasta: datetime.datetime,
    *,
    nombre: str = "AUTORIDAD CERTIFICADORA DE PRUEBA",
) -> Llave:
    """Una autoridad certificadora raíz, vigente de `desde` a `hasta` (en UTC si no traen
    zona). Con otro `nombre`, es otra autoridad."""
    privada = _llave_privada(f"autoridad {nombre}")
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    certificado = (
        x509.CertificateBuilder()
        .subject_name(sujeto)
        .issuer_name(sujeto)
        .public_key(privada.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_utc(desde))
        .not_valid_after(_utc(hasta))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(privada, hashes.SHA256())
    )
    return Llave(certificado, privada)


def csd(
    emisora: Llave,
    desde: datetime.datetime,
    hasta: datetime.datetime,
    *,
    rfc: str = EMISOR,
    numero: str = NUMERO,
) -> Llave:
    """Un CSD del contribuyente `rfc`, con el número `numero`, vigente de `desde` a `hasta`
    (en UTC si no traen zona), que emitió la autoridad `emisora`. Como los del SAT, el RFC va en
    el x500UniqueIdentifier del sujeto y el número de serie es el número del certificado escrito en
    ASCII."""
    privada = _llave_privada("csd")
    sujeto = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "CONTRIBUYENTE DE PRUEBA"),
            x509.NameAttribute(
                NameOID.X500_UNIQUE_IDENTIFIER, f"{rfc} / ", _type=_ASN1Type.UTF8String
            ),
        ]
    )
    certificado = (
        x509.CertificateBuilder()
        .subject_name(sujeto)
        .issuer_name(emisora.certificado.subject)
        .public_key(privada.public_key())
        .serial_number(int.from_bytes(numero.encode(), "big"))
        .not_valid_before(_utc(desde))
        .not_valid_after(_utc(hasta))
        .sign(emisora.privada, hashes.SHA256())
    )
    return Llave(certificado, privada)


AUTORIDAD = autoridad(datetime.datetime(2020, 1, 1), datetime.datetime(2035, 1, 1))
CSD = csd(AUTORIDAD, datetime.datetime(2026, 1, 1), datetime.datetime(2030, 1, 1))


def cadena_original(raiz: etree._Element) -> str:
    """La cadena original del comprobante, con la hoja del SAT que trae `satcfdi`."""
    from satcfdi.transform import xslt_transform

    return str(xslt_transform(f"{{{_CFDI}}}Comprobante", "4.0")(raiz))


def firmar(contenido: bytes, llave: Llave, *, numero: str | None = None) -> bytes:
    """`contenido` firmado con `llave`: su NoCertificado (`numero`, o el de la llave), su
    Certificado, su Sello sobre la cadena original y, en el timbre, el SelloCFD, igual al Sello."""
    raiz = etree.fromstring(contenido, etree.XMLParser(resolve_entities=False, no_network=True))
    raiz.set("NoCertificado", numero or _numero(llave.certificado))
    der = llave.certificado.public_bytes(serialization.Encoding.DER)
    raiz.set("Certificado", base64.b64encode(der).decode())
    firma = llave.privada.sign(cadena_original(raiz).encode(), padding.PKCS1v15(), hashes.SHA256())
    sello = base64.b64encode(firma).decode()
    raiz.set("Sello", sello)
    timbre = raiz.find(f"{{{_CFDI}}}Complemento/{{{_TFD}}}TimbreFiscalDigital")
    timbre.set("SelloCFD", sello)
    return etree.tostring(raiz.getroottree(), xml_declaration=True, encoding="UTF-8")


def _numero(certificado: x509.Certificate) -> str:
    """El número del certificado: su número de serie leído como ASCII."""
    serie = certificado.serial_number
    return serie.to_bytes((serie.bit_length() + 7) // 8, "big").decode()
