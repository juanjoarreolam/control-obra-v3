"""Bloqueo por intentos fallidos de la entrada y de «Cambiar contraseña» (ADR 0004).

- Un usuario queda bloqueado 15 minutos tras 5 intentos fallidos en 15 minutos.
- Una IP queda bloqueada 15 minutos tras 20 intentos fallidos en 15 minutos, sea cual sea el
  usuario (el límite es más alto porque varias personas de una oficina comparten IP).
- Los intentos durante un bloqueo no cuentan, así que no lo alargan.
- En la entrada, un **navegador conocido** (uno donde ese usuario ya entró, `navegador_conocido`)
  lleva su propia cuenta: 5 fallos en 15 minutos por usuario y navegador, sin mirar el límite de
  la IP ni los fallos hechos desde navegadores desconocidos, y los suyos no suman a ninguno de los
  dos. Así, los fallos de alguien que solo sabe el usuario no dejan fuera a su dueño en el equipo
  donde siempre entra. Un navegador desconocido cuenta como siempre: 5 por usuario y 20 por IP,
  solo con los intentos de navegadores desconocidos.
- Entrar con éxito borra los intentos fallidos de ese usuario en esa misma cuenta: la de su
  navegador si era conocido, o la de los desconocidos.
- El navegador se recuerda solo al acertar la contraseña en «Entrar» (`recordar_navegador`), nunca
  a una sesión que ya estaba abierta: quien solo tiene enfrente una sesión ajena no obtiene
  navegadores nuevos con su propia cuenta de intentos.
- «Cambiar contraseña» cuenta aparte los fallos de la contraseña actual, con el mismo límite por
  usuario y sin el de la IP ni el navegador: los de una pantalla no bloquean la otra.

El intento se anota antes de revisar la contraseña (`anotar_intento`) y se borra si acierta: los que
llegan a la vez se cuentan unos a otros, y nunca se revisan más contraseñas de las que caben en el
límite del usuario ni en el de la IP. Solo cuenta la contraseña que no era: si la base falla antes
de que la revisión conteste (`revision`), el intento también se borra.

Este módulo es la única puerta: el backend de autenticación, el formulario de «Cambiar contraseña»,
la vista de «Entrar» y la señal de entrada de `django.contrib.auth` lo usan; nada más consulta
`IntentoFallido` ni lee la cookie del navegador.
"""

import ipaddress
import re
import secrets
from contextlib import contextmanager, suppress
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import Error, connection, transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from cuentas.models import IntentoFallido

LIMITE_POR_USUARIO = 5
LIMITE_POR_IP = 20
DURACION_DEL_BLOQUEO = timedelta(minutes=15)
RETENCION = timedelta(days=1)

MENSAJE_DE_BLOQUEO = "Demasiados intentos fallidos. Espera 15 minutos antes de volver a intentarlo."


ENTRADA = IntentoFallido.Pantalla.ENTRADA
CAMBIO = IntentoFallido.Pantalla.CAMBIO

# La cookie del navegador conocido: firmada, con un id al azar y la huella de cada usuario que
# entró con éxito desde ahí (no su nombre, para no dejarlo legible en un equipo compartido).
COOKIE_DEL_NAVEGADOR = "navegador"
VIGENCIA_DEL_NAVEGADOR = timedelta(days=400)  # desde la última entrada con éxito
USUARIOS_POR_NAVEGADOR = 10  # el nuevo desplaza al más viejo
_SAL_DEL_NAVEGADOR = "cuentas.acceso.navegador"
_SAL_DE_LA_HUELLA = "cuentas.acceso.navegador.usuario"
_ID_DEL_NAVEGADOR = re.compile(r"[0-9a-f]{32}")  # 128 bits al azar


