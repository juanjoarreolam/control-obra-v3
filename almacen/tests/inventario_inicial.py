"""Ayudante de las pruebas que necesitan un inventario inicial ya hecho: quien lo capturó lo
termina y, si quedó por autorizar, lo autoriza Dirección de la obra (una cuenta propia de las
pruebas, que no es nadie de los escenarios). Y un doble de las compras previas, que da `compras`,
arriba de `almacen`."""

import contextlib
from decimal import Decimal

from django.contrib.auth import get_user_model

from almacen import conteos, reparto
from almacen.models import Conteo, EstadoDeConteo
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.models import Insumo

DIRECCION = "direccion-del-inventario-inicial"


def hacer_inventario_inicial(quien, conteo: Conteo) -> Conteo:
    """Termina el inventario inicial `conteo` como `quien` y, si quedó por autorizar, lo
    autoriza Dirección de su obra. Lo devuelve ya autorizado (o cerrado, sin diferencias)."""
    conteos.terminar(quien, conteo)
    if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        conteos.autorizar(direccion_de(conteo.obra), conteo)
        conteo.refresh_from_db()
    return conteo


def direccion_de(obra):
    """La cuenta de Dirección de las pruebas, con ese rol en `obra`."""
    usuario = get_user_model().objects.filter(username=DIRECCION).first() or crear_usuario(
        DIRECCION
    )
    if not usuario.asignaciones.filter(obra=obra, rol__clave="direccion").exists():
        asignar(usuario, "direccion", obra)
    return usuario


@contextlib.contextmanager
def con_compras_previas(precios: dict[int, Decimal]):
    """Las compras previas son una sola unidad de cada insumo de `precios` ({pk: su precio}), que se
    puede seguir llenando adentro. Con cantidades distintas, en las pruebas de `compras`."""

    def fuente(obras):
        comprados = Insumo.objects.filter(pk__in=precios, obra__in=obras)
        return {
            (i.obra_id, i.clave): reparto.Comprado(precios[i.pk], Decimal(1)) for i in comprados
        }

    anterior = reparto.registrar_lo_comprado_antes(fuente)
    try:
        yield precios
    finally:
        reparto.registrar_lo_comprado_antes(anterior)
