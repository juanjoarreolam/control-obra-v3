"""Las implementaciones de verdad de lo que el núcleo recibe por interfaces: el servicio de
descarga masiva del SAT (con `satcfdi`), la e.firma de cada empresa (sus archivos y su contraseña
en el Administrador de credenciales de Windows), la entrada del script de la app (con el token del
mismo Administrador) y el reloj de la máquina. El cuadro de mensaje de Windows está en `sat.aviso`,
que «recordar» importa sin lo demás.

Lo que el SAT contesta se traduce a la falla que el núcleo sabe atender: la conexión o un error
del servicio (`SatSinRespuesta`; la llamada que no regresa a tiempo, `SatNoContestoATiempo`), la
e.firma (`EfirmaInservible`), la solicitud o el paquete que ya no se recogen (`SolicitudPerdida`)
y lo demás (`FallaDelSat`). Lo que la app contesta, a
`AppSinRespuesta` o `TokenRechazado`.

`satcfdi`, `keyring` y `requests` se importan al usarse: son del grupo `sat`, que el despliegue
omite.
"""

import base64
import queue
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from sat import configuracion
from sat.configuracion import Empresa
from sat.descarga import (
    Efirma,
    EfirmaInservible,
    FallaDelSat,
    SatNoContestoATiempo,
    SatSinRespuesta,
    SolicitudPerdida,
    Verificacion,
)
from sat.subida import AppSinRespuesta, Contestada, LoQueContesta, TokenRechazado

# Donde la instalación guarda, en el Administrador de credenciales de la cuenta del script, la
# contraseña de la e.firma de cada empresa (servicio `CREDENCIALES`, usuario `efirma <clave>`) y
# el token de la app (usuario `TOKEN`).
CREDENCIALES = "control-obra-sat"
TOKEN = "token de la app"

ENTRADA = "/compras/facturas/script/"  # la entrada del script, en la dirección de la app
# Lo que se espera a que la app conteste un envío, en segundos: la app consulta en el SAT el
# estatus de cada factura (a lo más 25 s), así que uno de 20 contesta mucho antes.
ESPERA = 120
# Lo que se espera a que el SAT conteste una llamada, en segundos. `satcfdi` no le pone tope a
# `requests`: sin él, una llamada que no regresa colgaría la corrida hasta que Windows la mata, sin
# subir nada ni dejar el estado para el aviso. Con los reintentos de `sat.descarga`, a una empresa
# cuyo SAT no contesta se la deja en media hora; una solicitud que no regresa no se reintenta.
ESPERA_DEL_SAT = 120
# La descarga de un paquete tiene su propio tope, sobre el mismo reloj: la biblioteca no regresa
# hasta tener el paquete entero, y nadie ha medido cuánto tarda uno. La que no termina en él no se
# reintenta esa noche: el SAT pudo contarla, y deja bajar cada paquete 2 veces. Es un dato a
# confirmar al instalar (#465): el registro de la corrida anota cuánto tardó cada paquete.
ESPERA_DE_LA_DESCARGA = 900

# CodEstatus de las respuestas del servicio.
_EXITO = "5000"
_EFIRMA_INSERVIBLE = {"304", "305"}  # Certificado Revocado o Caduco; Certificado Inválido
_ERROR_DEL_SERVICIO = {"404", "5006"}  # Error no Controlado; Error interno en el proceso
# No se encontró la solicitud o la información; no existe el paquete (vive 72 horas); el paquete
# ya se descargó las veces que se puede.
_PERDIDA = {"5004", "5007", "5008"}

# EstadoSolicitud de la verificación.
_ACEPTADA, _EN_PROCESO, _TERMINADA = 1, 2, 3
_YA_NO_SE_RECOGE = {4: "Error", 5: "Rechazada", 6: "Vencida"}
# CodigoEstadoSolicitud de una solicitud cuya ventana no tiene facturas («sin información»); el
# SAT la da como terminada o como rechazada.
_SIN_INFORMACION = "5004"