def anotar_intento(
    usuario: str | None, ip: str | None = None, pantalla: str = ENTRADA, navegador: str = ""
) -> IntentoFallido | None:
    """Anota como fallido el intento de este usuario tecleado, antes de revisar su contraseña. None
    si ya hay bloqueo (suyo o de la IP): entonces no se anota ni se revisa la contraseña.

    `navegador` es el id del navegador conocido (`navegador_conocido`), o vacío si es
    desconocido: el conocido cuenta solo los fallos de ese usuario en ese navegador.

    La contraseña se revisa dentro de `revision(intento)`, y quien acierta lo borra
    (`borrar_intento` o `registrar_exito`). Los candados duran lo que tarda en contar y anotar, no
    la revisión de la contraseña: por eso no va dentro de otra transacción."""
    clave = _clave(usuario)
    # Los viejos, antes de anotar este: si la base falla aquí, no queda uno que nadie revisó.
    IntentoFallido.objects.filter(creado__lt=timezone.now() - RETENCION).delete()
    with transaction.atomic(durable=True):
        _formarse(clave, ip, pantalla, navegador)
        if _bloqueado(clave, ip, pantalla, navegador):
            return None
        return IntentoFallido.objects.create(
            usuario=clave, ip=ip, pantalla=pantalla, navegador=navegador
        )


@contextmanager
def revision(intento: IntentoFallido):
    """La revisión de la contraseña de `intento`. Si no llega a contestar porque algo falla (la
    base, casi siempre), el intento no cuenta y el error sigue su camino. Un `ValidationError` sí
    contesta: la contraseña no era."""
    try:
        yield
    except ValidationError:
        raise
    except Exception:
        with suppress(Error):  # si tampoco se puede borrar, importa el error de la revisión
            borrar_intento(intento)
        raise


def borrar_intento(intento: IntentoFallido) -> None:
    """El intento no cuenta: acertó, o nadie llegó a revisarlo. Los demás del usuario se quedan
    (`registrar_exito`)."""
    _borrar(IntentoFallido.objects.filter(pk=intento.pk))


def registrar_exito(usuario: str, pantalla: str = ENTRADA, navegador: str = "") -> None:
    """Olvida los intentos fallidos del usuario que acaba de acertar en esa pantalla, solo los de
    la cuenta donde acertó: los de su navegador conocido, o los de los desconocidos."""
    _borrar(
        IntentoFallido.objects.filter(
            usuario=_clave(usuario), pantalla=pantalla, navegador=navegador
        )
    )


def _borrar(intentos: QuerySet[IntentoFallido]) -> None:
    """Los borra. Si la base falla, una vez más con otra conexión: la que falló pudo quedar
    cerrada, y lo que no se borra cuenta contra quien tecleó bien su contraseña."""
    try:
        intentos.delete()
    except Error:
        connection.close()
        intentos.delete()


def ip_del_cliente(request: HttpRequest | None) -> str | None:
    """IP del cliente, atravesando `settings.PROXIES_DE_CONFIANZA` proxies."""
    if request is None:
        return None
    candidata = request.META.get("REMOTE_ADDR")
    proxies = settings.PROXIES_DE_CONFIANZA
    if proxies > 0:
        cadena = request.META.get("HTTP_X_FORWARDED_FOR", "")
        saltos = [s.strip() for s in cadena.split(",") if s.strip()]
        if len(saltos) >= proxies:
            candidata = saltos[-proxies]
    try:
        return str(ipaddress.ip_address(candidata)) if candidata else None
    except ValueError:
        return None


def navegador_conocido(request: HttpRequest | None, usuario: str | None) -> str:
    """El id del navegador de la petición si `usuario` ya entró con éxito desde él; vacío si es
    desconocido: sin cookie, con la firma alterada, vencida, con basura o de otros usuarios. Nunca
    falla: también sin petición o sin cookies."""
    leida = _leer_la_cookie(request)
    if leida is None:
        return ""
    id_del_navegador, huellas = leida
    return id_del_navegador if _huella(usuario) in huellas else ""


