"""Bloqueo de la entrada por intentos fallidos (ADR 0004).

- Un usuario queda bloqueado 15 minutos tras 5 intentos fallidos en 15 minutos.
- Una IP queda bloqueada 15 minutos tras 20 intentos fallidos en 15 minutos, sea cual sea el
  usuario (el límite es más alto porque varias personas de una oficina comparten IP).
- Los intentos durante un bloqueo no cuentan, así que no lo alargan.
- Entrar con éxito borra los intentos fallidos de ese usuario.

Este módulo es la única puerta: el backend de autenticación, el formulario de entrada y las
señales de `django.contrib.auth` lo usan; nada más consulta `IntentoFallido`.
"""

import ipaddress
from datetime import timedelta

from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone

from cuentas.models import IntentoFallido

LIMITE_POR_USUARIO = 5
LIMITE_POR_IP = 20
DURACION_DEL_BLOQUEO = timedelta(minutes=15)
RETENCION = timedelta(days=1)

MENSAJE_DE_BLOQUEO = "Demasiados intentos fallidos. Espera 15 minutos antes de volver a intentarlo."


def bloqueado(usuario: str | None, ip: str | None) -> bool:
    """¿Está bloqueada la entrada para este usuario tecleado o para esta IP?"""
    if _excede(IntentoFallido.objects.filter(usuario=_clave(usuario)), LIMITE_POR_USUARIO):
        return True
    return ip is not None and _excede(IntentoFallido.objects.filter(ip=ip), LIMITE_POR_IP)


def registrar_fallo(usuario: str | None, ip: str | None) -> None:
    """Anota un intento fallido, salvo que ya hubiera bloqueo."""
    if bloqueado(usuario, ip):
        return
    IntentoFallido.objects.create(usuario=_clave(usuario), ip=ip)
    IntentoFallido.objects.filter(creado__lt=timezone.now() - RETENCION).delete()


def registrar_exito(usuario: str) -> None:
    """Olvida los intentos fallidos del usuario que acaba de entrar."""
    IntentoFallido.objects.filter(usuario=_clave(usuario)).delete()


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
