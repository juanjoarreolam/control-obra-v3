"""Bloqueo por intentos fallidos de la entrada y de «Cambiar contraseña» (ADR 0004).

- Un usuario queda bloqueado 15 minutos tras 5 intentos fallidos en 15 minutos.
- Una IP queda bloqueada 15 minutos tras 20 intentos fallidos en 15 minutos, sea cual sea el
  usuario (el límite es más alto porque varias personas de una oficina comparten IP).
- Los intentos durante un bloqueo no cuentan, así que no lo alargan.
- Entrar con éxito borra los intentos fallidos de ese usuario.
- «Cambiar contraseña» cuenta aparte los fallos de la contraseña actual, con el mismo límite por
  usuario y sin el de la IP: los de una pantalla no bloquean la otra.

El intento se anota antes de revisar la contraseña (`anotar_intento`) y se borra si acierta: los que
llegan a la vez se cuentan unos a otros, y nunca se revisan más contraseñas de las que caben en el
límite del usuario ni en el de la IP. Solo cuenta la contraseña que no era: si la base falla antes
de que la revisión conteste (`revision`), el intento también se borra.

Este módulo es la única puerta: el backend de autenticación, el formulario de «Cambiar contraseña»
y la señal de entrada de `django.contrib.auth` lo usan; nada más consulta `IntentoFallido`.
"""

import ipaddress
from contextlib import contextmanager, suppress
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import Error, connection, transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone

from cuentas.models import IntentoFallido

LIMITE_POR_USUARIO = 5
LIMITE_POR_IP = 20
DURACION_DEL_BLOQUEO = timedelta(minutes=15)
RETENCION = timedelta(days=1)

MENSAJE_DE_BLOQUEO = "Demasiados intentos fallidos. Espera 15 minutos antes de volver a intentarlo."


ENTRADA = IntentoFallido.Pantalla.ENTRADA
CAMBIO = IntentoFallido.Pantalla.CAMBIO


def anotar_intento(
    usuario: str | None, ip: str | None = None, pantalla: str = ENTRADA
) -> IntentoFallido | None:
    """Anota como fallido el intento de este usuario tecleado, antes de revisar su contraseña. None
    si ya hay bloqueo (suyo o de la IP): entonces no se anota ni se revisa la contraseña.

    La contraseña se revisa dentro de `revision(intento)`, y quien acierta lo borra
    (`borrar_intento` o `registrar_exito`). Los candados duran lo que tarda en contar y anotar, no
    la revisión de la contraseña: por eso no va dentro de otra transacción."""
    clave = _clave(usuario)
    # Los viejos, antes de anotar este: si la base falla aquí, no queda uno que nadie revisó.
    IntentoFallido.objects.filter(creado__lt=timezone.now() - RETENCION).delete()
    with transaction.atomic(durable=True):
        _formarse(clave, ip, pantalla)
        if _bloqueado(clave, ip, pantalla):
            return None
        return IntentoFallido.objects.create(usuario=clave, ip=ip, pantalla=pantalla)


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


def registrar_exito(usuario: str, pantalla: str = ENTRADA) -> None:
    """Olvida los intentos fallidos del usuario que acaba de acertar en esa pantalla."""
    _borrar(IntentoFallido.objects.filter(usuario=_clave(usuario), pantalla=pantalla))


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


def _clave(usuario: str | None) -> str:
    return (usuario or "").strip().casefold()[:150]


def _formarse(clave: str, ip: str | None, pantalla: str) -> None:
    # De un usuario tecleado que no existe, ni de una IP, no hay fila que bloquear: los candados son
    # sobre su texto (ADR 0010). Siempre primero el del usuario y después el de la IP, y ninguno
    # más: quien tiene el de la IP ya no espera a nadie, así que dos intentos no se traban. Ningún
    # usuario tecleado da el texto de una IP: el suyo empieza con la pantalla. Se sueltan al cerrar
    # la transacción.
    candados = [f"{pantalla}:{clave}"]
    if ip is not None:
        candados.append(f"ip:{pantalla}:{ip}")
    with connection.cursor() as cursor:
        for candado in candados:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [candado])


def _bloqueado(clave: str, ip: str | None, pantalla: str) -> bool:
    intentos = IntentoFallido.objects.filter(pantalla=pantalla)
    if _excede(intentos.filter(usuario=clave), LIMITE_POR_USUARIO):
        return True
    return ip is not None and _excede(intentos.filter(ip=ip), LIMITE_POR_IP)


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
