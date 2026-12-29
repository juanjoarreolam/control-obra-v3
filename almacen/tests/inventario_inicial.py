"""Ayudantes de las pruebas del inventario inicial. `hacer_inventario_inicial`, para las que
necesitan uno ya hecho: quien lo capturó lo termina y, si quedó por autorizar, lo autoriza Dirección
de la obra (una cuenta propia de las pruebas, que no es nadie de los escenarios).
`con_precios_previos`, para las que necesitan compras previas."""

from contextlib import contextmanager
from decimal import Decimal

from django.contrib.auth import get_user_model

from almacen import conteos
from almacen.models import Conteo, EstadoDeConteo
from obras.tests.utiles import asignar, crear_usuario

DIRECCION = "direccion-del-inventario-inicial"


def hacer_inventario_inicial(quien, conteo: Conteo) -> Conteo:
    """Termina el inventario inicial `conteo` como `quien` y, si quedó por autorizar, lo
    autoriza Dirección de su obra. Lo devuelve ya autorizado (o cerrado, sin diferencias)."""
    conteos.terminar(quien, conteo)
    if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        conteos.autorizar(direccion_de(conteo.obra), conteo)
        conteo.refresh_from_db()
    return conteo


@contextmanager
def con_precios_previos(precios: dict | None = None):
    """Doble de las compras previas, que viven en `compras`, arriba de `almacen`: de cada insumo de
    `precios` ({Insumo: precio}), su obra compró antes una unidad de Opus a ese precio. Da
    `precios`, que se puede llenar después."""
    precios = {} if precios is None else precios

    def fuente(obras):
        return {
            (insumo.obra_id, insumo.clave): conteos.ComprasPrevias(Decimal(1), precio)
            for insumo, precio in precios.items()
            if insumo.obra_id in obras
        }

    anterior = conteos.registrar_compras_previas(fuente)
    try:
        yield precios
    finally:
        conteos.registrar_compras_previas(anterior)


def direccion_de(obra):
    """La cuenta de Dirección de las pruebas, con ese rol en `obra`."""
    usuario = get_user_model().objects.filter(username=DIRECCION).first() or crear_usuario(
        DIRECCION
    )
    if not usuario.asignaciones.filter(obra=obra, rol__clave="direccion").exists():
        asignar(usuario, "direccion", obra)
    return usuario