def recordar_navegador(request: HttpRequest, respuesta: HttpResponse, usuario: str) -> None:
    """Recuerda en `respuesta` que `usuario` acaba de acertar su contraseña en este navegador:
    le da la cookie, o la renueva por otros 400 días con él como el más reciente. Solo la llama
    «Entrar» al acertar."""
    leida = _leer_la_cookie(request)
    id_del_navegador, huellas = leida or (secrets.token_hex(16), [])
    huella = _huella(usuario)
    otras = [h for h in huellas if h != huella]
    huellas = [*otras[-(USUARIOS_POR_NAVEGADOR - 1) :], huella]
    respuesta.set_cookie(
        COOKIE_DEL_NAVEGADOR,
        signing.dumps({"id": id_del_navegador, "u": huellas}, salt=_SAL_DEL_NAVEGADOR),
        max_age=int(VIGENCIA_DEL_NAVEGADOR.total_seconds()),
        path="/",
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def _leer_la_cookie(request: HttpRequest | None) -> tuple[str, list[str]] | None:
    """El id y las huellas de la cookie del navegador, o None si no hay una válida."""
    valor = getattr(request, "COOKIES", {}).get(COOKIE_DEL_NAVEGADOR)
    if not valor:
        return None
    try:
        datos = signing.loads(
            valor, salt=_SAL_DEL_NAVEGADOR, max_age=VIGENCIA_DEL_NAVEGADOR.total_seconds()
        )
    except signing.BadSignature:  # también la vencida
        return None
    if not isinstance(datos, dict):
        return None
    id_del_navegador, huellas = datos.get("id"), datos.get("u")
    if not isinstance(id_del_navegador, str) or not _ID_DEL_NAVEGADOR.fullmatch(id_del_navegador):
        return None
    if not isinstance(huellas, list) or not all(isinstance(h, str) for h in huellas):
        return None
    return id_del_navegador, huellas


def _huella(usuario: str | None) -> str:
    return salted_hmac(_SAL_DE_LA_HUELLA, _clave(usuario), algorithm="sha256").hexdigest()[:32]


def _clave(usuario: str | None) -> str:
    return (usuario or "").strip().casefold()[:150]


def _formarse(clave: str, ip: str | None, pantalla: str, navegador: str) -> None:
    # De un usuario tecleado que no existe, ni de una IP, no hay fila que bloquear: los candados son
    # sobre su texto (ADR 0010). Desde un navegador desconocido, siempre primero el del usuario y
    # después el de la IP, y ninguno más: quien tiene el de la IP ya no espera a nadie, así que dos
    # intentos no se traban. Ningún usuario tecleado da el texto de una IP: el suyo empieza con la
    # pantalla. Desde un navegador conocido, uno solo, por usuario y navegador: su cuenta no mira
    # la IP. Se sueltan al cerrar la transacción.
    if navegador:
        candados = [f"{pantalla}:{clave}:{navegador}"]
    else:
        candados = [f"{pantalla}:{clave}"]
        if ip is not None:
            candados.append(f"ip:{pantalla}:{ip}")
    with connection.cursor() as cursor:
        for candado in candados:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [candado])


def _bloqueado(clave: str, ip: str | None, pantalla: str, navegador: str) -> bool:
    # Cada cuenta, con lo suyo: la del navegador conocido, solo los fallos de ese usuario en ese
    # navegador; la de los desconocidos, solo los de navegadores desconocidos (vacío).
    intentos = IntentoFallido.objects.filter(pantalla=pantalla, navegador=navegador)
    if _excede(intentos.filter(usuario=clave), LIMITE_POR_USUARIO):
        return True
    return not navegador and ip is not None and _excede(intentos.filter(ip=ip), LIMITE_POR_IP)


def _excede(intentos, limite: int) -> bool:
    # Bloqueado si los últimos `limite` fallos caben en la duración del bloqueo y el más
    # reciente aún no la cumple: el bloqueo dura 15 minutos desde el fallo que lo causó.
    fechas = list(intentos.order_by("-creado").values_list("creado", flat=True)[:limite])
    if len(fechas) < limite:
        return False
    mas_reciente, mas_antiguo = fechas[0], fechas[-1]
    return (
        mas_reciente > timezone.now() - DURACION_DEL_BLOQUEO
        and mas_antiguo > mas_reciente - DURACION_DEL_BLOQUEO
    )
