"""Alta y cambios de roles, con su historial de cambios."""

from django.db import transaction

from cuentas import historial
from cuentas.acciones import Accion, agrupar_permisos, resumir_permisos
from cuentas.models import Rol


def con_sus_modulos() -> list[Rol]:
    """Los roles para la lista de roles, cada uno con `modulos`: los grupos del editor en que
    tiene permisos y sus niveles (`resumir_permisos`), y `cuantos_permisos`: los suyos que el
    editor ofrece hoy, las casillas que le marca. Los dos salen de la misma agrupación."""
    lista = list(Rol.objects.all())
    for rol in lista:
        agrupados = agrupar_permisos(rol.permisos)
        rol.modulos = resumir_permisos(agrupados)
        rol.cuantos_permisos = sum(len(acciones) for _, acciones in agrupados)
    return lista


@transaction.atomic
def crear_rol(quien, *, nombre: str, permisos: list[str]) -> Rol:
    rol = Rol(nombre=nombre, permisos=sorted(permisos))
    rol.full_clean()
    rol.save()
    historial.registrar(
        quien,
        f"{historial.creo_el_rol(rol.nombre)} con: {_etiquetas(rol.permisos) or 'ningún permiso'}.",
        detalle={"rol": rol.nombre, "permisos": rol.permisos},
    )
    return rol


@transaction.atomic
def cambiar_rol(quien, rol: Rol, *, nombre: str, permisos: list[str]) -> None:
    actual = Rol.objects.select_for_update(of=("self",)).get(pk=rol.pk)
    agrego = sorted(set(permisos) - set(actual.permisos))
    quito = sorted(set(actual.permisos) - set(permisos))
    if nombre == actual.nombre and not agrego and not quito:
        return
    partes = []
    if nombre != actual.nombre:
        partes.append(historial.cambio_de_nombre(actual.nombre, nombre))
    if agrego:
        partes.append(f"agregó {_etiquetas(agrego)}")
    if quito:
        partes.append(f"quitó {_etiquetas(quito)}")
    anterior = actual.nombre
    actual.nombre, actual.permisos = nombre, sorted(permisos)
    actual.full_clean()
    actual.save()
    historial.registrar(
        quien,
        f"{historial.cambio_el_rol(anterior)}: {'; '.join(partes)}.",
        detalle={"rol": anterior, "nombre": nombre, "agrego": agrego, "quito": quito},
    )


def _etiquetas(permisos) -> str:
    return ", ".join(Accion(p).label for p in permisos)
