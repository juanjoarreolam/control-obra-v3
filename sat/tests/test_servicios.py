"""Las implementaciones de verdad del SAT, de las credenciales y de la app, sin tocar ni el SAT ni
el Administrador de credenciales ni la app: el cliente de `satcfdi`, la lectura de contraseñas y
la red son dobles, y cada e.firma es un certificado generado aquí, que no es de nadie."""

import base64
import io
import json
import threading
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path

import pytest
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from satcfdi.exceptions import ResponseError

from sat import corrida, servicios, subida
from sat.configuracion import Configuracion, Empresa
from sat.descarga import (
    Efirma,
    EfirmaInservible,
    FallaDelSat,
    Registro,
    SatSinRespuesta,
    SolicitudPerdida,
    Verificacion,
)
from sat.servicios import AppPorHttp, CredencialesDeWindows, SatDescargaMasiva
from sat.subida import AppSinRespuesta, Contestada, LoQueContesta, TokenRechazado
from sat.tests.dobles import AppSimulada, CredencialesDePrueba, RelojSimulado, cfdi

EFIRMA = Efirma(
    cer=b"cer de CIMA",
    key=b"key de CIMA",
    contrasena="clave-de-cima-7Hq2",
    vence=datetime(2029, 6, 30, 13, 45),
)


@cache
def _generada(vence: datetime, contrasena: str) -> tuple[bytes, bytes]:
    """Un `.cer` que vence en `vence` (UTC) y su `.key` cifrado con `contrasena`, como los del
    SAT: DER, y la llave en PKCS#8."""
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "E.FIRMA DE PRUEBA")])
    cer = (
        x509.CertificateBuilder()
        .subject_name(nombre)
        .issuer_name(nombre)
        .public_key(llave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=UTC))
        .not_valid_after(vence)
        .sign(llave, hashes.SHA256())
    )
    key = llave.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(contrasena.encode()),
    )
    return cer.public_bytes(serialization.Encoding.DER), key


class ClienteGrabado:
    """Un `satcfdi.pacs.sat.SAT` que anota lo que se le pide y contesta lo que se le dé; si se
    le da una excepción, la lanza."""

    def __init__(self, solicitud=None, verificacion=None, descarga=None):
        self.llamadas = []
        self._solicitud = solicitud
        self._verificacion = verificacion
        self._descarga = descarga

    def recover_comprobante_received_request(self, **argumentos):
        self.llamadas.append(("solicitar", argumentos))
        return _contestar(self._solicitud)

    def recover_comprobante_status(self, id_solicitud):
        self.llamadas.append(("verificar", id_solicitud))
        return _contestar(self._verificacion)

    def recover_comprobante_download(self, id_paquete):
        self.llamadas.append(("descargar", id_paquete))
        return _contestar(self._descarga)


def _contestar(respuesta):
    if isinstance(respuesta, Exception):
        raise respuesta
    return respuesta


def _abrir(cliente):
    abiertos = []

    def abrir_cliente(efirma):
        abiertos.append(efirma)
        return cliente

    return SatDescargaMasiva(abrir_cliente=abrir_cliente), abiertos


def _sesion(**respuestas):
    return _abrir(ClienteGrabado(**respuestas))[0].abrir("CIM150311QX2", EFIRMA)


def test_pide_los_recibidos_vigentes_en_xml_de_la_ventana_para_el_rfc_de_la_empresa():
    cliente = ClienteGrabado(
        solicitud={
            "IdSolicitud": "4e9b7c2a-1d",
            "CodEstatus": "5000",
            "Mensaje": "Solicitud Aceptada",
        }
    )
    sat, abiertos = _abrir(cliente)

    id_solicitud = sat.abrir("CIM150311QX2", EFIRMA).solicitar_recibidos(
        datetime(2026, 11, 5), datetime(2026, 11, 11)
    )

    assert id_solicitud == "4e9b7c2a-1d"
    assert abiertos == [EFIRMA]
    assert cliente.llamadas == [
        (
            "solicitar",
            {
                "fecha_inicial": datetime(2026, 11, 5),
                "fecha_final": datetime(2026, 11, 11),
                "rfc_receptor": "CIM150311QX2",
                "tipo_solicitud": "CFDI",  # el XML, no los metadatos
                "estado_comprobante": "Vigente",  # el SAT solo da el XML de las vigentes
            },
        )
    ]


def test_una_solicitud_aceptada_o_en_proceso_no_esta_terminada():
    for estado in (1, 2):
        sesion = _sesion(
            verificacion={
                "EstadoSolicitud": estado,
                "CodEstatus": "5000",
                "CodigoEstadoSolicitud": "5000",
                "IdsPaquetes": [],
            }
        )

        assert sesion.verificar("4e9b7c2a-1d") == Verificacion(terminada=False)


