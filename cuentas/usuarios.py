"""Alta, cambios y restablecimiento de contraseña de usuarios, con su historial de cambios.

Regla fija (ADR 0002): siempre queda al menos un administrador activo. A los superusuarios y a
los usuarios staff solo los cambia un superusuario, también sus roles (`obras.asignaciones`) y los
permisos que les quita un rol que tienen (`cuentas.roles`): el admin de Django es solo para
emergencias técnicas (ADR 0004).

Restablecer una contraseña, dar de baja a alguien y reactivarlo envían una señal
(`contrasena_restablecida`, `dado_de_baja`, `reactivado`) para que `obras` avise a dirección
(ADR 0002).

Los roles se dan por obra, en una página de `obras`, más arriba en las capas: `cuentas` no nombra
sus rutas, y `obras` registra al arrancar cómo se llega a ella.

    registrar_pagina_de_roles(pagina) -> la anterior   # pagina(usuario) -> su URL
    pagina_de_roles(usuario) -> str                    # vacía si nadie la registró
"""

from collections.abc import Callable

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.dispatch import Signal
from django.utils.text import capfirst

from cuentas import historial
from cuentas.lo_mostrado import lo_que_queda

# Se envía dentro de la transacción de `restablecer_contrasena`, con `quien` y `usuario`: `obras` la
# conecta al arrancar para avisar a dirección (`cuentas` no conoce las obras). Con `send` y no
# `send_robust`: si el aviso falla, la contraseña no cambia.
contrasena_restablecida = Signal()
# Igual, dentro de la transacción de `cambiar` cuando deja a `usuario` dado de baja: `obras` avisa a
# dirección si la tenía.
dado_de_baja = Signal()
# Igual, cuando `cambiar` lo deja activo otra vez: `obras` avisa a dirección si conserva Dirección
# u otro rol que autoriza algo.
reactivado = Signal()

CAMPOS_EDITABLES = (
    "first_name",
    "last_name",
    "email",
    "telefono",
    "is_active",
    "es_administrador",
)

PaginaDeRoles = Callable[[object], str]

_pagina_de_roles: PaginaDeRoles | None = None

SIN_ADMINISTRADOR = "Debe quedar al menos un administrador activo."
SOLO_SUPERUSUARIOS = "A los superusuarios y a los usuarios staff solo los cambia un superusuario."


def registrar_pagina_de_roles(pagina: PaginaDeRoles | None) -> PaginaDeRoles | None:
    """La llama `obras` al arrancar (y una prueba, para poner otra y restaurar la anterior, que
    devuelve)."""
    global _pagina_de_roles
    anterior, _pagina_de_roles = _pagina_de_roles, pagina
    return anterior


def pagina_de_roles(usuario) -> str:
    """Dónde se le dan y se le quitan los roles a `usuario`."""
    return _pagina_de_roles(usuario) if _pagina_de_roles else ""


def puede_cambiar(quien, usuario) -> bool:
    """¿Puede `quien` cambiar a `usuario`, restablecer su contraseña, o darle y quitarle roles?"""
    return quien.is_superuser or not (usuario.is_superuser or usuario.is_staff)


def exigir_que_puede_cambiar(quien, usuario) -> None:
    if not puede_cambiar(quien, usuario):
        raise ValidationError(SOLO_SUPERUSUARIOS)


@transaction.atomic
def dar_de_alta(quien, *, username: str, contrasena: str, **campos):
    """Crea un usuario con una contraseña temporal que deberá cambiar al entrar."""
    usuario = get_user_model().objects.create_user(
        username=username, password=contrasena, debe_cambiar_contrasena=True, **campos
    )
    administrador = " (administrador)" if usuario.es_administrador else ""
    historial.registrar(
        quien,
        f"Dio de alta a {usuario.username}{administrador}.",
        usuario=usuario,
        detalle={campo: _legible(getattr(usuario, campo)) for campo in CAMPOS_EDITABLES},
    )
    return usuario


