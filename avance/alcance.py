"""El alcance de los contratos con contratistas visto desde `avance` (ADR 0003): de qué
contratista es cada partida de control × lote.

    registrar_fuente_de_alcance(fuente) -> la anterior (None si no había)
    contratistas(cargos) -> {(partida, lote): Contratista} # solo las que tienen uno

`avance` no conoce los contratos con contratistas (están en una capa de arriba): las respuestas
las da la fuente que `subcontratos` registra al arrancar. Sin fuente registrada todo es de mano
de obra propia: la captura pide el maistro mayor de lo que no es de un contratista (#233). Un
cargo es una partida (su lote de hoy) o un par `(partida, lote)` (fila o pk; None sin lotes),
como en `avance.capturas`.
"""

from collections.abc import Mapping
from typing import Protocol

from cuentas.models import Contratista
from presupuesto import vigente

Par = tuple[int, int | None]


class FuenteDeAlcance(Protocol):
    def contratistas(self, pares: set[Par]) -> Mapping[Par, Contratista]:
        """De esos pares, los que están en el alcance vigente de algún contrato, con su
        contratista."""


_fuente: FuenteDeAlcance | None = None


def registrar_fuente_de_alcance(fuente: FuenteDeAlcance | None) -> FuenteDeAlcance | None:
    """La llama `subcontratos` al arrancar (y una prueba, para poner una falsa y restaurar la
    anterior, que devuelve)."""
    global _fuente
    anterior, _fuente = _fuente, fuente
    return anterior


def contratistas(cargos) -> dict[Par, Contratista]:
    pares = {vigente.par_de_pk(cargo) for cargo in cargos}
    if _fuente is None or not pares:
        return {}
    return dict(_fuente.contratistas(pares))
