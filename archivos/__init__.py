"""Fotos y archivos en el bucket (Cloudflare R2), subidos directo desde el navegador.

    subida(prefijo, tipo, tamano, formato=FOTOS) -> Subida  # URL firmada para un PUT y ficha
    confirmar(ficha, prefijo, formato=FOTOS) -> clave       # al guardar; ArchivoRechazado
    url(clave) -> str                            # GET firmado, para <img> o un enlace (1 h)
    leer(clave) -> bytes                         # desde el servidor; ArchivoInexistente
    tamano(clave) -> int                         # en bytes; ArchivoInexistente
    guardar(prefijo, datos, tipo) -> clave       # desde el servidor (un PDF emitido, un XML)
    borrar(clave)                                # solo esa clave; nunca lanza (ver abajo)

El formato dice qué tipos y tamaño se admiten y cómo se llama el archivo en los mensajes:
`FOTOS` (imágenes de hasta 10 MB; el de siempre), `PLANOS` (PDF o PNG de hasta 30 MB) y
`FIRMAS` (PNG o JPEG de hasta 2 MB). Cada quien pide el suyo; así uno no relaja a los demás.

El navegador pide la subida (tipo y tamaño del archivo), hace el PUT a `url` con `cabeceras` y
manda la `ficha` en el formulario. La ficha va firmada por la app: nadie confirma una clave que
la app no le dio, ni una de otro prefijo, ni una que no llegó al bucket. Quien necesita ligar la
ficha a un documento (un pedido, una obra) lo pone en el prefijo; que sirva una sola vez lo
lleva quien guarda la clave.

Si el bucket falla (no responde, rechaza la petición…), cualquier operación salvo `borrar` lanza
`AlmacenamientoNoDisponible`, que es un `ArchivoRechazado` con un mensaje de «intenta de
nuevo»: quien ya atrapa `ArchivoRechazado` muestra el mensaje en vez de un error 500. El
detalle de la falla va a la bitácora. `borrar` es suave: borrar una clave que no existe no hace
nada, y si el bucket falla (o faltan sus variables) anota un aviso y regresa, porque un archivo
que ya nadie lee no debe frenar ni deshacer lo de quien lo borra; queda de más en el bucket.

El bucket necesita CORS para el dominio de la app (PUT y GET con `Content-Type`), y la CSP, su
origen en `img-src` y `connect-src` (`config/settings.py`).

El almacenamiento sale de `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` y
`R2_BUCKET`: R2 en producción y un S3 en Docker en local (README). En pruebas, el doble
`archivos.memoria.EnMemoria` (fixture `archivos_en_memoria`). No es app de Django ni capa de
arquitectura: cualquier app lo usa y él no conoce a ninguna.
"""

import contextlib
import functools
import logging
import secrets
from dataclasses import dataclass, field
from typing import Protocol

from django.conf import settings
from django.core import signing
from django.utils import timezone

MEGA = 1024 * 1024
TAMANO_MAXIMO = 10 * MEGA
EXTENSIONES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
}
VIGENCIA_DE_LA_SUBIDA = 15 * 60  # segundos para hacer el PUT
VIGENCIA_DE_LA_FICHA = 24 * 60 * 60  # para mandar el formulario (la captura puede tardar)
VIGENCIA_DE_LA_DESCARGA = 60 * 60

_SAL = "archivos.subida"

_bitacora = logging.getLogger(__name__)


class ArchivoRechazado(Exception):
    """No se puede subir o confirmar el archivo; el mensaje es para quien lo intentó."""


class AlmacenamientoNoDisponible(ArchivoRechazado):
    """El bucket falló: no es culpa del archivo y vale la pena intentar de nuevo."""


class ArchivoInexistente(ArchivoRechazado):
    """La clave no está en el bucket."""


class Almacenamiento(Protocol):
    """Dónde viven los archivos: R2 (o un S3 local) y, en pruebas, un dict."""

    def url_de_subida(self, clave: str, tipo: str, tamano: int, vigencia: int) -> str: ...
    def url_de_descarga(self, clave: str, vigencia: int) -> str: ...
    def existe(self, clave: str) -> bool: ...
    def leer(self, clave: str) -> bytes: ...  # FileNotFoundError si no está
    def tamano(self, clave: str) -> int: ...  # FileNotFoundError si no está
    def guardar(self, clave: str, datos: bytes, tipo: str) -> None: ...
    def borrar(self, clave: str) -> None: ...  # no falla si no está


@dataclass(frozen=True)
class Formato:
    """Qué se admite subir y cómo se nombra el archivo en los mensajes al usuario."""

    tipos: dict[str, str]  # tipo MIME -> extensión de la clave
    tamano_maximo: int
    rechazo: str  # si el tipo no se admite
    sujeto: str  # «La foto», «El plano»
    valido: str  # «válida», «válido»
    de_nuevo: str  # «vuelve a tomarla»


FOTOS = Formato(
    EXTENSIONES,
    TAMANO_MAXIMO,
    "Solo se suben fotos (JPEG, PNG, WebP o HEIC).",
    "La foto",
    "válida",
    "vuelve a tomarla",
)
PLANOS = Formato(
    {"application/pdf": "pdf", "image/png": "png"},
    30 * MEGA,
    "Los planos se suben en PDF o PNG.",
    "El plano",
    "válido",
    "vuelve a subirlo",
)
FIRMAS = Formato(
    {"image/png": "png", "image/jpeg": "jpg"},
    2 * MEGA,
    "La firma se sube como imagen PNG o JPEG.",
    "La firma",
    "válida",
    "vuelve a subirla",
)

# Los que el servidor guarda: los que se suben, más el XML de una factura (lo sube el servidor,
# que antes lo lee).
_TIPOS = {**FOTOS.tipos, **PLANOS.tipos, **FIRMAS.tipos, "application/xml": "xml"}


