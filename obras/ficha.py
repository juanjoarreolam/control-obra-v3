"""Ficha de la obra: qué impide cambiar el día de inicio de su semana y su fecha de corte.

    usos_de_la_semana(obra) -> [str]                       # p. ej. ["actividades programadas"]
    registrar_usos_de_la_semana(nombre, fuente)            # otra app: la obra ya usa su semana
    usos_de_la_fecha_de_corte(obra) -> [str]               # p. ej. ["compras previas"]
    registrar_usos_de_la_fecha_de_corte(nombre, fuente)    # otra app: la obra ya usa su corte

El día de inicio de semana (`Obra.inicio_de_semana`) se cambia solo mientras la obra no tenga
actividades programadas (ADR 0008, enmienda), nóminas semanales (ADR 0015) ni una requisición
propuesta viva (#409). La fecha de corte (`Obra.fecha_de_corte`) se cambia solo mientras la obra
no tenga saldo inicial de avance, abierto o cerrado, ni compras previas (#287); la nómina previa
no la fija, porque guarda su propia fecha. Todas viven arriba de `obras` en las capas:
`programa`, `nomina`, `avance` y `compras` registran en su `AppConfig.ready` una fuente
`fuente(obra) -> bool` que dice si la obra ya usa su semana o su fecha de corte. El nombre de la
fuente sale en el mensaje de rechazo del formulario.
"""

from collections.abc import Callable

from obras.models import Obra

FuenteDeUsos = Callable[[Obra], bool]

_fuentes_de_la_semana: dict[str, FuenteDeUsos] = {}
_fuentes_de_la_fecha_de_corte: dict[str, FuenteDeUsos] = {}


def _registrar(
    fuentes: dict[str, FuenteDeUsos], nombre: str, fuente: FuenteDeUsos | None
) -> FuenteDeUsos | None:
    anterior = fuentes.pop(nombre, None)
    if fuente is not None:
        fuentes[nombre] = fuente
    return anterior


def _usos(fuentes: dict[str, FuenteDeUsos], obra: Obra) -> list[str]:
    return [nombre for nombre, fuente in sorted(fuentes.items()) if fuente(obra)]


def registrar_usos_de_la_semana(nombre: str, fuente: FuenteDeUsos | None) -> FuenteDeUsos | None:
    """Declara qué impide cambiar el día de inicio, p. ej. `"actividades programadas"`. `None` la
    quita. Devuelve la fuente que había con ese nombre."""
    return _registrar(_fuentes_de_la_semana, nombre, fuente)


def usos_de_la_semana(obra: Obra) -> list[str]:
    """Los nombres de lo que la obra ya tiene sobre su semana; vacío si el día se cambia."""
    return _usos(_fuentes_de_la_semana, obra)


def registrar_usos_de_la_fecha_de_corte(
    nombre: str, fuente: FuenteDeUsos | None
) -> FuenteDeUsos | None:
    """Declara qué impide cambiar la fecha de corte, p. ej. `"compras previas"`. `None` la
    quita. Devuelve la fuente que había con ese nombre."""
    return _registrar(_fuentes_de_la_fecha_de_corte, nombre, fuente)


def usos_de_la_fecha_de_corte(obra: Obra) -> list[str]:
    """Los nombres de lo que la obra ya tiene sobre su fecha de corte; vacío si se cambia."""
    return _usos(_fuentes_de_la_fecha_de_corte, obra)
