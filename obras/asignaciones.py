"""Asignación de roles a usuarios por obra, con su historial de cambios.

Son las fuentes que `cuentas.permisos` consulta (se registran en `ObrasConfig.ready`): los roles
de un usuario (`asignaciones_de`) y los de quienes tienen rol en una obra (`candidatos_en`).
"""

from itertools import groupby
from typing import NamedTuple

from django.db import transaction
from django.db.models import Q

from cuentas import historial, usuarios
from cuentas.permisos import Asignacion as AsignacionVista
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


@transaction.atomic
def asignar_rol(quien, usuario, rol, obra: Obra | None = None) -> Asignacion:
    """Da a `usuario` el rol `rol` en `obra` (o en todas si es None). Si ya lo tenía, no cambia. Se
    rechaza si `quien` no puede cambiar a `usuario` (`cuentas.usuarios`)."""
    usuarios.exigir_que_puede_cambiar(quien, usuario)
    asignacion, creada = Asignacion.objects.get_or_create(usuario=usuario, rol=rol, obra=obra)
    if creada:
        historial.registrar(
            quien,
            f"Dio a {usuario.username} el rol {rol} en {_donde(obra)}.",
            usuario=usuario,
            detalle={"rol": rol.nombre, "obra": obra.nombre if obra else None},
        )
    return asignacion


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