@transaction.atomic
def cambiar(quien, usuario, *, mostrado: dict | None = None, **nuevos) -> dict:
    """Cambia los campos editables de `usuario` y devuelve {campo: [antes, después]}. Con lo
    `mostrado` en la pantalla, solo los que cambió quien la envía (`cuentas.lo_mostrado`):
    `Cambiaron`, sin cambiar nada, si otro cambió el mismo mientras tanto."""
    actual = _bloquear_con_los_administradores(usuario)
    exigir_que_puede_cambiar(quien, actual)
    antes = {campo: getattr(actual, campo) for campo in CAMPOS_EDITABLES}
    nuevos = {campo: valor for campo, valor in nuevos.items() if campo in antes}
    nuevos = lo_que_queda(mostrado, nuevos, antes)
    diferencias = {
        campo: [_legible(antes[campo]), _legible(valor)]
        for campo, valor in nuevos.items()
        if antes[campo] != valor
    }
    if not diferencias:
        return {}
    for campo in diferencias:
        setattr(actual, campo, nuevos[campo])
    _validar_que_queda_un_administrador(actual)
    actual.save(update_fields=list(diferencias))
    historial.registrar(
        quien, _lo_que_cambio(actual, diferencias), usuario=actual, detalle=diferencias
    )
    if "is_active" in diferencias:
        senal = reactivado if actual.is_active else dado_de_baja
        senal.send(sender=cambiar, quien=quien, usuario=actual)
    return diferencias


@transaction.atomic
def restablecer_contrasena(quien, usuario, temporal: str) -> None:
    exigir_que_puede_cambiar(quien, usuario)
    usuario.set_password(temporal)
    usuario.debe_cambiar_contrasena = True
    usuario.save(update_fields=["password", "debe_cambiar_contrasena"])
    historial.registrar(quien, f"Restableció la contraseña de {usuario.username}.", usuario=usuario)
    contrasena_restablecida.send(sender=restablecer_contrasena, quien=quien, usuario=usuario)


def _bloquear_con_los_administradores(usuario):
    """Bloquea a `usuario` y a los administradores activos, solo sus filas y en orden de pk, y
    devuelve a `usuario` releído.

    Con los demás administradores bloqueados, `_validar_que_queda_un_administrador` cuenta lo
    que ya no puede cambiar: de dos cambios a la vez que dejarían cero, el segundo espera al
    primero y cuenta lo que quedó. En orden de pk, dos cambios que se quitan el permiso uno al
    otro no se traban.

    El candado es FOR NO KEY UPDATE: detiene a otro cambio, pero no a las llaves foráneas que
    apuntan a esos usuarios. Con FOR UPDATE se trabaría con quien actualiza a un administrador y
    registra su historial en la misma transacción (`restablecer_contrasena`): al confirmar, la
    llave de «quién lo hizo» esperaría a este candado mientras este espera su fila."""
    bloqueados = (
        get_user_model()
        .objects.select_for_update(of=("self",), no_key=True)
        .filter(Q(pk=usuario.pk) | Q(es_administrador=True, is_active=True))
        .order_by("pk")
    )
    return {bloqueado.pk: bloqueado for bloqueado in bloqueados}[usuario.pk]


def _validar_que_queda_un_administrador(usuario) -> None:
    """Con los administradores activos ya bloqueados (`_bloquear_con_los_administradores`), los
    cuenta con otra consulta y no con las filas del candado, que son las de antes de esperarlo:
    así cuenta también a quien otro cambio hizo administrador mientras este esperaba."""
    if usuario.es_administrador and usuario.is_active:
        return
    otros = get_user_model().objects.filter(es_administrador=True, is_active=True)
    if not otros.exclude(pk=usuario.pk).exists():
        raise ValidationError(SIN_ADMINISTRADOR)


def _lo_que_cambio(usuario, diferencias: dict) -> str:
    """El renglón del historial: la baja y la reactivación por su nombre; los demás datos, con la
    etiqueta con que se capturan."""
    datos = "; ".join(
        f"{capfirst(usuario._meta.get_field(campo).verbose_name)}: {_dicho(a)} → {_dicho(d)}"
        for campo, (a, d) in diferencias.items()
        if campo != "is_active"
    )
    if "is_active" not in diferencias:
        return f"Cambió a {usuario.username}: {datos}."
    hizo = "Reactivó" if usuario.is_active else "Dio de baja"
    tambien = f" También cambió {datos}." if datos else ""
    return f"{hizo} a {usuario.username}.{tambien}"


def _dicho(valor) -> str:
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    return str(valor) if valor not in (None, "") else "(vacío)"


def _legible(valor):
    if valor is None or isinstance(valor, bool | str | int):
        return valor
    return str(valor)
