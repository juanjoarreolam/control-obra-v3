"""La única pregunta de permisos de la app (ADR 0002).

    puede(usuario, accion, obra, autor=...)   -> bool
    exigir(usuario, accion, obra, autor=...)  -> None o PermissionDenied (para vistas)
    tiene(usuario, accion, obra)              -> bool, sin autor: para mostrar o dejar entrar
    filtrar(usuario, accion, consulta, campo="obra", sin_obra=False)
                                              -> la consulta, solo en las obras permitidas
    quienes_tienen(acciones, obra, excepto=None) -> [usuario], los activos con alguno en la obra
    titulares_del_rol(rol)                    -> [usuario], los activos con el rol en alguna obra

Toda vista, plantilla o consulta que dependa de quién es el usuario pregunta aquí; nada fuera de
este módulo lee roles ni asignaciones. Las reglas fijas viven aquí y no se pueden configurar:

- Nadie autoriza lo que creó, salvo dirección. De contratos con contratistas, estimaciones de
  subcontrato y conteos, nadie autoriza lo que creó, llenó o envió: su autor es una colección.
- Las facultades del administrador no dependen de roles ni dan acceso a obras.

`cuentas` no conoce el modelo `Obra` (es la capa más baja): la obra llega como instancia o como
id, y las asignaciones (usuario, rol, obra) las dan las fuentes que `obras` registra al arrancar
con `registrar_fuente_de_asignaciones` (los roles de un usuario) y `registrar_fuente_de_candidatos`
(para `quienes_tienen`, los de todos los usuarios activos con rol en una obra) y
`registrar_fuente_de_titulares` (para `titulares_del_rol`).

Cuándo se leen los roles asignados (spec #702):

    with ambito(): ...   # dentro, los de cada usuario se leen una vez
    caducar()            # borra lo leído en el ámbito en curso

- **Fuera de un ámbito** (el shell, un comando, una prueba que pregunta directo o con
  `RequestFactory`), cada pregunta los lee de la fuente.
- **Dentro de uno**, la primera pregunta por un usuario lee los suyos y las que siguen, por él,
  se contestan de memoria (por su pk: una petición puede preguntar por otros, como los avisos).
  `cuentas.middleware.PermisosDeLaPeticion` abre uno por petición, que cubre la vista y el
  pintado de su plantilla. Uno abierto dentro de otro sigue con la memoria del de afuera; al
  cerrarse el de afuera, se olvida.
- **`quienes_tienen`** lee de una vez los roles de todos los candidatos de la obra (todos los
  suyos, también los de otras obras) y, dentro de un ámbito, los deja en su memoria: lo que
  después se pregunte por ellos, en esa obra o en otra, no relee.
- **Caduca** al guardar o borrar una asignación y al guardar un rol, por donde sea (también el
  admin de Django): las señales que conectan `obras` y `cuentas` al arrancar llaman a
  `caducar`. Lo que cambie sin señales (un `update` o un `bulk_create` de asignaciones o de roles)
  no la borra. Lo que cambia otra petición se ve desde la siguiente.
"""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import NamedTuple

from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db.models import Q, QuerySet

from cuentas.acciones import AUTORIZACIONES, DEL_ADMINISTRADOR, DIRECCION, IMPLICITAS, Accion


class Asignacion(NamedTuple):
    """Lo que `cuentas.permisos` necesita saber de un rol asignado."""

    obra_id: int | None  # None: todas las obras, incluidas las futuras.
    clave_del_rol: str | None
    permisos: Iterable[str]


FuenteDeAsignaciones = Callable[[object], Iterable[Asignacion]]
# De una obra (instancia o id) y, si no es None, un usuario que no cuenta: cada usuario activo con
# algún rol en ella o en todas, con todos sus roles asignados (en cualquier obra).
FuenteDeCandidatos = Callable[[object, object], Iterable[tuple[object, list[Asignacion]]]]

# De un rol: los usuarios activos que lo tienen en alguna obra o en todas.
FuenteDeTitulares = Callable[[object], Iterable[object]]

_fuente: FuenteDeAsignaciones | None = None
_fuente_de_candidatos: FuenteDeCandidatos | None = None
_fuente_de_titulares: FuenteDeTitulares | None = None

