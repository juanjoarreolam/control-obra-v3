"""El servicio público de consulta de CFDI del SAT (`ConsultaCFDIService.svc`): SOAP 1.1, una sola
operación, sin credenciales ni certificado de cliente.

El sobre se arma a mano y la respuesta se lee con `defusedxml`, sin DTD: también es XML de afuera.
No hace falta una librería de SOAP para una operación con respuesta plana. Cualquier falla de la
red, del servicio o de su respuesta es `SinRespuesta`.
"""

import http.client
import time
import urllib.request
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from cfdi.estatus import Estatus, SinRespuesta

URL = "https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc"
_ACCION = "http://tempuri.org/IConsultaCFDIService/Consulta"
_RESULTADO = "{http://tempuri.org/}ConsultaResult"
_CAMPOS = "{http://schemas.datacontract.org/2004/07/Sat.Cfdi.Negocio.ConsultaCfdi.Servicio}"

# La respuesta trae cinco textos cortos: más que esto no es una respuesta del servicio.
_TOPE = 64 * 1024


class PorSoap:
    """La consulta de verdad. `abrir` es el `urlopen` con que sale a la red."""

    def __init__(self, abrir=urllib.request.urlopen):
        self._abrir = abrir

    def consultar(self, expresion: str, tiempo_limite: float) -> Estatus:
        peticion = urllib.request.Request(
            URL,
            data=_sobre(expresion),
            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{_ACCION}"'},
            method="POST",
        )
        try:
            with self._abrir(peticion, timeout=tiempo_limite) as respuesta:
                contenido = respuesta.read(_TOPE)
        except (OSError, http.client.HTTPException) as error:
            raise SinRespuesta(f"El SAT no respondió: {error}") from error
        return _leer(contenido)

    @staticmethod
    def reloj() -> float:
        return time.monotonic()


def _sobre(expresion: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"'
        ' xmlns:tem="http://tempuri.org/"><soap:Body><tem:Consulta>'
        f"<tem:expresionImpresa>{escape(expresion)}</tem:expresionImpresa>"
        "</tem:Consulta></soap:Body></soap:Envelope>"
    ).encode()


def _leer(contenido: bytes) -> Estatus:
    try:
        raiz = fromstring(contenido, forbid_dtd=True)
    except (DefusedXmlException, ParseError) as error:
        raise SinRespuesta("El SAT respondió algo que no es XML.") from error
    resultado = raiz.find(f".//{_RESULTADO}")
    if resultado is None:
        raise SinRespuesta("El SAT respondió sin el resultado de la consulta.")

    def campo(nombre: str) -> str:
        nodo = resultado.find(f"{_CAMPOS}{nombre}")
        return "" if nodo is None else (nodo.text or "").strip()

    return Estatus(
        codigo_estatus=campo("CodigoEstatus"),
        estado=campo("Estado"),
        es_cancelable=campo("EsCancelable"),
        estatus_cancelacion=campo("EstatusCancelacion"),
        validacion_efos=campo("ValidacionEFOS"),
    )