def _cliente_satcfdi(efirma: Efirma):
    from satcfdi.exceptions import CFDIError
    from satcfdi.models import Signer
    from satcfdi.pacs.sat import SAT

    try:
        firmante = Signer.load(certificate=efirma.cer, key=efirma.key, password=efirma.contrasena)
    except CFDIError as error:
        raise EfirmaInservible("el .key no es el del .cer") from error
    except (ValueError, TypeError) as error:
        raise EfirmaInservible("la contraseña no abre el .key") from error
    return SAT(signer=firmante)


class SatDescargaMasiva:
    """El servicio web de descarga masiva del SAT, con el cliente de `satcfdi`."""

    def __init__(self, abrir_cliente: Callable[[Efirma], object] = _cliente_satcfdi):
        self._abrir_cliente = abrir_cliente

    def abrir(self, rfc: str, efirma: Efirma) -> "_Sesion":
        return _Sesion(self._abrir_cliente(efirma), rfc)


class _Sesion:
    def __init__(self, cliente, rfc: str):
        self._cliente = cliente
        self._rfc = rfc

    def solicitar_recibidos(self, inicio: datetime, fin: datetime) -> str:
        respuesta = _llamar(
            ESPERA_DEL_SAT,
            self._cliente.recover_comprobante_received_request,
            fecha_inicial=inicio,
            fecha_final=fin,
            rfc_receptor=self._rfc,
            tipo_solicitud="CFDI",  # el XML; «Metadata» serían solo los metadatos
            estado_comprobante="Vigente",  # el receptor solo baja el XML de las vigentes
        )
        _exigir_exito("la solicitud", respuesta)
        return respuesta["IdSolicitud"]

    def verificar(self, id_solicitud: str) -> Verificacion:
        respuesta = _llamar(ESPERA_DEL_SAT, self._cliente.recover_comprobante_status, id_solicitud)
        _exigir_exito(f"la verificación de {id_solicitud}", respuesta)
        estado = respuesta["EstadoSolicitud"]
        codigo = respuesta.get("CodigoEstadoSolicitud")
        if codigo == _SIN_INFORMACION:
            return Verificacion(terminada=True)
        if estado in (_ACEPTADA, _EN_PROCESO):
            return Verificacion(terminada=False)
        if estado == _TERMINADA:
            return Verificacion(terminada=True, paquetes=tuple(respuesta["IdsPaquetes"]))
        mensaje = f"{codigo} {respuesta.get('Mensaje', 'sin mensaje')}"
        if estado in _YA_NO_SE_RECOGE:
            raise SolicitudPerdida(f"{_YA_NO_SE_RECOGE[estado]}: {mensaje}")
        raise FallaDelSat(
            f"La solicitud {id_solicitud} quedó en el estado {estado} del SAT: {mensaje}."
        )

    def descargar(self, id_paquete: str) -> bytes:
        respuesta, paquete = _llamar(
            ESPERA_DE_LA_DESCARGA, self._cliente.recover_comprobante_download, id_paquete
        )
        _exigir_exito(f"la descarga de {id_paquete}", respuesta)
        return base64.b64decode(paquete)


def _llamar(tope, llamada, *argumentos, **opciones):
    """Llama al cliente; si el SAT no contesta, no lo hace en `tope` segundos o contesta con un
    error de HTTP, es `SatSinRespuesta`. Las excepciones de `requests` son `OSError`."""
    from satcfdi.exceptions import ResponseError

    try:
        return _a_tiempo(tope, llamada, *argumentos, **opciones)
    except OSError as error:
        raise SatSinRespuesta(f"sin conexión: {type(error).__name__}") from error
    except ResponseError as error:
        estado = getattr(error.response, "status_code", None)
        raise SatSinRespuesta(f"error {estado} del servicio") from error


def _a_tiempo(tope, llamada, *argumentos, **opciones):
    """Lo que la llamada regresa, o lanza, si termina en `tope` segundos; si no,
    `SatNoContestoATiempo`. Corre en un hilo aparte porque `satcfdi` no deja ponerle tope a
    `requests`: si no regresa, el hilo se abandona, y no detiene la salida del script."""
    salida = queue.SimpleQueue()

    def llamar():
        try:
            salida.put((llamada(*argumentos, **opciones), None))
        except Exception as error:
            salida.put((None, error))

    threading.Thread(target=llamar, daemon=True).start()
    try:
        regreso, error = salida.get(timeout=tope)
    except queue.Empty:
        raise SatNoContestoATiempo(tope) from None
    if error is not None:
        raise error
    return regreso