def test_una_solicitud_terminada_trae_sus_paquetes_y_cada_paquete_su_zip():
    zip_ = b"PK\x03\x04 el zip del paquete"
    cliente = ClienteGrabado(
        verificacion={
            "EstadoSolicitud": 3,
            "CodEstatus": "5000",
            "CodigoEstadoSolicitud": "5000",
            "NumeroCFDIs": 3,
            "IdsPaquetes": ["4E9B7C2A-1D_01", "4E9B7C2A-1D_02"],
        },
        descarga=({"CodEstatus": "5000", "Mensaje": "OK"}, base64.b64encode(zip_).decode()),
    )
    sesion = _abrir(cliente)[0].abrir("CIM150311QX2", EFIRMA)

    assert sesion.verificar("4e9b7c2a-1d") == Verificacion(
        terminada=True, paquetes=("4E9B7C2A-1D_01", "4E9B7C2A-1D_02")
    )
    assert sesion.descargar("4E9B7C2A-1D_02") == zip_
    assert cliente.llamadas[-1] == ("descargar", "4E9B7C2A-1D_02")


@pytest.mark.parametrize("estado", [3, 5])  # terminada o rechazada: el SAT usa las dos
def test_sin_informacion_en_la_ventana_es_una_solicitud_terminada_sin_paquetes(estado):
    sesion = _sesion(
        verificacion={
            "EstadoSolicitud": estado,
            "CodEstatus": "5000",
            "CodigoEstadoSolicitud": "5004",
            "NumeroCFDIs": 0,
            "Mensaje": "No se encontró la información",
            "IdsPaquetes": [],
        }
    )

    assert sesion.verificar("4e9b7c2a-1d") == Verificacion(terminada=True, paquetes=())


@pytest.mark.parametrize(
    ("estado", "codigo", "mensaje", "motivo"),
    [
        (4, "404", "Error no Controlado", "Error: 404 Error no Controlado"),
        (5, "5003", "Tope máximo", "Rechazada: 5003 Tope máximo"),
        (6, "5000", "Solicitud vencida", "Vencida: 5000 Solicitud vencida"),
    ],
)
def test_una_solicitud_con_error_rechazada_o_vencida_ya_no_se_recoge(
    estado, codigo, mensaje, motivo
):
    sesion = _sesion(
        verificacion={
            "EstadoSolicitud": estado,
            "CodEstatus": "5000",
            "CodigoEstadoSolicitud": codigo,
            "NumeroCFDIs": 0,
            "Mensaje": mensaje,
            "IdsPaquetes": [],
        }
    )

    with pytest.raises(SolicitudPerdida) as perdida:
        sesion.verificar("4e9b7c2a-1d")
    assert str(perdida.value) == motivo


def _contesta(operacion, codigo, mensaje):
    """Una sesión cuyo SAT contesta ese código a esa operación, y la llamada que la hace."""
    respuesta = {"CodEstatus": codigo, "Mensaje": mensaje, "EstadoSolicitud": 0, "IdsPaquetes": []}
    if operacion == "solicitar":
        sesion = _sesion(solicitud=respuesta)
        return lambda: sesion.solicitar_recibidos(datetime(2026, 11, 5), datetime(2026, 11, 11))
    if operacion == "verificar":
        sesion = _sesion(verificacion=respuesta)
        return lambda: sesion.verificar("4e9b7c2a-1d")
    sesion = _sesion(descarga=(respuesta, None))
    return lambda: sesion.descargar("4E9B7C2A-1D_01")


@pytest.mark.parametrize(
    ("operacion", "codigo", "mensaje", "falla"),
    [
        ("solicitar", "304", "Certificado Revocado o Caduco", EfirmaInservible),
        ("verificar", "305", "Certificado Inválido", EfirmaInservible),
        ("solicitar", "404", "Error no Controlado", SatSinRespuesta),
        ("descargar", "5006", "Error interno en el proceso", SatSinRespuesta),
        ("verificar", "5004", "No se encontró la solicitud", SolicitudPerdida),
        ("descargar", "5007", "No existe el paquete solicitado", SolicitudPerdida),
        ("descargar", "5008", "Máximo de descargas permitidas", SolicitudPerdida),
    ],
)
def test_lo_que_contesta_el_sat_dice_que_clase_de_falla_es(operacion, codigo, mensaje, falla):
    with pytest.raises(falla) as error:
        _contesta(operacion, codigo, mensaje)()
    assert str(error.value) == f"{codigo} {mensaje}"


def test_otra_cosa_que_el_sat_no_acepta_es_una_falla_sin_mas_con_su_codigo_y_su_mensaje():
    llamada = _contesta("solicitar", "5002", "Se agotó las solicitudes de por vida")

    with pytest.raises(FallaDelSat) as error:
        llamada()
    assert type(error.value) is FallaDelSat  # ni de conexión, ni de la e.firma, ni perdida
    assert str(error.value) == (
        "El SAT no aceptó la solicitud: 5002 Se agotó las solicitudes de por vida."
    )


def _respuesta_http(estado: int) -> requests.Response:
    respuesta = requests.Response()
    respuesta.status_code = estado
    return respuesta


