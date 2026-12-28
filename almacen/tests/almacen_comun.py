"""Ayudante de las pruebas con un almacén que surte a varias obras."""

from almacen import almacenes
from almacen.models import Almacen, ObraDelAlmacen


def compartir(obra, *otras) -> Almacen:
    """El almacén de `obra` surte también a `otras`: mueve su liga a mano, antes de que tengan
    movimientos (con historia, ninguna obra cambia de almacén)."""
    almacen = almacenes.de(obra)
    ObraDelAlmacen.objects.filter(obra__in=otras).update(almacen=almacen)
    return almacen