# Lo leído en el ámbito en curso: los roles asignados de cada usuario, por su pk. None: fuera de
# un ámbito. Un `ContextVar` y no un global: cada hilo del servidor atiende su petición.
_leidos: ContextVar[dict[int, list["Asignacion"]] | None] = ContextVar(
    "roles_leidos_en_el_ambito", default=None
)


def registrar_fuente_de_asignaciones(fuente: FuenteDeAsignaciones) -> None:
    """La llama `obras` al arrancar: de dónde salen los roles asignados a un usuario."""
    global _fuente
    _fuente = fuente


def registrar_fuente_de_candidatos(fuente: FuenteDeCandidatos) -> None:
    """La llama `obras` al arrancar, junto a la de asignaciones: de dónde salen los usuarios con
    rol en una obra, con sus roles, para `quienes_tienen`."""
    global _fuente_de_candidatos
    _fuente_de_candidatos = fuente


def registrar_fuente_de_titulares(fuente: FuenteDeTitulares) -> None:
    """La llama `obras` al arrancar, junto a las otras dos: de dónde salen los usuarios que tienen
    un rol, para `titulares_del_rol`."""
    global _fuente_de_titulares
    _fuente_de_titulares = fuente


@contextmanager
def ambito() -> Iterator[None]:
    """Mientras dura, los roles asignados de cada usuario se leen la primera vez que se pregunta
    por él. Dentro de otro ámbito, sigue con la memoria del de afuera."""
    if _leidos.get() is not None:
        yield
        return
    abierto = _leidos.set({})
    try:
        yield
    finally:
        _leidos.reset(abierto)


def caducar(**_senal) -> None:
    """Borra lo leído en el ámbito en curso (fuera de uno no hay nada que borrar). Es también el
    receptor de las señales de los modelos de roles y asignaciones."""
    leidos = _leidos.get()
    if leidos is not None:
        leidos.clear()


def puede(usuario, accion: Accion, obra=None, *, autor=None) -> bool:
    """¿Puede `usuario` hacer `accion` en `obra`?

    `obra` es una instancia con `pk` o su id; las facultades del administrador no la usan. Para
    las autorizaciones hay que pasar `autor`: quien creó lo que se autoriza (un usuario o su pk) o,
    si lo que se autoriza tiene varios autores, una colección de ellos; quien está en ella no lo
    autoriza, salvo dirección. Vacío o None: `TypeError`.
    """
    accion = Accion(accion)
    if not getattr(usuario, "is_authenticated", False) or not usuario.is_active:
        return False
    if accion in DEL_ADMINISTRADOR:
        return usuario.es_administrador
    if obra is None:
        raise TypeError(f"«{accion.label}» se pregunta sobre una obra.")
    if accion in AUTORIZACIONES:
        autores = _pks_de_los_autores(autor)
        if not autores:
            raise TypeError(f"«{accion.label}» exige autor: nadie autoriza lo que creó.")

    obra_id = getattr(obra, "pk", obra)
    asignaciones = [a for a in _asignaciones(usuario) if a.obra_id in (None, obra_id)]
    if accion in IMPLICITAS:
        return bool(asignaciones)
    if not any(accion in a.permisos for a in asignaciones):
        return False
    if accion in AUTORIZACIONES and usuario.pk in autores:
        return any(a.clave_del_rol == DIRECCION for a in asignaciones)
    return True


def _pks_de_los_autores(autor) -> set:
    """Los pks de `autor`: un usuario, un pk o una colección de ellos (sin los None)."""
    if autor is None:
        return set()
    if hasattr(autor, "pk") or not isinstance(autor, Iterable) or isinstance(autor, str):
        return {getattr(autor, "pk", autor)}  # un usuario (también el de la petición) o su pk
    return {getattr(uno, "pk", uno) for uno in autor if uno is not None}


def exigir(usuario, accion: Accion, obra=None, *, autor=None) -> None:
    """Como `puede`, pero para vistas: sin permiso responde 403."""
    if not puede(usuario, accion, obra, autor=autor):
        raise PermissionDenied


def tiene(usuario, accion: Accion, obra) -> bool:
    """¿Tiene `usuario` el permiso `accion` en `obra`?

    No aplica la regla de autorizar lo propio; para mostrar o dejar entrar, nunca para autorizar
    (eso es `puede(..., autor=...)`). A inactivos y anónimos los trata como `filtrar`.
    """
    obra_id = getattr(obra, "pk", obra)
    return any(o in (None, obra_id) for o in _obras_con_el_permiso(usuario, accion))