@pytest.mark.parametrize(
    ("error", "motivo"),
    [
        (requests.ConnectionError("Max retries exceeded"), "sin conexión: ConnectionError"),
        (requests.Timeout("Read timed out"), "sin conexión: Timeout"),
        (ResponseError(_respuesta_http(503)), "error 503 del servicio"),
    ],
)
def test_sin_conexion_o_con_un_error_http_el_sat_no_contesto(error, motivo):
    sesion = _sesion(solicitud=error, verificacion=error, descarga=error)

    for llamada in (
        lambda: sesion.solicitar_recibidos(datetime(2026, 11, 5), datetime(2026, 11, 11)),
        lambda: sesion.verificar("4e9b7c2a-1d"),
        lambda: sesion.descargar("4E9B7C2A-1D_01"),
    ):
        with pytest.raises(SatSinRespuesta) as falla:
            llamada()
        assert str(falla.value) == motivo


class ClienteQueNoRegresa:
    """Un `satcfdi.pacs.sat.SAT` cuyo SAT aceptó la conexión y no contesta: cada llamada espera
    hasta que la prueba termina o, si nada la corta, 3 segundos (la prueba falla en vez de
    colgarse) y contesta vacío, que no es éxito."""

    def __init__(self):
        self.llamadas = []
        self.soltar = threading.Event()

    def _esperar(self, operacion):
        self.llamadas.append(operacion)
        self.soltar.wait(timeout=3)

    def recover_comprobante_received_request(self, **argumentos):
        self._esperar("solicitar")
        return {}

    def recover_comprobante_status(self, id_solicitud):
        self._esperar("verificar")
        return {}

    def recover_comprobante_download(self, id_paquete):
        self._esperar("descargar")
        return {}, ""


@pytest.fixture
def no_regresa(monkeypatch):
    monkeypatch.setattr(servicios, "ESPERA_DEL_SAT", 0.05)  # en segundos
    monkeypatch.setattr(servicios, "ESPERA_DE_LA_DESCARGA", 0.1)
    cliente = ClienteQueNoRegresa()
    yield cliente
    cliente.soltar.set()


def test_si_el_sat_no_contesta_a_tiempo_el_sat_no_contesto(no_regresa):
    sesion = _abrir(no_regresa)[0].abrir("CIM150311QX2", EFIRMA)

    for llamada, tope in (
        (lambda: sesion.solicitar_recibidos(datetime(2026, 11, 5), datetime(2026, 11, 11)), 0.05),
        (lambda: sesion.verificar("4e9b7c2a-1d"), 0.05),
        (lambda: sesion.descargar("4E9B7C2A-1D_01"), 0.1),  # la descarga, con el suyo
    ):
        with pytest.raises(SatSinRespuesta) as falla:
            llamada()
        assert str(falla.value) == f"no contestó en {tope} segundos"
    assert no_regresa.llamadas == ["solicitar", "verificar", "descargar"]


class ClienteQueTarda:
    """Un `satcfdi.pacs.sat.SAT` que contesta la verificación y la descarga en 0.2 segundos."""

    ZIP = b"PK\x03\x04 el zip del paquete"

    def recover_comprobante_status(self, id_solicitud):
        time.sleep(0.2)
        return {"EstadoSolicitud": 2, "CodEstatus": "5000", "IdsPaquetes": []}

    def recover_comprobante_download(self, id_paquete):
        time.sleep(0.2)
        return {"CodEstatus": "5000", "Mensaje": "OK"}, base64.b64encode(self.ZIP).decode()


def test_la_descarga_de_un_paquete_tiene_su_propio_tope(monkeypatch):
    monkeypatch.setattr(servicios, "ESPERA_DEL_SAT", 0.05)
    monkeypatch.setattr(servicios, "ESPERA_DE_LA_DESCARGA", 1)
    sesion = _abrir(ClienteQueTarda())[0].abrir("CIM150311QX2", EFIRMA)

    assert sesion.descargar("4E9B7C2A-1D_01") == ClienteQueTarda.ZIP
    # Control: con el mismo cliente, la verificación tiene el tope de las demás llamadas.
    with pytest.raises(SatSinRespuesta) as falla:
        sesion.verificar("4e9b7c2a-1d")
    assert str(falla.value) == "no contestó en 0.05 segundos"


def _una_noche(tmp_path, cliente, pendientes=(), noche=datetime(2026, 11, 10, 2, 17)):
    """Corre una noche de CIMA con ese cliente, con `pendientes` ya en `solicitudes.json`.
    Devuelve el reloj y lo que el aviso guardó de CIMA."""
    reloj = RelojSimulado(noche)
    configuracion = Configuracion(
        carpeta=tmp_path / "trabajo",
        app="https://obra.example.com",
        aviso=tmp_path / "aviso" / "estado.json",
        empresas=(
            Empresa("CIMA", "CIM150311QX2", Path("CIMA.cer"), Path("CIMA.key"), date(2026, 10, 1)),
        ),
    )
    if pendientes:
        configuracion.carpeta.mkdir(parents=True)
        (configuracion.carpeta / "solicitudes.json").write_text(
            json.dumps({"CIMA": {"pendientes": list(pendientes)}}), encoding="utf-8"
        )

    corrida.correr(
        configuracion,
        sat=_abrir(cliente)[0],
        credenciales=CredencialesDePrueba({"CIMA": "clave-de-cima-7Hq2"}),
        app=AppSimulada(),
        reloj=reloj,
    )

    return reloj, json.loads(configuracion.aviso.read_text(encoding="utf-8"))["empresas"]["CIMA"]


