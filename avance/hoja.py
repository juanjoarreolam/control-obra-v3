"""La hoja de avance de un lote (en urbanización, del presupuesto): lo que pinta la pantalla de
captura.

    de(presupuesto, lote=None) -> Hoja
    con_avance(lote) -> bool

Las partidas vigentes del lote van en el orden del presupuesto, agrupadas por etiqueta de
ubicación (cada grupo donde sale la primera vez; sin etiqueta, todo el edificio), con su paso
de hoy, la instantánea de su última captura si se hizo en cantidad, y si se captura
(`avance.reglas`). Aparte, en solo lectura, las que tienen avance en este
lote y ya no son de él: retiradas, o movidas a otro lote o fuera de los lotes por una versión
nueva. En un lote retirado nada se captura.
"""

from dataclasses import dataclass

from django.db.models import Q

from avance import capturas, reglas
from avance.models import CapturaDeAvance
from presupuesto import vigente
from presupuesto.agrupar import Grupo, por_etiqueta
from presupuesto.models import Lote, PartidaDeControl, Presupuesto


@dataclass
class PartidaEnLaHoja:
    """Una partida de la hoja con su paso de hoy en el lote, con qué medida se capturó la última
    vez (`instantanea`, None si no fue en cantidad) y, si no se captura, por qué."""

    partida: PartidaDeControl
    lote: Lote | None  # el de la captura (el de la hoja)
    paso: int
    solo_lectura: str = ""  # por qué no se captura; vacío si se captura
    instantanea: reglas.Instantanea | None = None

    @property
    def capturable(self) -> bool:
        return not self.solo_lectura


@dataclass
class Hoja:
    presupuesto: Presupuesto
    lote: Lote | None
    lote_retirado: bool
    grupos: list[Grupo]  # de `PartidaEnLaHoja`, por etiqueta (`agrupar.por_etiqueta`)
    otras: list[PartidaEnLaHoja]  # con avance aquí y que ya no son de aquí, en solo lectura
    presupuesto_con_partidas: bool  # sin ninguna, se habla con control de obra

    @property
    def filas(self) -> list[PartidaEnLaHoja]:
        return [fila for grupo in self.grupos for fila in grupo.filas]

    @property
    def capturables(self) -> list[PartidaEnLaHoja]:
        return [fila for fila in self.filas if fila.capturable]

    def fila(self, partida) -> PartidaEnLaHoja | None:
        """La de la partida en esta hoja (también en solo lectura); None si no está."""
        return next((f for f in self.filas + self.otras if f.partida.pk == partida.pk), None)


def con_avance(lote: Lote) -> bool:
    """¿Tiene el lote alguna captura? Un lote retirado con avance sigue teniendo hoja."""
    return CapturaDeAvance.objects.filter(lote=lote).exists()


def de(presupuesto: Presupuesto, lote: Lote | None = None) -> Hoja:
    lote_pk = lote.pk if lote else None
    con_avance = set(
        CapturaDeAvance.objects.filter(lote=lote_pk, partida__presupuesto=presupuesto).values_list(
            "partida", flat=True
        )
    )
    # Las del lote o con avance en él, sin leerlas aparte: sin lotes son todas, y se leen una vez.
    de_la_hoja = Q(lote=lote_pk) | Q(pk__in=con_avance)
    vigentes = vigente.partidas(
        presupuesto, solo=PartidaDeControl.objects.filter(de_la_hoja, presupuesto=presupuesto)
    )
    retiradas = list(vigente.partidas_retiradas(presupuesto).filter(de_la_hoja))
    lote_retirado = lote is not None and not vigente.lotes(presupuesto, solo=[lote])
    suyas = [p for p in vigentes if p.lote_id == lote_pk]
    ya_no = [p for p in retiradas if p.lote_id == lote_pk]
    movidas = [p for p in vigentes if p.pk in con_avance and p.lote_id != lote_pk]
    ya_no += [p for p in retiradas if p.pk in con_avance and p.lote_id != lote_pk]
    por_que_no = reglas.por_que_no(presupuesto.obra, [(p, lote_pk) for p in suyas])
    ultimas = capturas.ultimas([(p, lote_pk) for p in suyas + movidas + ya_no])

    def fila(partida, solo_lectura="") -> PartidaEnLaHoja:
        paso, instantanea = ultimas[(partida.pk, lote_pk)]
        return PartidaEnLaHoja(partida, lote, paso, solo_lectura, instantanea)

    def capturable(partida) -> PartidaEnLaHoja:
        motivo = por_que_no[(partida, lote_pk)]
        return fila(partida, motivo.value if motivo else "")

    grupos = por_etiqueta(
        [capturable(p) for p in suyas], presupuesto, etiqueta=lambda f: f.partida.etiqueta
    )
    otras = [fila(p, reglas.donde_esta_hoy(reglas.motivo_en_un_lote_ajeno(p), p)) for p in movidas]
    otras += [fila(p, "retirada") for p in ya_no]
    con_partidas = bool(vigentes) or bool(vigente.cuantas_partidas(presupuesto))
    return Hoja(presupuesto, lote, lote_retirado, grupos, otras, con_partidas)
