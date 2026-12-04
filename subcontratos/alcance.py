"""Qué partida de control × lote es de qué contrato con contratista (ADR 0003): lo que `avance`
(y, por él, el programa) pregunta por su fuente de alcance (`avance.alcance`).

    de_quien(cargos) -> {(partida, lote): ContratoConContratista}   # solo las que tienen uno
    FUENTE                                               # la que `subcontratos` registra en
                                                         # `avance` al arrancar

Solo cuenta el alcance **vigente**: el de un contrato autorizado, sin lo que un cambio quitó. Un
borrador o un contrato por autorizar no le da nada a nadie.
"""

from avance import alcance as de_avance
from presupuesto import vigente
from subcontratos.models import ContratoConContratista, PartidaDelAlcance

Par = tuple[int, int | None]


def de_quien(cargos) -> dict[Par, ContratoConContratista]:
    pares = {vigente.par_de_pk(cargo) for cargo in cargos}
    if not pares:
        return {}
    filas = PartidaDelAlcance.objects.filter(
        vigente=True, partida__in={partida for partida, _ in pares}
    ).select_related("renglon__contrato__contratista")
    return {
        (f.partida_id, f.lote_id): f.renglon.contrato
        for f in filas
        if (f.partida_id, f.lote_id) in pares
    }


class _Fuente:
    """La fuente de alcance de `avance` (`avance.alcance.FuenteDeAlcance`)."""

    def contratistas(self, pares: set[Par]) -> dict:
        return {par: contrato.contratista for par, contrato in de_quien(pares).items()}


FUENTE = _Fuente()


def registrar() -> None:
    """La llama `SubcontratosConfig.ready`."""
    de_avance.registrar_fuente_de_alcance(FUENTE)
