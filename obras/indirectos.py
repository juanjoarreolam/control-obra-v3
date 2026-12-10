"""El % de indirectos de la obra (spec #36, ADR 0030): de 0 a 100 con dos decimales, y 0 en una
obra que no lo ha fijado. El total de la bolsa de indirectos (el % sobre el importe de Opus de la
obra sin la bolsa de la obra) lo lee `pagos.bolsa_de_indirectos`, que conoce el presupuesto.

    fijar(quien, obra, porcentaje)   # con «Fijar el % de indirectos» en esa obra; si no, 403

Lo fija quien tiene el permiso en esa obra, y aquí se vuelve a preguntar: la pantalla (la casa de
la obra) no es la única puerta. Un % fuera de 0 a 100, con más de dos decimales o vacío es un
`ValidationError`, y el que tenía la obra no cambia: para quitarlo se escribe 0."""

from django.core.exceptions import PermissionDenied

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra

_CAMPO = Obra._meta.get_field("porcentaje_de_indirectos")


def fijar(quien, obra: Obra, porcentaje) -> None:
    if not puede(quien, Accion.FIJAR_INDIRECTOS, obra):
        raise PermissionDenied
    obra.porcentaje_de_indirectos = _CAMPO.clean(porcentaje, obra)
    obra.save(update_fields=["porcentaje_de_indirectos"])
