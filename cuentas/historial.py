"""Historial de cambios: quién dio, quitó o cambió usuarios, roles y permisos (y, más adelante,
quién autorizó qué), y cuándo. Es permanente: solo se agrega."""

from cuentas.acciones import agrupar_permisos
from cuentas.models import Cambio


def registrar(quien, descripcion: str, *, usuario=None, detalle: dict | None = None) -> Cambio:
    """Agrega un renglón al historial. `usuario` es el afectado, si lo hay."""
    return Cambio.objects.create(
        quien=quien, usuario=usuario, descripcion=descripcion, detalle=detalle or {}
    )


# Las listas de permisos que deja el historial de un rol (`cuentas.roles`): su clave en el
# detalle, la del atributo de la pantalla y su verbo.
_LISTAS_DE_PERMISOS = (
    ("permisos", "con", "Con"),
    ("agrego", "agrego", "Agregó"),
    ("quito", "quito", "Quitó"),
)


def es_de_un_rol(cambio: Cambio) -> bool:
    """¿Es el alta o el cambio de un rol, con sus permisos en el detalle?"""
    detalle = cambio.detalle or {}
    return "rol" in detalle and any(lista in detalle for lista, _, _ in _LISTAS_DE_PERMISOS)


def permisos_del_cambio(cambio: Cambio) -> list[tuple[str, str, list]]:
    """Los permisos del alta o el cambio de un rol en los grupos que el editor ofrece hoy:
    `[(clave, verbo, [(grupo, [acciones])]), ...]`, sin las listas vacías.

    Se leen del detalle guardado, que no cambia: lo que ya salió del catálogo, o el editor no
    ofrece hoy (los del cobro al cliente, apagado), se omite."""
    if not es_de_un_rol(cambio):
        return []
    return [
        (clave, verbo, grupos)
        for lista, clave, verbo in _LISTAS_DE_PERMISOS
        if (grupos := agrupar_permisos(cambio.detalle.get(lista) or []))
    ]


def creo_el_rol(nombre: str) -> str:
    """El principio del renglón del alta de un rol (`cuentas.roles` le agrega sus permisos)."""
    return f"Creó el rol {nombre}"


def cambio_el_rol(anterior: str) -> str:
    """El principio del renglón del cambio de un rol (`cuentas.roles` le agrega qué cambió)."""
    return f"Cambió el rol {anterior}"


def cambio_de_nombre(anterior: str, nombre: str) -> str:
    return f"nombre {anterior} → {nombre}"


def titulo_del_cambio(cambio: Cambio) -> str:
    """El renglón del alta o el cambio de un rol sin sus permisos, que van aparte en grupos: el
    mismo principio que guarda `cuentas.roles` (`creo_el_rol`, `cambio_el_rol`)."""
    detalle = cambio.detalle
    if "permisos" in detalle:
        return creo_el_rol(detalle["rol"])
    titulo = cambio_el_rol(detalle["rol"])
    if detalle.get("nombre", detalle["rol"]) != detalle["rol"]:
        titulo += f": {cambio_de_nombre(detalle['rol'], detalle['nombre'])}"
    return titulo