def filtrar(
    usuario, accion: Accion, consulta: QuerySet, campo: str = "obra", *, sin_obra: bool = False
) -> QuerySet:
    """`consulta` reducida a las obras donde `usuario` puede `accion`.

    `campo` es la ruta a la obra desde el modelo de la consulta (`"obra"`, `"requisicion__obra"`,
    o `"pk"` si la consulta es de obras). Con `sin_obra`, también las filas que no son de ninguna
    obra (`campo` vacío), si `usuario` puede `accion` en alguna: en la misma consulta. No aplica la
    regla de autorizar lo propio: esa se pregunta con `puede(..., autor=...)` registro por
    registro.
    """
    obras = _obras_con_el_permiso(usuario, accion)
    if None in obras:
        return consulta
    en_sus_obras = Q(**{f"{campo}__in": obras})
    if sin_obra and obras:
        return consulta.filter(en_sus_obras | Q(**{f"{campo}__isnull": True}))
    return consulta.filter(en_sus_obras)


def quienes_tienen(acciones: Iterable[Accion], obra, *, excepto=None) -> list:
    """Los usuarios activos que tienen alguno de los permisos de rol `acciones` en `obra`
    (instancia o id), por su pk: la pregunta de `tiene` al revés, sin la regla de autorizar lo
    propio. Deja fuera a `excepto`: ni cuenta ni se leen sus roles.

    Lee en una consulta los roles de todos los candidatos (los usuarios activos con algún rol en
    la obra o en todas); dentro de un ámbito, quedan en su memoria."""
    acciones = [_de_rol(accion) for accion in acciones]
    if not acciones:
        return []
    if _fuente_de_candidatos is None:
        raise ImproperlyConfigured("Ninguna app registró la fuente de candidatos de una obra.")
    obra_id = getattr(obra, "pk", obra)
    leidos = _leidos.get()
    quienes = []
    for usuario, asignaciones in _fuente_de_candidatos(obra_id, getattr(excepto, "pk", excepto)):
        if leidos is not None:
            leidos[usuario.pk] = asignaciones
        if any(_obras_de(asignaciones, accion) & {None, obra_id} for accion in acciones):
            quienes.append(usuario)
    return sorted(quienes, key=lambda usuario: usuario.pk)


def titulares_del_rol(rol) -> list:
    """Los usuarios activos que tienen `rol` en alguna obra o en todas, por su pk. Lo pregunta
    `cuentas.roles` antes de quitarle permisos a un rol: siempre lee de la fuente."""
    if _fuente_de_titulares is None:
        raise ImproperlyConfigured("Ninguna app registró la fuente de titulares de un rol.")
    return list(_fuente_de_titulares(rol))


def _obras_con_el_permiso(usuario, accion: Accion) -> set[int | None]:
    """Las obras (pks; None es todas) donde `usuario` tiene el permiso de rol `accion`, sin la
    regla del autor. Ninguna para inactivos y anónimos; `TypeError` si es una facultad
    del administrador, que no depende de la obra."""
    accion = _de_rol(accion)
    if not getattr(usuario, "is_authenticated", False) or not usuario.is_active:
        return set()
    return _obras_de(_asignaciones(usuario), accion)


def _de_rol(accion: Accion) -> Accion:
    """`accion` como `Accion`; `TypeError` si es una facultad del administrador, que no depende
    de la obra."""
    accion = Accion(accion)
    if accion in DEL_ADMINISTRADOR:
        raise TypeError(f"«{accion.label}» no depende de la obra: pregunta con puede().")
    return accion


def _obras_de(asignaciones: Iterable[Asignacion], accion: Accion) -> set[int | None]:
    """Las obras (pks; None es todas) donde esas asignaciones dan `accion`: cualquier rol, si es
    implícita."""
    return {a.obra_id for a in asignaciones if accion in IMPLICITAS or accion in a.permisos}


def _asignaciones(usuario) -> list[Asignacion]:
    if _fuente is None:
        raise ImproperlyConfigured("Ninguna app registró la fuente de asignaciones de roles.")
    leidos = _leidos.get()
    if leidos is None:
        return list(_fuente(usuario))
    if usuario.pk not in leidos:
        leidos[usuario.pk] = list(_fuente(usuario))
    return leidos[usuario.pk]
