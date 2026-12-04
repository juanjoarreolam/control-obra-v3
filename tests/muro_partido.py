"""Un muro partido en sus tres conceptos para las pruebas de cualquier app (ADR 0018). Vive en
la raíz y no en las pruebas de una app para que lo usen también las que no dependen de ella
(almacén y compras no dependen de avance)."""

import dataclasses

from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Presupuesto
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCEPTOS_DEL_MURO,
    CONCRETO,
    MALLA,
    concepto_del_muro,
    prototipo_de_muros,
    renglon_de_opus,
)


@dataclasses.dataclass(frozen=True)
class MuroPartido:
    """«MURO N1» de `prototipo_de_muros` partido en sus tres conceptos (ADR 0018): el molde (la
    cimbra, $97 mil en cada edificio, mano de obra), el fierro (la malla, $133 mil) y el colado
    (el concreto, $215 mil), cada uno una posición replicada en cada lote. «MURO N2» ($222.5 mil
    por edificio) queda sin partida."""

    presupuesto: Presupuesto
    molde: vigente.Posicion
    fierro: vigente.Posicion
    colado: vigente.Posicion

    @property
    def los_tres(self) -> list[vigente.Posicion]:
        return [self.molde, self.fierro, self.colado]

    def en(self, posicion: vigente.Posicion, edificio: int) -> PartidaDeControl:
        """La partida de la posición en el lote «Entrega de Edificio `edificio`»."""
        lote = f"Entrega de Edificio {edificio}"
        return next(p for p in posicion.partidas if p.lote.nombre == lote)


def muro_partido(obra, control, edificios: int = 2) -> MuroPartido:
    """Publica `prototipo_de_muros(obra, edificios)` y control de obra elige los tres conceptos
    de «MURO N1» en la rama modelo (Edificio 1), que se replican en los demás."""
    presupuesto = prototipo_de_muros(obra, edificios=edificios)
    conceptos = [concepto_del_muro(1, 1, cual) for cual in (CIMBRA, MALLA, CONCRETO)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos])
    por_nombre = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    molde, fierro, colado = (
        por_nombre[f"MURO N1 › {CONCEPTOS_DEL_MURO[cual]}"] for cual in (CIMBRA, MALLA, CONCRETO)
    )
    return MuroPartido(presupuesto, molde, fierro, colado)