def _exigir_exito(que: str, respuesta: dict) -> None:
    codigo = respuesta.get("CodEstatus")
    if codigo == _EXITO:
        return
    contesta = f"{codigo} {respuesta.get('Mensaje', 'sin mensaje')}"
    if codigo in _EFIRMA_INSERVIBLE:
        raise EfirmaInservible(contesta)
    if codigo in _ERROR_DEL_SERVICIO:
        raise SatSinRespuesta(contesta)
    if codigo in _PERDIDA:
        raise SolicitudPerdida(contesta)
    raise FallaDelSat(f"El SAT no aceptó {que}: {contesta}.")


def _contrasena_de_windows(servicio: str, usuario: str) -> str | None:
    import keyring

    return keyring.get_password(servicio, usuario)


class CredencialesDeWindows:
    """La e.firma de cada empresa: el `.cer` y el `.key` de la configuración, y su contraseña
    del Administrador de credenciales de la cuenta del script. Lo que falte o no se lea es
    `EfirmaInservible`; los mensajes no nombran archivos, que pueden llevar el RFC."""

    def __init__(self, leer_contrasena: Callable[[str, str], str | None] = _contrasena_de_windows):
        self._leer_contrasena = leer_contrasena

    def efirma(self, empresa: Empresa) -> Efirma:
        contrasena = self._leer_contrasena(CREDENCIALES, f"efirma {empresa.clave}")
        if contrasena is None:
            raise EfirmaInservible("falta su contraseña en el Administrador de credenciales")
        cer = _leer(empresa.cer, ".cer")
        return Efirma(cer, _leer(empresa.key, ".key"), contrasena, _vencimiento(cer))


def _leer(archivo, cual: str) -> bytes:
    try:
        return archivo.read_bytes()
    except OSError as error:
        raise EfirmaInservible(f"no se lee su {cual}") from error


def _vencimiento(cer: bytes) -> datetime:
    """El fin de la vigencia del certificado, en la hora local de la máquina, sin zona."""
    from OpenSSL.crypto import Error  # lo que `satcfdi` deja pasar de pyOpenSSL
    from satcfdi.models import Certificate

    try:
        certificado = Certificate.load_certificate(cer).certificate.to_cryptography()
    except Error as error:
        raise EfirmaInservible("su .cer no es un certificado") from error
    return certificado.not_valid_after_utc.astimezone().replace(tzinfo=None)


def _post(url, **opciones):
    import requests

    return requests.post(url, **opciones)


