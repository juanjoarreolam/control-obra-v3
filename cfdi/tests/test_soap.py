"""El cliente del servicio de consulta del SAT (`cfdi.soap.PorSoap`), sin red: la petición que
manda la registra un `abrir` de mentiras, que contesta lo que la prueba le da. Ninguna prueba toca
el SAT.

La respuesta tiene la forma del WSDL del servicio (espacios `http://tempuri.org/` y el de
`Sat.Cfdi.Negocio.ConsultaCfdi.Servicio`); los textos de `Estado` y de la cancelación no los
documenta el SAT: la primera consulta real los confirma.
"""

import io
import urllib.error

import pytest

from cfdi.estatus import Estatus, SinRespuesta
from cfdi.soap import URL, PorSoap

EXPRESION = (
    "?id=5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18&re=A&B010101AB1&rr=COD150311QX2&tt=1.00&fe=x+y/z=="
)

RESPUESTA = b"""<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>
<ConsultaResponse xmlns="http://tempuri.org/"><ConsultaResult
 xmlns:a="http://schemas.datacontract.org/2004/07/Sat.Cfdi.Negocio.ConsultaCfdi.Servicio"
 xmlns:i="http://www.w3.org/2001/XMLSchema-instance">
<a:CodigoEstatus>S - Comprobante obtenido satisfactoriamente.</a:CodigoEstatus>
<a:EsCancelable>Cancelable con aceptaci\xc3\xb3n</a:EsCancelable>
<a:Estado>Vigente</a:Estado>
<a:EstatusCancelacion i:nil="true"/>
<a:ValidacionEFOS>200</a:ValidacionEFOS>
</ConsultaResult></ConsultaResponse></s:Body></s:Envelope>"""


class _Abrir:
    """`urllib.request.urlopen` de mentiras: guarda la petición y contesta `respuesta`, o lanza
    `error`."""

    def __init__(self, respuesta: bytes = RESPUESTA, error: Exception | None = None):
        self.respuesta, self.error = respuesta, error
        self.peticiones = []

    def __call__(self, peticion, timeout):
        self.peticiones.append((peticion, timeout))
        if self.error is not None:
            raise self.error
        return io.BytesIO(self.respuesta)


def test_manda_la_expresion_escapada_en_un_sobre_soap_y_lee_los_cinco_campos():
    abrir = _Abrir()

    respuesta = PorSoap(abrir=abrir).consultar(EXPRESION, 4.5)

    assert respuesta == Estatus(
        codigo_estatus="S - Comprobante obtenido satisfactoriamente.",
        estado="Vigente",
        es_cancelable="Cancelable con aceptación",
        estatus_cancelacion="",
        validacion_efos="200",
    )
    ((peticion, timeout),) = abrir.peticiones
    assert (peticion.full_url, peticion.get_method(), timeout) == (URL, "POST", 4.5)
    assert peticion.get_header("Soapaction") == '"http://tempuri.org/IConsultaCFDIService/Consulta"'
    assert peticion.get_header("Content-type") == "text/xml; charset=utf-8"
    cuerpo = peticion.data.decode()
    assert (
        "<tem:expresionImpresa>?id=5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18&amp;re=A&amp;B010101AB1"
        "&amp;rr=COD150311QX2&amp;tt=1.00&amp;fe=x+y/z==</tem:expresionImpresa>"
    ) in cuerpo


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timed out"),
        urllib.error.URLError("sin red"),
        urllib.error.HTTPError(URL, 503, "Service Unavailable", None, io.BytesIO(b"")),
        ConnectionResetError("cortada"),
    ],
)
def test_si_el_sat_no_responde_o_falla_es_sin_respuesta(error):
    with pytest.raises(SinRespuesta):
        PorSoap(abrir=_Abrir(error=error)).consultar(EXPRESION, 5)


@pytest.mark.parametrize(
    "respuesta",
    [
        b"<html>Mantenimiento</html>",
        b"no es XML",
        b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>',
        b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        b"<s:Fault><faultstring>error</faultstring></s:Fault></s:Body></s:Envelope>",
    ],
)
def test_una_respuesta_que_no_se_entiende_es_sin_respuesta(respuesta):
    with pytest.raises(SinRespuesta):
        PorSoap(abrir=_Abrir(respuesta)).consultar(EXPRESION, 5)


@pytest.mark.parametrize(
    "respuesta",
    [
        # Bien formada, pero de más de 64 KB: no se lee entera.
        RESPUESTA.replace(b"</s:Envelope>", b" " * (64 * 1024) + b"</s:Envelope>"),
        # Con una DTD sola, sin entidades: se rechaza por traerla.
        b"<!DOCTYPE s:Envelope>" + RESPUESTA,
    ],
    ids=["mas de 64 KB", "con DTD sin entidades"],
)
def test_una_respuesta_demasiado_grande_o_con_dtd_es_sin_respuesta(respuesta):
    with pytest.raises(SinRespuesta):
        PorSoap(abrir=_Abrir(respuesta)).consultar(EXPRESION, 5)
    # Control: la misma respuesta, sin eso, sí se lee.
    assert PorSoap(abrir=_Abrir(RESPUESTA)).consultar(EXPRESION, 5).estado == "Vigente"