@dataclass(frozen=True)
class Subida:
    url: str  # para el PUT del navegador
    clave: str  # dónde queda en el bucket (para `url(clave)` y verla en cuanto suba)
    cabeceras: dict[str, str] = field(default_factory=dict)  # las que el PUT debe mandar
    ficha: str = ""  # firmada por la app; va en el formulario y se valida con `confirmar`


_actual: Almacenamiento | None = None


def usar(almacenamiento: Almacenamiento | None) -> Almacenamiento | None:
    """Fija el almacenamiento (None: el de las variables `R2_*`). Devuelve el anterior."""
    global _actual
    anterior, _actual = _actual, almacenamiento
    return anterior


def subida(prefijo: str, tipo: str, tamano: int, *, formato: Formato = FOTOS) -> Subida:
    """Una URL firmada para subir un archivo de `tipo` y `tamano` (bytes) bajo `prefijo`."""
    if tipo not in formato.tipos:
        raise ArchivoRechazado(formato.rechazo)
    if not 0 < tamano <= formato.tamano_maximo:
        raise ArchivoRechazado(
            f"{formato.sujeto} debe pesar menos de {formato.tamano_maximo // MEGA} MB."
        )
    clave = f"{prefijo}{timezone.now():%Y/%m}/{secrets.token_urlsafe(16)}.{formato.tipos[tipo]}"
    with _si_el_bucket_falla():
        url_firmada = _almacenamiento().url_de_subida(clave, tipo, tamano, VIGENCIA_DE_LA_SUBIDA)
    return Subida(
        url=url_firmada,
        clave=clave,
        cabeceras={"Content-Type": tipo},
        ficha=signing.dumps(clave, salt=_SAL),
    )


def confirmar(ficha: str, prefijo: str, *, formato: Formato = FOTOS) -> str:
    """La clave de un archivo que ya está en el bucket, a partir de la ficha de su subida."""
    invalida = f"{formato.sujeto} no es {formato.valido}: {formato.de_nuevo}."
    try:
        clave = signing.loads(ficha, salt=_SAL, max_age=VIGENCIA_DE_LA_FICHA)
    except signing.SignatureExpired:
        raise ArchivoRechazado(
            f"{formato.sujeto} se subió hace más de un día: {formato.de_nuevo}."
        ) from None
    except signing.BadSignature:
        raise ArchivoRechazado(invalida) from None
    if not isinstance(clave, str) or not clave.startswith(prefijo):
        raise ArchivoRechazado(invalida)
    with _si_el_bucket_falla():
        existe = _almacenamiento().existe(clave)
    if not existe:
        raise ArchivoRechazado(f"{formato.sujeto} no terminó de subirse: vuelve a intentarlo.")
    return clave


def url(clave: str) -> str:
    """Una URL temporal para ver o bajar el archivo."""
    with _si_el_bucket_falla():
        return _almacenamiento().url_de_descarga(clave, VIGENCIA_DE_LA_DESCARGA)


def leer(clave: str) -> bytes:
    """Los bytes del archivo, para que el servidor los use (p. ej. en un PDF)."""
    with _si_el_bucket_falla():
        return _almacenamiento().leer(clave)


def tamano(clave: str) -> int:
    """Cuánto pesa el archivo, en bytes, sin bajarlo."""
    with _si_el_bucket_falla():
        return _almacenamiento().tamano(clave)


def guardar(prefijo: str, datos: bytes, tipo: str) -> str:
    """Guarda `datos` (de un tipo de `_TIPOS`) bajo `prefijo` con una clave nueva y la devuelve.
    Nada se sobrescribe: cada guardado es un archivo aparte."""
    clave = f"{prefijo}{timezone.now():%Y/%m}/{secrets.token_urlsafe(16)}.{_TIPOS[tipo]}"
    with _si_el_bucket_falla():
        _almacenamiento().guardar(clave, datos, tipo)
    return clave


def borrar(clave: str) -> None:
    """Quita del bucket el archivo de `clave` (solo esa: no las que empiezan igual). Nunca lanza:
    si no está, no hace nada; si el bucket falla o no está configurado, lo anota como aviso."""
    try:
        _almacenamiento().borrar(clave)
    except Exception:
        _bitacora.warning("No se pudo borrar del bucket: %s", clave, exc_info=True)


@contextlib.contextmanager
def _si_el_bucket_falla():
    """Cualquier falla del bucket (de red, de R2, de boto3) se vuelve `AlmacenamientoNoDisponible`;
    el `ArchivoRechazado` de la configuración pasa tal cual."""
    try:
        yield
    except ArchivoRechazado:
        raise
    except FileNotFoundError:
        raise ArchivoInexistente(
            "El archivo ya no está en el almacenamiento: vuelve a subirlo."
        ) from None
    except Exception as error:
        _bitacora.exception("Falló el almacenamiento de archivos")
        raise AlmacenamientoNoDisponible(
            "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
        ) from error


def _almacenamiento() -> Almacenamiento:
    if _actual is not None:
        return _actual
    variables = ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
    valores = tuple(getattr(settings, nombre, "") for nombre in variables)
    if faltan := [nombre for nombre, valor in zip(variables, valores, strict=True) if not valor]:
        raise ArchivoRechazado(
            f"No hay dónde guardar fotos: faltan las variables {', '.join(faltan)}."
        )
    return _s3(*valores)


@functools.cache
def _s3(endpoint: str, llave: str, secreto: str, bucket: str) -> Almacenamiento:
    from archivos.s3 import S3  # boto3 pesa: se importa hasta que hace falta

    return S3(endpoint, llave, secreto, bucket)
