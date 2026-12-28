"""El sello del emisor de un CFDI 4.0: que el XML sea el mismo que el emisor firmó y el SAT timbró.
Un comprobante solo entra a la app si su sello coincide con su contenido (ADR 0037).

    verificar(contenido)                     # `SelloInvalido` si no pasa
    SelloInvalido(motivo, reintentar=False)  # por qué; `reintentar`: la firmó una autoridad del
                                             # SAT que esta versión de la app no conoce
    usar(verificador) -> anterior            # en pruebas y en la guía, el doble
                                             # (`cfdi.memoria.SelloEnMemoria`)
    usar_autoridades(autoridades) -> anteriores  # en pruebas, otras autoridades del SAT

Lo verifica con `satcfdi`, que se importa al usarse, sin red, en este orden:

1. El atributo Certificado se lee: base64 de un certificado X.509 en DER.
2. Su número es el NoCertificado.
3. Es del RFC del emisor (Emisor.Rfc, en mayúsculas y sin espacios).
4. Estaba vigente en la Fecha del comprobante, leída en la hora del centro del país, sin holgura.
5. Lo emitió una autoridad del SAT: la cadena se valida contra las autoridades que trae
   `satcfdi` (`CertsProd.zip`) en la fecha en que empezó el certificado, no en la del comprobante.
   Un certificado de sello dura cuatro años y su autoridad puede vencer antes: validarlo en la fecha
   del comprobante rechazaría para siempre las facturas legítimas que el emisor firmó después de
   que venció su autoridad. Si la autoridad no está entre las conocidas, el motivo es
   `AUTORIDAD_DESCONOCIDA`, con `reintentar`: una versión de la app con las nuevas la aceptará.
   La firma del certificado que no es RSA con un hash, o de un algoritmo que no se conoce, no es
   la de una autoridad del SAT.
6. El Sello (SHA-256 con RSA) coincide con la cadena original del comprobante, armada con la hoja
   del SAT que trae `satcfdi` sobre el XML tal como llegó, leído con lxml sin entidades ni red.
   Con un certificado cuya llave no es RSA, el sello no se lee.
7. El SelloCFD del timbre (el primero, el que lee `cfdi.lector`) es el Sello.

No verifica el UUID del timbre ni el SelloSAT: piden los certificados del SAT por red. Un XML con
otro UUID pasa el sello, pero el SAT no lo encuentra al consultarlo (`cfdi.estatus`).

Todo lo que no se lee (el certificado, el sello, el XML, una fecha) es un rechazo con su motivo,
nunca otro error: la subida verifica lotes, y un XML así no debe tirar el resto. Se verifica
después de `cfdi.lector`, que ya rechaza lo que no es un CFDI 4.0, el XML con DOCTYPE y el que pesa
de más.
"""

import base64
import binascii
import datetime
import functools
from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol
from zoneinfo import ZoneInfo

if TYPE_CHECKING:  # solo para anotar: `satcfdi` y `cryptography` se importan al usarse
    from cryptography import x509

_CFDI = "http://www.sat.gob.mx/cfd/4"
_ESPACIOS = {"cfdi": _CFDI, "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital"}
# La Fecha del comprobante no trae zona: es la hora del centro del país.
_CENTRO = ZoneInfo("America/Mexico_City")

XML_ILEGIBLE = "El XML no se puede leer para verificar su sello."
CERTIFICADO_ILEGIBLE = "El certificado del XML no se puede leer."
OTRO_NUMERO = "El NoCertificado no es el número del certificado del XML."
OTRO_RFC = "El certificado es de otro RFC."
FUERA_DE_VIGENCIA = "El certificado no estaba vigente en la fecha de la factura."
SIN_AUTORIDAD = "El certificado no lo emitió una autoridad del SAT."
# El único motivo que `reintentar` acompaña. El script de descarga (`sat.subida`) cuenta esas
# facturas como falla de la noche, para que el aviso lo diga, y las reconoce por el código, que
# la app le contesta junto al motivo: el texto es para personas y su redacción puede cambiar.
AUTORIDAD_DESCONOCIDA = "La firmó una autoridad del SAT que esta versión de la app no conoce."
CODIGO_DE_AUTORIDAD_DESCONOCIDA = "autoridad_desconocida"
SELLO_ILEGIBLE = "El sello del emisor no se puede leer."
NO_COINCIDE = (
    "El sello del emisor no coincide con el contenido: el XML se alteró después de timbrarse."
)
SIN_TIMBRE = "El XML no trae el timbre fiscal: no está timbrado."
OTRO_SELLO_EN_EL_TIMBRE = "El sello del timbre no es el del emisor."


class SelloInvalido(Exception):
    """El sello no pasa; `motivo` dice por qué, para quien lo subió. Con `reintentar`, la firmó
    una autoridad del SAT que esta versión de la app no conoce: no se guarda, pero el script la
    vuelve a enviar cada noche."""

    def __init__(self, motivo: str, *, reintentar: bool = False):
        super().__init__(motivo)
        self.motivo = motivo
        self.reintentar = reintentar


class Verificador(Protocol):
    """La verificación del sello: la de verdad y, en pruebas y en la guía, el doble."""

    def verificar(self, contenido: bytes) -> None: ...  # SelloInvalido


_actual: Verificador | None = None
# Las autoridades contra las que se valida el certificado; None, las del SAT que trae `satcfdi`.
_autoridades: "tuple[x509.Certificate, ...] | None" = None


def usar(verificador: Verificador | None) -> Verificador | None:
    """Fija la verificación (None: la de verdad). Devuelve la anterior."""
    global _actual
    anterior, _actual = _actual, verificador
    return anterior


