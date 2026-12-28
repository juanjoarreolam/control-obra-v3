"""Alta y cambios de roles, con su historial de cambios.

Regla fija (ADR 0004): quitarle permisos a un rol que tiene un superusuario o un usuario staff
activo lo hace solo un superusuario, como cambiar sus roles (`cuentas.usuarios`). Agregarle
permisos o cambiarle el nombre lo puede cualquier administrador.

Agregarle una autorización a un rol avisa a dirección (`autorizaciones_agregadas`, ADR 0002).
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.dispatch import Signal

from cuentas import historial, usuarios
from cuentas import permisos as permisos_de_la_app
from cuentas.acciones import AUTORIZACIONES, Accion, agrupar_permisos, resumir_permisos
from cuentas.lo_mostrado import lo_que_queda
from cuentas.models import Rol

SOLO_SUPERUSUARIOS_QUITAN = (
    "Ese rol lo tiene un superusuario o un usuario staff: solo un superusuario le quita permisos."
)

# Se envía dentro de la transacción de `cambiar_rol`, con `quien`, `rol` (ya guardado) y
# `agregadas` (las autorizaciones nuevas, `AUTORIZACIONES`): `obras` la conecta al arrancar para
# avisar a dirección de las obras donde está asignado (`cuentas` no conoce las obras). Con `send`:
# si el aviso falla, el rol no cambia.
autorizaciones_agregadas = Signal()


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
def cambiar_rol(
    quien, rol: Rol, *, nombre: str, permisos: list[str], mostrado: dict | None = None
) -> Rol:
    """Cambia el rol y lo devuelve como quedó. Con lo `mostrado` en la pantalla, solo lo que
    cambió quien la envía (`cuentas.lo_mostrado`): los permisos que marcó o desmarcó, y el nombre si
    lo tocó; `Cambiaron`, sin cambiar nada, si otro cambió el nombre mientras tanto."""
    actual = Rol.objects.select_for_update(of=("self",)).get(pk=rol.pk)
    queda = lo_que_queda(
        mostrado,
        {"nombre": nombre, "permisos": permisos},
        {"nombre": actual.nombre, "permisos": actual.permisos},
    )
    nombre, permisos = queda["nombre"], queda["permisos"]
    agrego = sorted(set(permisos) - set(actual.permisos))
    quito = sorted(set(actual.permisos) - set(permisos))
    if nombre == actual.nombre and not agrego and not quito:
        return actual
    if quito and not all(
        usuarios.puede_cambiar(quien, titular)
        for titular in permisos_de_la_app.titulares_del_rol(actual)
    ):
        raise ValidationError(SOLO_SUPERUSUARIOS_QUITAN)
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
    autorizaciones = [Accion(p) for p in agrego if p in AUTORIZACIONES]
    if autorizaciones:
        autorizaciones_agregadas.send(
            sender=cambiar_rol, quien=quien, rol=actual, agregadas=autorizaciones
        )
    return actual


def _etiquetas(permisos) -> str:
    return ", ".join(Accion(p).label for p in permisos)