def test_la_solicitud_que_no_regresa_a_tiempo_no_se_reintenta_esa_noche_y_cuenta_como_falla(
    tmp_path, no_regresa
):
    """Decisión del 10 nov 2026: el SAT pudo registrarla, y pedirla otra vez con los mismos
    parámetros gasta del límite de solicitudes idénticas. La noche siguiente, con otra ventana,
    vuelve a probar."""
    reloj, cima = _una_noche(tmp_path, no_regresa)

    assert no_regresa.llamadas == ["solicitar"]
    assert reloj.esperas == []
    assert cima["fallas_seguidas"] == 1
    assert cima["mensajes"] == [
        "el SAT no contestó la solicitud a tiempo (no contestó en 0.05 segundos); no se reintenta "
        "esta noche: pudo registrarla, y pedirla otra vez igual gasta del límite de solicitudes "
        "idénticas. La ventana no avanza."
    ]


PENDIENTE = {
    "id": "4e9b7c2a-1d3f-4a6b-8c9d-0e1f2a3b4c5d",
    "inicio": "2026-11-04T00:00:00",
    "fin": "2026-11-09T00:00:00",
    "repetida": False,
    "guardados": [],
}


def test_la_verificacion_que_no_regresa_a_tiempo_si_se_reintenta(tmp_path, no_regresa):
    """El control: verificar no gasta solicitudes, así que se reintenta al minuto, a los 5 y a los
    15, y la noche cuenta como falla."""
    reloj, cima = _una_noche(tmp_path, no_regresa, [PENDIENTE])

    assert no_regresa.llamadas == ["verificar"] * 4  # la primera y sus 3 reintentos
    assert reloj.esperas == [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
    assert cima["fallas_seguidas"] == 1
    assert cima["mensajes"] == [
        "el SAT no contestó ni tras 3 reintentos (no contestó en 0.05 segundos); la ventana no "
        "avanza."
    ]


UUID = "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"


def _zip_de_una_factura() -> bytes:
    contenido = io.BytesIO()
    with zipfile.ZipFile(contenido, "w") as paquete:
        paquete.writestr(f"{UUID}.xml", cfdi(UUID, "CIM150311QX2"))
    return contenido.getvalue()


class ClienteDeUnPaquete:
    """Un `satcfdi.pacs.sat.SAT` cuya solicitud `PENDIENTE` ya terminó, con un paquete: el XML de
    una factura de CIMA; las que se pidan después siguen en proceso. La descarga contesta el
    paquete, salvo que no regrese (`cuelga`: hasta que la prueba termina o, si nada la corta, 3
    segundos) o lance `falla`."""

    PAQUETE = "4E9B7C2A-1D3F-4A6B-8C9D-0E1F2A3B4C5D_01"  # con la forma de los del SAT

    def __init__(self):
        self.llamadas = []
        self.cuelga = False
        self.falla = None
        self.soltar = threading.Event()

    def recover_comprobante_received_request(self, **argumentos):
        self.llamadas.append("solicitar")
        return {"IdSolicitud": "7d1e0b3f-2a", "CodEstatus": "5000", "Mensaje": "Aceptada"}

    def recover_comprobante_status(self, id_solicitud):
        self.llamadas.append("verificar")
        if id_solicitud != PENDIENTE["id"]:
            return {"EstadoSolicitud": 2, "CodEstatus": "5000", "IdsPaquetes": []}
        return {
            "EstadoSolicitud": 3,
            "CodEstatus": "5000",
            "CodigoEstadoSolicitud": "5000",
            "NumeroCFDIs": 1,
            "IdsPaquetes": [self.PAQUETE],
        }

    def recover_comprobante_download(self, id_paquete):
        self.llamadas.append("descargar")
        if self.cuelga:
            self.soltar.wait(timeout=3)
            return {}, ""
        if self.falla is not None:
            raise self.falla
        zip_ = base64.b64encode(_zip_de_una_factura()).decode()
        return {"CodEstatus": "5000", "Mensaje": "OK"}, zip_


@pytest.fixture
def de_un_paquete(monkeypatch):
    monkeypatch.setattr(servicios, "ESPERA_DEL_SAT", 0.05)  # en segundos
    monkeypatch.setattr(servicios, "ESPERA_DE_LA_DESCARGA", 0.1)
    cliente = ClienteDeUnPaquete()
    yield cliente
    cliente.soltar.set()


def _solicitudes(tmp_path) -> dict:
    return json.loads((tmp_path / "trabajo" / "solicitudes.json").read_text(encoding="utf-8"))


def test_la_descarga_que_no_termina_en_su_tope_no_se_reintenta_y_la_noche_siguiente_si(
    tmp_path, de_un_paquete
):
    """El SAT pudo contarla, y deja bajar cada paquete 2 veces: la empresa se deja hasta la noche
    siguiente, con su solicitud pendiente."""
    de_un_paquete.cuelga = True

    reloj, cima = _una_noche(tmp_path, de_un_paquete, [PENDIENTE])

    assert de_un_paquete.llamadas == ["verificar", "descargar"]
    assert reloj.esperas == []
    assert cima["fallas_seguidas"] == 1
    # El id de un paquete es el de su solicitud más «_01»: al estado para el aviso cruza tachado,
    # como el de la solicitud (ADR 0025).
    assert cima["mensajes"] == [
        "la descarga del paquete [UUID]_01 no terminó en 0.1 segundos, que es el tope del "
        "script y no una falla del SAT; no se reintenta esta noche: el SAT deja bajar cada paquete "
        "2 veces. La ventana no avanza; la corrida siguiente lo intenta otra vez."
    ]
    # Control: el registro, que solo lee la cuenta del script, lo trae entero.
    registro = (tmp_path / "trabajo" / "registro.txt").read_text(encoding="utf-8")
    assert f"CIMA: la descarga del paquete {ClienteDeUnPaquete.PAQUETE} no terminó" in registro
    assert _solicitudes(tmp_path) == {"CIMA": {"pendientes": [PENDIENTE]}}

    de_un_paquete.cuelga = False
    de_un_paquete.llamadas.clear()
    reloj, cima = _una_noche(tmp_path, de_un_paquete, noche=datetime(2026, 11, 11, 2, 17))

    assert de_un_paquete.llamadas[:3] == ["verificar", "descargar", "solicitar"]
    assert (tmp_path / "trabajo" / "archivo" / f"{UUID.upper()}.xml").read_bytes() == cfdi(
        UUID, "CIM150311QX2"
    )
    estado = _solicitudes(tmp_path)["CIMA"]
    assert estado["descargada_hasta"] == "2026-11-09T00:00:00"  # la ventana avanzó
    assert [s["id"] for s in estado["pendientes"]] == ["7d1e0b3f-2a"]  # solo la nueva
    assert (cima["fallas_seguidas"], cima["mensajes"]) == (0, [])


def test_la_descarga_sin_conexion_si_se_reintenta(tmp_path, de_un_paquete):
    """El control: sin conexión, la descarga no llegó al SAT, y se reintenta al minuto, a los 5 y
    a los 15."""
    de_un_paquete.falla = requests.ConnectionError("Max retries exceeded")

    reloj, cima = _una_noche(tmp_path, de_un_paquete, [PENDIENTE])

    assert de_un_paquete.llamadas == ["verificar"] + ["descargar"] * 4
    assert reloj.esperas == [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
    assert cima["mensajes"] == [
        "el SAT no contestó ni tras 3 reintentos (sin conexión: ConnectionError); la ventana no "
        "avanza."
    ]


def test_la_efirma_abre_con_su_contrasena():
    cer, key = _generada(datetime(2030, 5, 12, 18, 0, tzinfo=UTC), "clave-de-cima-7Hq2")
    efirma = Efirma(cer, key, "clave-de-cima-7Hq2", datetime(2030, 5, 12, 12, 0))

    # Control de la prueba siguiente: con `satcfdi` de verdad, que no toca la red al abrir.
    assert SatDescargaMasiva().abrir("CIM150311QX2", efirma) is not None


@pytest.mark.parametrize(
    ("contrasena", "key_de_otra", "motivo"),
    [
        ("clave-de-cima-7Hq3", False, "la contraseña no abre el .key"),
        ("clave-de-cima-7Hq2", True, "el .key no es el del .cer"),
    ],
)
def test_con_la_contrasena_mala_o_el_key_de_otra_la_efirma_no_abre(contrasena, key_de_otra, motivo):
    cer, key = _generada(datetime(2030, 5, 12, 18, 0, tzinfo=UTC), "clave-de-cima-7Hq2")
    if key_de_otra:
        key = _generada(datetime(2031, 2, 3, 18, 0, tzinfo=UTC), "clave-de-cima-7Hq2")[1]
    efirma = Efirma(cer, key, contrasena, datetime(2030, 5, 12, 12, 0))

    with pytest.raises(EfirmaInservible) as error:
        SatDescargaMasiva().abrir("CIM150311QX2", efirma)
    assert str(error.value) == motivo


def _empresa(clave, carpeta):
    return Empresa(
        clave,
        "XAXX010101000",
        carpeta / f"{clave}.cer",
        carpeta / f"{clave}.key",
        date(2026, 10, 1),
    )


def test_la_efirma_sale_de_sus_archivos_y_la_contrasena_del_administrador_de_credenciales(
    tmp_path,
):
    cer_cima, key_cima = _generada(datetime(2030, 5, 12, 18, 0, tzinfo=UTC), "clave-de-cima-7Hq2")
    cer_obra, key_obra = _generada(datetime(2028, 1, 31, 5, 30, tzinfo=UTC), "clave-de-obra-9Zt8")
    (tmp_path / "CIMA.cer").write_bytes(cer_cima)
    (tmp_path / "CIMA.key").write_bytes(key_cima)
    (tmp_path / "OBRA.cer").write_bytes(cer_obra)
    (tmp_path / "OBRA.key").write_bytes(key_obra)
    guardadas = {
        ("control-obra-sat", "efirma CIMA"): "clave-de-cima-7Hq2",
        ("control-obra-sat", "efirma OBRA"): "clave-de-obra-9Zt8",
    }
    credenciales = CredencialesDeWindows(
        leer_contrasena=lambda servicio, usuario: guardadas.get((servicio, usuario))
    )

    obra = credenciales.efirma(_empresa("OBRA", tmp_path))

    assert (obra.cer, obra.key, obra.contrasena) == (cer_obra, key_obra, "clave-de-obra-9Zt8")
    # El vencimiento del .cer, en la hora local de la máquina, como el reloj del script.
    assert obra.vence.tzinfo is None
    assert obra.vence.astimezone(UTC) == datetime(2028, 1, 31, 5, 30, tzinfo=UTC)
    cima = credenciales.efirma(_empresa("CIMA", tmp_path))
    assert cima.contrasena == "clave-de-cima-7Hq2"
    assert cima.vence.astimezone(UTC) == datetime(2030, 5, 12, 18, 0, tzinfo=UTC)


def test_sin_su_contrasena_guardada_la_efirma_no_sirve(tmp_path):
    cer, key = _generada(datetime(2030, 5, 12, 18, 0, tzinfo=UTC), "clave-de-cima-7Hq2")
    (tmp_path / "CIMA.cer").write_bytes(cer)
    (tmp_path / "CIMA.key").write_bytes(key)
    credenciales = CredencialesDeWindows(leer_contrasena=lambda servicio, usuario: None)

    with pytest.raises(EfirmaInservible) as error:
        credenciales.efirma(_empresa("CIMA", tmp_path))
    assert str(error.value) == "falta su contraseña en el Administrador de credenciales"


@pytest.mark.parametrize(
    ("cer", "motivo"),
    [
        (None, "no se lee su .cer"),  # no está el archivo
        (b"cer de CIMA", "su .cer no es un certificado"),
    ],
)
def test_sin_un_cer_que_se_lea_la_efirma_no_sirve(tmp_path, cer, motivo):
    if cer is not None:
        (tmp_path / "CIMA.cer").write_bytes(cer)
    (tmp_path / "CIMA.key").write_bytes(b"key de CIMA")
    credenciales = CredencialesDeWindows(
        leer_contrasena=lambda servicio, usuario: "clave-de-cima-7Hq2"
    )

    with pytest.raises(EfirmaInservible) as error:
        credenciales.efirma(_empresa("CIMA", tmp_path))
    assert str(error.value) == motivo


# La app, por su entrada del script (el contrato de `compras:entrada_del_script`).

TOKEN = "tok-4Qz8Lm2Rv7Xw"
XML_1 = b'<?xml version="1.0"?><cfdi:Comprobante Total="116.00"/>'
XML_2 = b'<?xml version="1.0"?><cfdi:Comprobante Total="48213.57"/>'


def _respuesta(estado: int, cuerpo: bytes = b"") -> requests.Response:
    respuesta = _respuesta_http(estado)
    respuesta._content = cuerpo
    return respuesta


def _json(estado: int, datos) -> requests.Response:
    return _respuesta(estado, json.dumps(datos).encode())


class Red:
    """Lo que `requests.post` haría: anota cada petición, ya armada como iría por la red, y
    contesta lo que se le dé; si se le da una excepción, la lanza."""

    def __init__(self, contesta):
        self.contesta = contesta
        self.peticiones: list[requests.PreparedRequest] = []
        self.opciones: list[dict] = []

    def __call__(self, url, *, headers, files, timeout, allow_redirects):
        self.peticiones.append(
            requests.Request("POST", url, headers=headers, files=files).prepare()
        )
        self.opciones.append({"timeout": timeout, "allow_redirects": allow_redirects})
        if isinstance(self.contesta, Exception):
            raise self.contesta
        return self.contesta


def _app(red, token=TOKEN, direccion="https://obra.example.com/"):
    guardados = {("control-obra-sat", "token de la app"): token}
    return AppPorHttp(
        direccion,
        leer_contrasena=lambda servicio, usuario: guardados.get((servicio, usuario)),
        enviar=red,
    )


def test_envia_los_xml_en_el_campo_xml_con_el_token_y_lee_lo_que_contesta_de_cada_uno():
    red = Red(
        _json(
            200,
            {
                "resultados": [
                    {"archivo": "A1.xml", "que_paso": "nueva", "motivo": "", "uuid": "U1"},
                    {
                        "archivo": "B2.xml",
                        "que_paso": "rechazada",
                        "motivo": "Es un CFDI 3.3: solo se leen los CFDI 4.0.",
                        "codigo": "",
                        "uuid": None,
                    },
                    {
                        "archivo": "C3.xml",
                        "que_paso": "por_reintentar",
                        "motivo": "La firmó una autoridad que la app no conoce.",
                        "codigo": "autoridad_desconocida",
                        "uuid": None,
                    },
                ]
            },
        )
    )

    contestadas = _app(red).subir([("A1.xml", XML_1), ("B2.xml", XML_2), ("C3.xml", XML_2)])

    # El primero llega sin «codigo», como lo contesta una app anterior: es "".
    assert contestadas == [
        Contestada("A1.xml", "nueva"),
        Contestada("B2.xml", "rechazada", "Es un CFDI 3.3: solo se leen los CFDI 4.0."),
        Contestada(
            "C3.xml",
            "por_reintentar",
            "La firmó una autoridad que la app no conoce.",
            "autoridad_desconocida",
        ),
    ]
    [peticion] = red.peticiones
    assert peticion.url == "https://obra.example.com/compras/facturas/script/"
    assert peticion.headers["Authorization"] == f"Bearer {TOKEN}"
    assert peticion.headers["Content-Type"].startswith("multipart/form-data")
    for nombre, contenido in (("A1.xml", XML_1), ("B2.xml", XML_2)):
        assert f'name="xml"; filename="{nombre}"'.encode() in peticion.body
        assert contenido in peticion.body
    # Un 301 (la dirección sin https) no se sigue: el POST llegaría como GET.
    assert red.opciones == [{"timeout": 120, "allow_redirects": False}]


def test_si_la_app_contesta_401_el_token_fue_rechazado():
    red = Red(_json(401, {"error": "Falta el token del script o ya no sirve: no se subió nada."}))

    with pytest.raises(TokenRechazado) as rechazo:
        _app(red).subir([("A1.xml", XML_1)])
    assert str(rechazo.value) == "contestó 401"


def test_sin_token_guardado_no_envia_nada_y_el_token_fue_rechazado():
    red = Red(_json(200, {"resultados": []}))

    with pytest.raises(TokenRechazado) as rechazo:
        _app(red, token=None).subir([("A1.xml", XML_1)])
    assert str(rechazo.value) == "falta en el Administrador de credenciales"
    assert red.peticiones == []


@pytest.mark.parametrize(
    ("contesta", "motivo"),
    [
        (requests.ConnectionError("Max retries exceeded"), "sin conexión: ConnectionError"),
        (requests.Timeout("Read timed out"), "sin conexión: Timeout"),
        (
            _json(400, {"error": "Una subida lleva a lo más 20 comprobantes y esta trae 21."}),
            "contestó 400: Una subida lleva a lo más 20 comprobantes y esta trae 21.",
        ),
        (_respuesta(502, b"<html>Bad Gateway</html>"), "contestó 502"),
        (
            _respuesta(301),
            "contestó 301: la dirección de la app en la configuración debe empezar con https://",
        ),
        (_respuesta(200, b"<html>Iniciar sesi\xc3\xb3n</html>"), "contestó 200 sin resultados"),
        (_json(200, {"error": "otra cosa"}), "contestó 200 sin resultados"),
    ],
    ids=["sin conexión", "tardó", "400", "502", "301", "200 en HTML", "200 sin resultados"],
)
def test_sin_conexion_o_con_otra_cosa_que_los_resultados_la_app_no_respondio(contesta, motivo):
    with pytest.raises(AppSinRespuesta) as falla:
        _app(Red(contesta)).subir([("A1.xml", XML_1)])
    assert str(falla.value) == motivo


@pytest.mark.parametrize(
    "direccion", ["http://obra.example.com", "obra.example.com", "HTTP://obra.example.com/"]
)
def test_sin_https_en_la_direccion_no_manda_el_token(direccion):
    red = Red(_json(200, {"resultados": []}))
    app = _app(red, direccion=direccion)

    for intento in (lambda: app.subir([("A1.xml", XML_1)]), app.probar):
        with pytest.raises(AppSinRespuesta) as falla:
            intento()
        assert str(falla.value) == (
            "la dirección de la app en la configuración debe empezar con https://: sin cifrar no "
            "se le manda el token"
        )
    assert red.peticiones == []
    # Control: con https, la misma red sí recibe el envío.
    _app(red, direccion="HTTPS://obra.example.com").subir([("A1.xml", XML_1)])
    assert len(red.peticiones) == 1


# La pregunta con que empieza cada subida, y con la que «revisar la instalación» prueba la app sin
# subir nada: un envío sin archivos, que la entrada contesta con 400 si acepta el token, con los RFC
# de sus empresas, los pares permitidos y los UUID que guarda, y con 401 si no
# (`compras/tests/test_la_pregunta_del_script.py`).

SIN_ARCHIVOS = _json(
    400,
    {
        "error": "Elige al menos un XML o un ZIP.",
        "empresas": ["CIM150311QX2", "OBR180922LM7"],
        "pares": [["CIM150311QX2", "ROGM750312K45"], ["OBR180922LM7", "AMA0907223T8"]],
        "uuids": ["0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40", "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"],
    },
)
# Lo que contesta una app anterior a la regla (ADR 0033): solo las empresas.
DE_UNA_APP_ANTERIOR = {
    "error": "Elige al menos un XML o un ZIP.",
    "empresas": ["CIM150311QX2", "OBR180922LM7"],
}


def test_dice_si_el_token_esta_guardado():
    assert _app(Red(SIN_ARCHIVOS)).tiene_token()
    assert not _app(Red(SIN_ARCHIVOS), token=None).tiene_token()
    assert not _app(Red(SIN_ARCHIVOS), token="").tiene_token()


def test_pregunta_con_un_envio_sin_archivos_y_con_el_token_y_lee_empresas_pares_y_uuids():
    red = Red(SIN_ARCHIVOS)

    # La app contestó que no hay archivos: aceptó el token. Y dijo qué empresas tiene, qué pares
    # puede subir el script y qué comprobantes guarda.
    assert _app(red).probar() == LoQueContesta(
        empresas=frozenset({"CIM150311QX2", "OBR180922LM7"}),
        pares=frozenset({("CIM150311QX2", "ROGM750312K45"), ("OBR180922LM7", "AMA0907223T8")}),
        uuids=frozenset(
            {"0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40", "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"}
        ),
    )

    [peticion] = red.peticiones
    assert peticion.url == "https://obra.example.com/compras/facturas/script/"
    assert peticion.headers["Authorization"] == f"Bearer {TOKEN}"
    assert not peticion.body
    assert red.opciones == [{"timeout": 120, "allow_redirects": False}]


def test_si_la_app_contesta_401_a_la_prueba_no_acepta_el_token():
    red = Red(_json(401, {"error": "Falta el token del script o ya no sirve: no se subió nada."}))

    with pytest.raises(TokenRechazado) as rechazo:
        _app(red).probar()
    assert str(rechazo.value) == "contestó 401"


def test_sin_token_guardado_la_prueba_va_sin_token_para_saber_si_la_app_responde():
    red = Red(_json(401, {"error": "Falta el token del script o ya no sirve: no se subió nada."}))

    with pytest.raises(TokenRechazado) as rechazo:
        _app(red, token=None).probar()
    assert str(rechazo.value) == "falta en el Administrador de credenciales"
    [peticion] = red.peticiones
    assert "Authorization" not in peticion.headers


@pytest.mark.parametrize(
    ("contesta", "motivo"),
    [
        (requests.ConnectionError("Max retries exceeded"), "sin conexión: ConnectionError"),
        (
            _respuesta(301),
            "contestó 301: la dirección de la app en la configuración debe empezar con https://",
        ),
        (_respuesta(400, b"<html>Bad Request</html>"), "contestó 400"),
        (
            _json(400, {"error": "Elige al menos un XML o un ZIP."}),
            "contestó 400 sin las empresas de la app",
        ),
        (_json(400, DE_UNA_APP_ANTERIOR), "contestó 400 sin los pares permitidos"),
        (
            _json(400, {**DE_UNA_APP_ANTERIOR, "pares": [["CIM150311QX2", "ROGM750312K45"]]}),
            "contestó 400 sin los pares permitidos",
        ),
        (
            _json(400, {**DE_UNA_APP_ANTERIOR, "uuids": [], "pares": [["CIM150311QX2"]]}),
            "contestó 400 sin los pares permitidos",
        ),
        (_respuesta(502, b"<html>Bad Gateway</html>"), "contestó 502"),
        (_json(200, {"resultados": []}), "contestó 200"),
    ],
    ids=[
        "sin conexión",
        "301",
        "400 en HTML",
        "400 sin empresas",
        "400 sin pares ni uuids",
        "400 sin uuids",
        "400 con un par incompleto",
        "502",
        "200",
    ],
)
def test_si_la_prueba_no_recibe_el_400_de_la_entrada_la_app_no_respondio(contesta, motivo):
    with pytest.raises(AppSinRespuesta) as falla:
        _app(Red(contesta)).probar()
    assert str(falla.value) == motivo


@pytest.mark.parametrize(
    "contesta",
    [DE_UNA_APP_ANTERIOR, {**DE_UNA_APP_ANTERIOR, "pares": [["CIM150311QX2", "ROGM750312K45"]]}],
    ids=["sin pares", "sin uuids"],
)
def test_con_una_app_que_no_contesta_los_pares_la_subida_no_envia_nada_y_es_la_falla_de_la_noche(
    tmp_path, contesta
):
    """No se toma como «nada permitido» ni como «todo permitido»: sin los pares no se sabe qué
    está en resguardo."""
    archivo = tmp_path / "archivo"
    archivo.mkdir()
    (archivo / "A1.xml").write_bytes(cfdi("5f3c9a1e-7b2d-4c8e-9a41-000000000001", "CIM150311QX2"))
    configuracion = Configuracion(
        carpeta=tmp_path,
        app="https://obra.example.com",
        aviso=tmp_path / "aviso.json",
        empresas=(_empresa("CIMA", tmp_path),),
    )
    red = Red(_json(400, contesta))
    registro = Registro(tmp_path / "registro.txt", RelojSimulado(datetime(2026, 11, 10, 2, 17)))

    entrega = subida.subir(configuracion, app=_app(red), registro=registro)

    [pregunta] = red.peticiones  # y ningún envío con archivos
    assert not pregunta.body
    assert entrega.fallas == [
        "la app no respondió (contestó 400 sin los pares permitidos); la corrida siguiente lo "
        "reintenta."
    ]
    assert (entrega.entregadas, entrega.por_subir, entrega.por_reintentar) == ({}, {}, {})
