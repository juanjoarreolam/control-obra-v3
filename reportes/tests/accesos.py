"""La matriz rol × pantalla de los reportes sobre una sola obra: cada rol entra a cada pantalla y
la prueba junta los casos que no responden lo esperado, para reportarlos todos de una vez."""

from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_usuario


def con_el_rol(clave: str | None, obra):
    """Un usuario con el rol de serie `clave` en `obra`; con None, sin ningún rol."""
    usuario = crear_usuario(f"con-{clave or 'ningun-rol'}")
    if clave:
        asignar(usuario, clave, obra)
    return usuario


def con_ver_reportes_y_sin_ver_costos(obra):
    rol = Rol.objects.create(
        clave="solo-reportes", nombre="Solo reportes", permisos=["reportes.ver"]
    )
    usuario = crear_usuario("solo-reportes")
    asignar_rol(crear_administrador(), usuario, rol, obra)
    return usuario


def fallas(client, quienes: dict, pantallas: dict) -> list[str]:
    """`quienes`: {rol: (usuario, código esperado)}; `pantallas`: {vista: url}. Un renglón por
    cada rol y vista que no responde su código."""
    fallas = []
    for rol, (usuario, esperado) in quienes.items():
        client.force_login(usuario)
        for vista, url in pantallas.items():
            codigo = client.get(url).status_code
            if codigo != esperado:
                fallas.append(f"{rol} en {vista}: llegó {codigo}, se esperaba {esperado}")
    return fallas
