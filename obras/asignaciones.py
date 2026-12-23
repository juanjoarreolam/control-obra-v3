"""Asignación de roles a usuarios por obra, con su historial de cambios.

Son las fuentes que `cuentas.permisos` consulta (se registran en `ObrasConfig.ready`): los roles
de un usuario (`asignaciones_de`) y los de quienes tienen rol en una obra (`candidatos_en`).

Y la de quienes tienen un rol (`titulares_de`), para que `cuentas.roles` sepa si un superusuario o
un usuario staff lo tiene antes de quitarle permisos.

También sabe quién tiene el rol Dirección (`con_direccion`), reconocido por su clave como en
`cuentas.permisos` (ADR 0002), para avisarle: cuando alguien recibe Dirección u otro rol que
autoriza algo (`asignar_rol`), cuando a alguien le quitan Dirección (`quitar_rol`), cuando se
restablece la contraseña de alguien con rol (`avisar_del_restablecimiento`), cuando dan de baja a
quien tiene Dirección (`avisar_de_la_baja`), cuando reactivan a quien conserva Dirección u otro
rol que autoriza algo (`avisar_de_la_reactivacion`), cuando a un rol que alguien tiene se le agrega
una autorización (`avisar_de_las_autorizaciones`) y cuando cambia el umbral de una obra
(`obras.parametros`). Los cuatro receptores se conectan en `ObrasConfig.ready` a las señales de
`cuentas.usuarios` y `cuentas.roles`. Nada se impide: el aviso deja enterados a quienes
autorizan, nunca a quien lo hizo.
"""

from itertools import groupby
from typing import NamedTuple

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from cuentas import historial, usuarios
from cuentas.acciones import AUTORIZACIONES, DIRECCION, Accion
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


def titulares_de(rol) -> list:
    """Los usuarios activos con `rol` en cualquier obra o en todas, por su pk: la fuente de
    `cuentas.permisos.titulares_del_rol`."""
    return _usuarios_de(Asignacion.objects.filter(rol=rol, usuario__is_active=True))


def con_direccion(obras=None) -> list:
    """Los usuarios activos con el rol Dirección (clave `direccion`) en alguna de `obras`
    (instancias o ids) o en todas las obras; con `obras` None, en cualquiera. Por su pk."""
    asignaciones = Asignacion.objects.filter(rol__clave=DIRECCION, usuario__is_active=True)
    if obras is not None:
        asignaciones = asignaciones.filter(Q(obra__in=obras) | Q(obra__isnull=True))
    return _usuarios_de(asignaciones)


def _usuarios_de(asignaciones) -> list:
    """Los usuarios de `asignaciones`, una vez cada uno, por su pk."""
    return list(
        get_user_model().objects.filter(pk__in=asignaciones.values("usuario")).order_by("pk")
    )


@transaction.atomic
def asignar_rol(quien, usuario, rol, obra: Obra | None = None) -> Asignacion:
    """Da a `usuario` el rol `rol` en `obra` (o en todas si es None). Si ya lo tenía, no cambia. Se
    rechaza si `quien` no puede cambiar a `usuario` (`cuentas.usuarios`).

    Dar Dirección u otro rol que autoriza algo (`AUTORIZACIONES`), también a sí mismo, avisa a
    quienes ya tenían Dirección en esa obra o en todas (si se da en todas, a quienes la tenían en
    cualquiera), sin montos ni enlace; si falla el aviso, no queda la asignación."""
    usuarios.exigir_que_puede_cambiar(quien, usuario)
    # Antes de darlo: los que ya tenían Dirección.
    ya_la_tenian = con_direccion(_obras(obra)) if _autoriza(rol) else []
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
                f"{quien} dio a {usuario} el rol {rol} en {_donde(obra)}.",
                a=ya_la_tenian,
                de=quien,
            )
    return asignacion


def avisar_del_restablecimiento(sender, *, quien, usuario, **kwargs) -> None:
    """Receptor de `cuentas.usuarios.contrasena_restablecida`: avisa, sin obra, a quienes tienen
    Dirección en alguna obra donde `usuario` tiene rol (si tiene uno en todas, a todos los de
    Dirección), también a `usuario` si la tiene, y nunca a `quien`. Sin ningún rol, nada."""
    obras = set(Asignacion.objects.filter(usuario=usuario).values_list("obra_id", flat=True))
    _a_la_direccion_de(obras, f"{quien} restableció la contraseña de {usuario}.", quien)


