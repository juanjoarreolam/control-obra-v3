"""Asignación de roles a usuarios por obra, con su historial de cambios.

Son las fuentes que `cuentas.permisos` consulta (se registran en `ObrasConfig.ready`): los roles
de un usuario (`asignaciones_de`) y los de quienes tienen rol en una obra (`candidatos_en`).

También sabe quién tiene el rol Dirección (`con_direccion`), reconocido por su clave como en
`cuentas.permisos` (ADR 0002), para avisarle: cuando alguien recibe Dirección
(`asignar_rol`), cuando se restablece la contraseña de alguien con rol
(`avisar_del_restablecimiento`, conectada a `cuentas.usuarios.contrasena_restablecida`) y cuando
cambia el umbral de una obra (`obras.parametros`). Nada se impide: el aviso deja enterados a
quienes autorizan, nunca a quien lo hizo.
"""

from itertools import groupby
from typing import NamedTuple

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from cuentas import historial, usuarios
from cuentas.acciones import DIRECCION
from cuentas.permisos import Asignacion as AsignacionVista
from obras import avisos
from obras.models import Asignacion, Obra


def asignaciones_de(usuario) -> list[AsignacionVista]:
    """Los roles de `usuario`, en la forma que necesita `cuentas.permisos`."""
    return [
        AsignacionVista(obra_id, clave, permisos)
        for obra_id, clave, permisos in Asignacion.objects.filter(usuario=usuario).values_list(
            "obra_id", "rol__clave", "rol__permisos"
        )
    ]


def candidatos_en(obra, excepto=None) -> list[tuple[object, list[AsignacionVista]]]:
    """Cada usuario activo con algún rol en `obra` (instancia o id) o en todas, salvo `excepto`
    (un pk), con todos sus roles (en cualquier obra), en una consulta, por su pk."""
    con_rol_en_la_obra = Asignacion.objects.filter(Q(obra=obra) | Q(obra__isnull=True))
    if excepto is not None:
        # En la subconsulta: `excepto` ni cuenta ni se leen sus roles.
        con_rol_en_la_obra = con_rol_en_la_obra.exclude(usuario=excepto)
    filas = (
        Asignacion.objects.filter(
            usuario__is_active=True, usuario__in=con_rol_en_la_obra.values("usuario")
        )
        .select_related("usuario", "rol")
        .order_by("usuario_id", "pk")
    )
    return [
        (suyas[0].usuario, [AsignacionVista(a.obra_id, a.rol.clave, a.rol.permisos) for a in suyas])
        for suyas in (list(grupo) for _, grupo in groupby(filas, key=lambda a: a.usuario_id))
    ]


def con_direccion(obras=None) -> list:
    """Los usuarios activos con el rol Dirección (clave `direccion`) en alguna de `obras`
    (instancias o ids) o en todas las obras; con `obras` None, en cualquiera. Por su pk."""
    asignaciones = Asignacion.objects.filter(rol__clave=DIRECCION, usuario__is_active=True)
    if obras is not None:
        asignaciones = asignaciones.filter(Q(obra__in=obras) | Q(obra__isnull=True))
    return list(
        get_user_model().objects.filter(pk__in=asignaciones.values("usuario")).order_by("pk")
    )


@transaction.atomic
def asignar_rol(quien, usuario, rol, obra: Obra | None = None) -> Asignacion:
    """Da a `usuario` el rol `rol` en `obra` (o en todas si es None). Si ya lo tenía, no cambia. Se
    rechaza si `quien` no puede cambiar a `usuario` (`cuentas.usuarios`).

    Dar Dirección, también a sí mismo, avisa a quienes ya la tenían en esa obra o en todas (si se
    da en todas, a quienes la tenían en cualquiera), sin montos ni enlace; si falla el aviso, no
    queda la asignación."""
    usuarios.exigir_que_puede_cambiar(quien, usuario)
    # Antes de darla: los que ya la tenían.
    ya_la_tenian = con_direccion(None if obra is None else [obra]) if rol.clave == DIRECCION else []
    asignacion, creada = Asignacion.objects.get_or_create(usuario=usuario, rol=rol, obra=obra)
    if creada:
        historial.registrar(
            quien,
            f"Dio a {usuario.username} el rol {rol} en {_donde(obra)}.",
            usuario=usuario,
            detalle={"rol": rol.nombre, "obra": obra.nombre if obra else None},
        )
        if ya_la_tenian:
            avisos.avisar(
                obra,
                f"{quien} dio a {usuario} el rol Dirección en {_donde(obra)}.",
                a=ya_la_tenian,
                de=quien,
            )
    return asignacion


def avisar_del_restablecimiento(sender, *, quien, usuario, **kwargs) -> None:
    """Receptor de `cuentas.usuarios.contrasena_restablecida`: avisa, sin obra, a quienes tienen
    Dirección en alguna obra donde `usuario` tiene rol (si tiene uno en todas, a todos los de
    Dirección), también a `usuario` si la tiene, y nunca a `quien`. Sin ningún rol, nada."""
    obras = set(Asignacion.objects.filter(usuario=usuario).values_list("obra_id", flat=True))
    if not obras:
        return
    a = con_direccion(None if None in obras else obras)
    avisos.avisar(None, f"{quien} restableció la contraseña de {usuario}.", a=a, de=quien)


@transaction.atomic
def quitar_rol(quien, asignacion: Asignacion) -> None:
    """Le quita a su usuario el rol de `asignacion`, con la misma regla que `asignar_rol`."""
    usuario, rol, obra = asignacion.usuario, asignacion.rol, asignacion.obra
    usuarios.exigir_que_puede_cambiar(quien, usuario)
    asignacion.delete()
    historial.registrar(
        quien,
        f"Quitó a {usuario.username} el rol {rol} en {_donde(obra)}.",
        usuario=usuario,
        detalle={"rol": rol.nombre, "obra": obra.nombre if obra else None},
    )


class RolesEnUnaObra(NamedTuple):
    """Las asignaciones de un usuario en una obra (`None`: todas), con lo que pide la banda de
    grupo de la raíz (`_banda_de_grupo.html`): su etiqueta y su cuenta."""

    obra: Obra | None
    filas: list[Asignacion]

    @property
    def etiqueta(self) -> str:
        return self.obra.nombre if self.obra else "Todas las obras"

    @property
    def cuenta(self) -> int:
        return len(self.filas)


def por_obra(asignaciones) -> list[RolesEnUnaObra]:
    """Las `asignaciones` (con su rol y su obra cargados) agrupadas por obra: primero las de
    todas las obras (`None`), luego cada obra por nombre; dentro, los roles por nombre."""
    grupos: dict[int | None, list[Asignacion]] = {}
    for asignacion in asignaciones:
        grupos.setdefault(asignacion.obra_id, []).append(asignacion)
    obras = [grupo[0].obra for grupo in grupos.values()]
    obras.sort(key=lambda obra: (obra is not None, obra.nombre if obra else "", obra and obra.pk))
    return [
        RolesEnUnaObra(obra, sorted(grupos[obra and obra.pk], key=lambda a: a.rol.nombre))
        for obra in obras
    ]


def _donde(obra: Obra | None) -> str:
    return obra.nombre if obra else "todas las obras"