def usar_autoridades(
    autoridades: "Iterable[x509.Certificate] | None",
) -> "tuple[x509.Certificate, ...] | None":
    """Fija las autoridades contra las que se valida el certificado (None: las del SAT que trae
    `satcfdi`). Devuelve las anteriores."""
    global _autoridades
    anteriores = _autoridades
    _autoridades = None if autoridades is None else tuple(autoridades)
    return anteriores


def verificar(contenido: bytes) -> None:
    """Nada si el sello de `contenido`, el XML de un CFDI 4.0 que `cfdi.lector` ya leyó, coincide
    con lo que trae; `SelloInvalido` con el motivo si no."""
    if _actual is not None:
        _actual.verificar(contenido)
        return
    _verificar(contenido)


def _verificar(contenido: bytes) -> None:
    from lxml import etree
    from OpenSSL.crypto import Error as ErrorDeOpenSSL

    try:
        raiz = etree.fromstring(contenido, etree.XMLParser(resolve_entities=False, no_network=True))
    except (etree.Error, ValueError):
        raise SelloInvalido(XML_ILEGIBLE) from None
    try:
        _en_orden(raiz)
    except SelloInvalido:
        raise
    except ErrorDeOpenSSL:
        raise SelloInvalido(CERTIFICADO_ILEGIBLE) from None
    except (binascii.Error, ValueError, etree.Error):
        raise SelloInvalido(NO_COINCIDE) from None


def _en_orden(raiz) -> None:
    from cryptography.exceptions import UnsupportedAlgorithm
    from satcfdi.models import Certificate

    certificado = _certificado(raiz, Certificate)
    if certificado.certificate_number != raiz.get("NoCertificado"):
        raise SelloInvalido(OTRO_NUMERO)
    emisor = raiz.find("cfdi:Emisor", _ESPACIOS)
    rfc = "" if emisor is None else "".join((emisor.get("Rfc") or "").split()).upper()
    if _rfc_del(certificado) != rfc:
        raise SelloInvalido(OTRO_RFC)
    x509 = certificado.certificate.to_cryptography()
    try:
        fecha = datetime.datetime.fromisoformat(raiz.get("Fecha") or "").replace(tzinfo=_CENTRO)
    except ValueError:
        raise SelloInvalido(FUERA_DE_VIGENCIA) from None
    if not x509.not_valid_before_utc <= fecha <= x509.not_valid_after_utc:
        raise SelloInvalido(FUERA_DE_VIGENCIA)
    try:
        # En la fecha en que empezó el certificado, no en la del comprobante (ver arriba).
        emitido = _almacen().verify_certificate(x509, at=x509.not_valid_before_utc)
    except KeyError:  # la autoridad que lo emitió no es ninguna de las conocidas
        raise SelloInvalido(AUTORIDAD_DESCONOCIDA, reintentar=True) from None
    except (TypeError, UnsupportedAlgorithm):
        # `satcfdi` da por hecho RSA con un hash: una firma sin hash (Ed25519) o de un algoritmo
        # que `cryptography` no conoce no es la de una autoridad del SAT.
        raise SelloInvalido(SIN_AUTORIDAD) from None
    if not emitido:
        raise SelloInvalido(SIN_AUTORIDAD)
    sello = raiz.get("Sello") or ""
    try:
        firma = base64.b64decode(sello, validate=True)
    except (binascii.Error, ValueError):
        raise SelloInvalido(SELLO_ILEGIBLE) from None
    try:
        coincide = certificado.verify_sha256(_cadena_original(raiz).encode(), firma)
    except TypeError:  # la llave del certificado no es RSA: `satcfdi` no verifica otro sello
        raise SelloInvalido(SELLO_ILEGIBLE) from None
    if not coincide:
        raise SelloInvalido(NO_COINCIDE)
    timbre = raiz.find("cfdi:Complemento/tfd:TimbreFiscalDigital", _ESPACIOS)
    if timbre is None:
        raise SelloInvalido(SIN_TIMBRE)
    if timbre.get("SelloCFD") != sello:
        raise SelloInvalido(OTRO_SELLO_EN_EL_TIMBRE)


def _certificado(raiz, Certificate):
    """El certificado del atributo Certificado; `SelloInvalido` si no se lee."""
    from OpenSSL.crypto import Error as ErrorDeOpenSSL

    try:
        der = base64.b64decode(raiz.get("Certificado") or "", validate=True)
        return Certificate.load_certificate(der)
    except (binascii.Error, ValueError, ErrorDeOpenSSL):
        raise SelloInvalido(CERTIFICADO_ILEGIBLE) from None


def _rfc_del(certificado) -> str:
    """El RFC del certificado, o "" si no trae uno que se lea."""
    try:
        return str(certificado.rfc or "")
    except ValueError:  # `satcfdi` no reconoce su forma
        return ""


def _cadena_original(raiz) -> str:
    from satcfdi.transform import xslt_transform

    return str(xslt_transform(f"{{{_CFDI}}}Comprobante", "4.0")(raiz))


def _almacen():
    from satcfdi.models import CertificateStore

    if _autoridades is None:
        return _del_sat()
    return CertificateStore(_autoridades)


@functools.cache
def _del_sat():
    """Las autoridades del SAT que trae `satcfdi`, leídas una vez."""
    from pathlib import Path

    import satcfdi.transform
    from satcfdi.models import CertificateStore

    return CertificateStore.create(Path(satcfdi.transform.__file__).parent / "CertsProd.zip")