def avisar_de_la_baja(sender, *, quien, usuario, **kwargs) -> None:
    """Receptor de `cuentas.usuarios.dado_de_baja`: si `usuario` tenía Dirección, avisa, sin
    obra, a quienes la siguen teniendo en esas obras o en todas (si la tenía en todas, a todos los
    de Dirección), nunca a `quien`. `usuario` ya no cuenta: está dado de baja."""
    obras = set(
        Asignacion.objects.filter(usuario=usuario, rol__clave=DIRECCION).values_list(
            "obra_id", flat=True
        )
    )
    _a_la_direccion_de(
        obras, f"{quien} dio de baja a {usuario}, que tenía el rol Dirección.", quien
    )


def avisar_de_la_reactivacion(sender, *, quien, usuario, **kwargs) -> None:
    """Receptor de `cuentas.usuarios.reactivado`: si `usuario` conserva Dirección u otro rol que
    autoriza algo, vuelve a autorizar: avisa, sin obra y con el nombre de esos roles, a quienes
    tienen Dirección en las obras donde los conserva (si conserva alguno en todas, a todos los de
    Dirección), nunca a `quien` ni a `usuario`, que antes del cambio no contaba. Con roles que
    solo ven, o sin roles, nada."""
    suyas = [
        asignacion
        for asignacion in Asignacion.objects.filter(usuario=usuario).select_related("rol")
        if _autoriza(asignacion.rol)
    ]
    if not suyas:
        return
    nombres = sorted({asignacion.rol.nombre for asignacion in suyas})
    roles = (
        f"el rol {nombres[0]}"
        if len(nombres) == 1
        else f"los roles {', '.join(nombres[:-1])} y {nombres[-1]}"
    )
    _a_la_direccion_de(
        {asignacion.obra_id for asignacion in suyas},
        f"{quien} reactivó a {usuario}, que tiene {roles}.",
        quien,
        menos=usuario,
    )


def avisar_de_las_autorizaciones(sender, *, quien, rol, agregadas, **kwargs) -> None:
    """Receptor de `cuentas.roles.autorizaciones_agregadas`: avisa, sin obra, a quienes tienen
    Dirección en las obras donde algún usuario activo tiene `rol` (si alguno lo tiene en todas, a
    todos los de Dirección), nunca a `quien`. Si nadie activo lo tiene, nada."""
    obras = set(
        Asignacion.objects.filter(rol=rol, usuario__is_active=True).values_list(
            "obra_id", flat=True
        )
    )
    etiquetas = ", ".join(Accion(permiso).label for permiso in agregadas)
    _a_la_direccion_de(obras, f"{quien} agregó al rol {rol}: {etiquetas}.", quien)


def _a_la_direccion_de(obras: set, texto: str, quien, *, menos=None) -> None:
    """El aviso sin obra de los cuatro receptores: a quienes tienen Dirección en `obras` (ids; con
    None entre ellas, a todos los de Dirección), nunca a `quien` ni a `menos`. Sin obras, nada."""
    if obras:
        a = [u for u in con_direccion(None if None in obras else obras) if u != menos]
        avisos.avisar(None, texto, a=a, de=quien)


@transaction.atomic
def quitar_rol(quien, asignacion: Asignacion) -> None:
    """Le quita a su usuario el rol de `asignacion`, con la misma regla que `asignar_rol`.

    Quitar Dirección avisa a quienes la tenían antes del cambio en esa obra o en todas (si se
    quita en todas, a quienes la tenían en cualquiera), también a quien la pierde (lo ve si le
    queda otro rol), nunca a `quien`; si falla el aviso, no se quita."""
    usuario, rol, obra = asignacion.usuario, asignacion.rol, asignacion.obra
    usuarios.exigir_que_puede_cambiar(quien, usuario)
    # Antes de quitarla: los que la tenían, con quien la pierde.
    la_tenian = con_direccion(_obras(obra)) if rol.clave == DIRECCION else []
    asignacion.delete()
    historial.registrar(
        quien,
        f"Quitó a {usuario.username} el rol {rol} en {_donde(obra)}.",
        usuario=usuario,
        detalle={"rol": rol.nombre, "obra": obra.nombre if obra else None},
    )
    if la_tenian:
        avisos.avisar(
            obra,
            f"{quien} quitó a {usuario} el rol {rol} en {_donde(obra)}.",
            a=la_tenian,
            de=quien,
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


def _autoriza(rol) -> bool:
    """¿Da `rol` alguna autorización? Dirección, por su clave, o cualquiera con un permiso de
    `AUTORIZACIONES` (pedidos, ajustes o contratos con contratistas)."""
    return rol.clave == DIRECCION or any(p in AUTORIZACIONES for p in rol.permisos)


def _obras(obra: Obra | None) -> list[Obra] | None:
    """Las obras de `con_direccion` para un rol dado o quitado en `obra`: None, en todas."""
    return None if obra is None else [obra]


def _donde(obra: Obra | None) -> str:
    return obra.nombre if obra else "todas las obras"