class AppPorHttp:
    """La entrada del script de la app (`POST /compras/facturas/script/`): los XML en el campo
    repetible `xml` y el token de la cuenta del script en la cabecera `Authorization: Bearer`.

    Un 401 es `TokenRechazado`, igual que no tener token guardado; no tener conexión, tardar más
    de `ESPERA` segundos o contestar otra cosa que los resultados es `AppSinRespuesta`. Las
    excepciones de `requests` son `OSError`. A una dirección sin https:// no le manda nada, ni el
    token (`configuracion.por_https`): también es `AppSinRespuesta`.

    La pregunta con que empieza cada subida, y con la que «revisar la instalación» la prueba sin
    subir nada (`probar`), es un envío sin archivos: la entrada lo contesta con 400 si acepta el
    token, con los RFC de sus empresas, los pares permitidos y los UUID que guarda, sin guardar
    nada."""

    def __init__(
        self,
        direccion: str,
        *,
        leer_contrasena: Callable[[str, str], str | None] = _contrasena_de_windows,
        enviar: Callable = _post,
    ):
        self._por_https = configuracion.por_https(direccion)
        self._url = direccion.rstrip("/") + ENTRADA
        self._leer_contrasena = leer_contrasena
        self._enviar = enviar

    def tiene_token(self) -> bool:
        return bool(self._leer_contrasena(CREDENCIALES, TOKEN))

    def probar(self) -> LoQueContesta:
        """Un envío sin archivos, con el token si lo hay; sin token, para saber si la app
        responde. Lo que viene en el 400 de un envío sin archivos: los RFC de las empresas de la
        app, los pares (RFC de la empresa, RFC del proveedor) que el script puede subir y los UUID
        que la app guarda. `TokenRechazado` si la app contesta 401; `AppSinRespuesta` si no
        contesta ese 400, o si le faltan los pares o los UUID (una app anterior al ADR 0033): sin
        ellos no se sabe qué subir."""
        token = self._leer_contrasena(CREDENCIALES, TOKEN)
        try:
            respuesta = self._a_la_entrada(token, [])
        except TokenRechazado:
            if token:
                raise
            raise TokenRechazado("falta en el Administrador de credenciales") from None
        if respuesta.status_code != 400 or not _error_de(respuesta):
            raise AppSinRespuesta(f"contestó {respuesta.status_code}")
        datos = _json_de(respuesta)
        empresas = datos.get("empresas")
        if not isinstance(empresas, list):
            raise AppSinRespuesta("contestó 400 sin las empresas de la app")
        pares, uuids = datos.get("pares"), datos.get("uuids")
        if not (
            _textos(uuids)
            and isinstance(pares, list)
            and all(_textos(par) and len(par) == 2 for par in pares)
        ):
            raise AppSinRespuesta("contestó 400 sin los pares permitidos")
        return LoQueContesta(
            empresas=frozenset(empresas),
            pares=frozenset((empresa, proveedor) for empresa, proveedor in pares),
            uuids=frozenset(uuids),
        )

    def subir(self, archivos: list[tuple[str, bytes]]) -> list[Contestada]:
        token = self._leer_contrasena(CREDENCIALES, TOKEN)
        if not token:
            raise TokenRechazado("falta en el Administrador de credenciales")
        respuesta = self._a_la_entrada(
            token, [("xml", (nombre, xml, "application/xml")) for nombre, xml in archivos]
        )
        estado = respuesta.status_code
        if estado != 200:
            error = _error_de(respuesta)
            raise AppSinRespuesta(f"contestó {estado}: {error}" if error else f"contestó {estado}")
        try:
            return [
                Contestada(
                    r["archivo"], r["que_paso"], r.get("motivo") or "", r.get("codigo") or ""
                )
                for r in _json_de(respuesta)["resultados"]
            ]
        except (TypeError, KeyError) as error:
            raise AppSinRespuesta("contestó 200 sin resultados") from error

    def _a_la_entrada(self, token: str | None, archivos: list):
        """Lo que la entrada contesta a un envío; sin token, sin la cabecera. Un 401 es
        `TokenRechazado`; no tener conexión o una redirección, `AppSinRespuesta`, y una dirección
        sin https también, sin mandar nada."""
        if not self._por_https:
            raise AppSinRespuesta(
                "la dirección de la app en la configuración debe empezar con https://: sin "
                "cifrar no se le manda el token"
            )
        try:
            respuesta = self._enviar(
                self._url,
                headers={"Authorization": f"Bearer {token}"} if token else {},
                files=archivos,
                timeout=ESPERA,
                allow_redirects=False,  # un POST redirigido llegaría como GET
            )
        except OSError as error:
            raise AppSinRespuesta(f"sin conexión: {type(error).__name__}") from error
        estado = respuesta.status_code
        if estado == 401:
            raise TokenRechazado("contestó 401")
        if 300 <= estado < 400:
            raise AppSinRespuesta(
                f"contestó {estado}: la dirección de la app en la configuración debe empezar "
                "con https://"
            )
        return respuesta


def _json_de(respuesta):
    try:
        return respuesta.json()
    except ValueError:
        return None


def _textos(lista) -> bool:
    """¿Es una lista de textos?"""
    return isinstance(lista, list) and all(isinstance(uno, str) for uno in lista)


def _error_de(respuesta) -> str | None:
    """El `error` de una respuesta en JSON, si lo trae."""
    datos = _json_de(respuesta)
    return datos.get("error") if isinstance(datos, dict) else None


class RelojDeLaMaquina:
    def ahora(self) -> datetime:
        return datetime.now()

    def esperar(self, tiempo: timedelta) -> None:
        time.sleep(tiempo.total_seconds())
