"""El filtro de empresa de Pagos: una empresa, «Sin empresa» o todas.

    SIN_EMPRESA                                  # junta los contratos que aún no la tienen
    de_la_empresa(consulta, empresa, campo="empresa") -> QuerySet

«Sin empresa» se pide como `?empresa=sin` (su `pk`), para que la plantilla lo pinte como una
empresa más. Los pedidos siempre llevan empresa: con «Sin empresa» no traen nada.
"""

from django.db.models import QuerySet


class SinEmpresa:
    """La opción «Sin empresa» del filtro: hay una sola, `SIN_EMPRESA`."""

    pk = "sin"
    nombre = "Sin empresa"

    def __str__(self) -> str:
        return self.nombre

    def __repr__(self) -> str:
        return "SIN_EMPRESA"


SIN_EMPRESA = SinEmpresa()


def de_la_empresa(consulta: QuerySet, empresa, campo: str = "empresa") -> QuerySet:
    """Lo de `consulta` de `empresa` (por su `campo`, una relación o una anotación con su pk): sin
    ella, todo; con `SIN_EMPRESA`, lo que no tiene."""
    if empresa is None:
        return consulta
    if empresa is SIN_EMPRESA:
        return consulta.filter(**{f"{campo}__isnull": True})
    return consulta.filter(**{campo: empresa.pk})
