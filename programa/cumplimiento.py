"""Cumplimiento semanal (ADR 0013): qué parte de las actividades programadas de una semana
congelada alcanzó su paso esperado.

    semanas(obra, hoy=None) -> [Semana]   # las congeladas con actividades, la más reciente primero
    de_la_obra(obra, semana, *, etapa=None, manzana=None)               -> DeLaObra
    del_presupuesto(presupuesto, semana, *, etapa=None, manzana=None)   -> DelPresupuesto
    del_lote(presupuesto, lote, semana)                                 -> DelLote
    por_grupo(grupos)                                                   -> [DelGrupo]
    Cumplimiento(cumplidas, programadas, espera=False).porcentaje
    AL_CIERRE_DEL_SALDO                 -> el aviso, mientras el saldo inicial está abierto

Una actividad se cumple si la partida alcanzó en ese lote el paso esperado con capturas de fecha
dentro de la semana o antes (`avance.capturas.pasos`): toda captura cuenta desde que se guarda,
así que el cumplimiento queda fijo al terminar la semana, sin día definitivo (ADR 0013,
enmienda del 2026-10-24). Mientras la semana no termina es provisional.

**Con el saldo inicial de avance abierto** (ADR 0008 y 0013, enmienda de la spec #792), ninguna
semana tiene cumplimiento, tampoco la en curso: el avance de la obra no se conoce
(`reglas.avance_conocido`). Cada actividad sale sin el paso alcanzado (`Evaluada.alcanzado` None)
y no suma: su `Cumplimiento` espera (`espera`), sin cifra, y lo dice `AL_CIERRE_DEL_SALDO`. Al
cerrarse, las capturas del saldo llevan la fecha de corte y el cumplimiento se calcula con ellas,
también el de las semanas que ya terminaron; la que terminó antes de la fecha de corte no las
alcanza y queda en 0. Desde entonces queda fijo. Quien ya preguntó por el saldo (una vez por
pantalla) lo pasa en `avance_conocido`; sin él, se pregunta aquí.

El de un lote cuenta sus actividades: cumplidas / programadas. El de un presupuesto suma sus
lotes (no promedia porcentajes). La obra no tiene uno: se lee la cifra de sus presupuestos de
vivienda (con lotes) y aparte la de los de urbanización (sin lotes), cada una con la misma suma
(ADR 0024). Las actividades de partidas o lotes retirados, de partidas que una versión movió a
otro lote o dejó fuera de los lotes, o pendientes para control de obra (`programa.reglas.Marca`),
no cuentan ni arriba ni abajo; se muestran marcadas en su lote, y la marca de la que ya no es del
lote dice dónde está hoy su partida (`reglas.Marcada.rotulo`), como la hoja del programa.

`etapa` y `manzana` filtran los lotes por su ficha, como en el avance: None, todos;
`ficha_del_lote.SIN`, los que no tienen; o esa. Son solo de lotes (ADR 0024): con un filtro puesto,
lo de un presupuesto sin lotes no cuenta ni sale. Todo se calcula al pedirlo desde las capturas;
no hay totales guardados ni importes.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.utils import timezone

from avance import capturas
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.agrupar import Grupo
from presupuesto.ficha_del_lote import hay_filtro, pasa
from presupuesto.models import Lote, Presupuesto
from programa import actividades, reglas
from programa import semanas as _semanas
from programa.models import ActividadProgramada
from programa.reglas import Marca, Marcada
from programa.semanas import Semana

AL_CIERRE_DEL_SALDO = (
    "Su cumplimiento se conoce cuando control de obra cierre el saldo inicial de avance."
)


@dataclass(frozen=True)
class Cumplimiento:
    """Cuántas de las actividades que cuentan se cumplieron. Con `espera`, alguna cuenta pero el
    saldo inicial de avance de la obra está abierto: no hay cifra (`AL_CIERRE_DEL_SALDO`) y las
    que esperan no suman."""

    cumplidas: int = 0
    programadas: int = 0
    espera: bool = False

    @property
    def porcentaje(self) -> Decimal | None:
        """None sin actividades que cuenten (también mientras espera: las que esperan no suman)."""
        return Decimal(self.cumplidas * 100) / self.programadas if self.programadas else None

    def __add__(self, otro: "Cumplimiento") -> "Cumplimiento":
        return Cumplimiento(
            self.cumplidas + otro.cumplidas,
            self.programadas + otro.programadas,
            self.espera or otro.espera,
        )


def _suma(cumplimientos) -> Cumplimiento:
    return sum(cumplimientos, Cumplimiento())


@dataclass(frozen=True)
class Evaluada:
    """Una actividad de la semana con el paso que alcanzó su partida en su lote."""

    actividad: ActividadProgramada
    alcanzado: int | None  # None mientras el saldo inicial de avance está abierto
    marcada: Marcada | None  # retirada o pendiente, con lo que dice: se muestra y no cuenta

    @property
    def marca(self) -> Marca | None:
        return self.marcada.marca if self.marcada else None

    @property
    def partida(self):
        return self.actividad.partida

    @property
    def paso(self) -> int:
        return self.actividad.paso

    @property
    def cumplida(self) -> bool:
        """False también mientras espera el cierre del saldo: aún no se sabe."""
        return self.marca is None and self.alcanzado is not None and self.alcanzado >= self.paso

    @property
    def cumplimiento(self) -> Cumplimiento:
        if self.marca is not None:
            return Cumplimiento()
        if self.alcanzado is None:
            return Cumplimiento(espera=True)
        return Cumplimiento(int(self.cumplida), 1)


@dataclass(frozen=True)
class DelLote:
    lote: Lote | None  # None en un presupuesto sin lotes
    actividades: list[Evaluada]
    cumplimiento: Cumplimiento


@dataclass(frozen=True)
class DelPresupuesto:
    presupuesto: Presupuesto
    lotes: list[DelLote]  # los que tienen actividades y pasan el filtro; sin lotes, uno con None
    cumplimiento: Cumplimiento


@dataclass(frozen=True)
class DeLaObra:
    """No hay cifra que junte la vivienda y la urbanización (ADR 0024)."""

    semana: Semana
    presupuestos: list[DelPresupuesto]
    vivienda: Cumplimiento | None  # None si la obra no tiene presupuestos con lotes
    urbanizacion: Cumplimiento | None  # None si no tiene presupuestos sin lotes o hay un filtro


@dataclass(frozen=True)
class DelGrupo:
    """Un grupo de lotes (los de una etapa o una manzana) con su cumplimiento."""

    grupo: Grupo  # sus filas son `DelLote`
    cumplimiento: Cumplimiento


def por_grupo(grupos: list[Grupo] | None) -> list[DelGrupo] | None:
    """Cada grupo de `DelLote` (`ficha_del_lote.por_clasificacion`) con su cumplimiento, que
    suma el de sus lotes como el del presupuesto (no promedia sus %); None si van planos."""
    if grupos is None:
        return None
    return [DelGrupo(g, _suma(f.cumplimiento for f in g.filas)) for g in grupos]


def semanas(obra, hoy: datetime.date | None = None) -> list[Semana]:
    """Las semanas congeladas (la en curso incluida) que tienen actividades, de la más reciente a
    la más antigua: las únicas que tienen cumplimiento."""
    en_curso = _semanas.en_curso(obra, hoy or timezone.localdate())
    inicios = (
        ActividadProgramada.objects.filter(obra=obra, semana__lte=en_curso.inicio)
        .order_by("-semana")
        .values_list("semana", flat=True)
        .distinct()
    )
    return [_semanas.de(obra, inicio) for inicio in inicios]


def de_la_obra(
    obra, semana: Semana, *, etapa=None, manzana=None, avance_conocido: bool | None = None
) -> DeLaObra:
    """Sus presupuestos vigentes en el orden en que se muestran (`vigente.lista_de_presupuestos`),
    cada uno con su cumplimiento, y la cifra de vivienda y la de urbanización, que suman los
    suyos. Con un filtro puesto, solo salen los que tienen lotes y la cifra de vivienda (ADR
    0024)."""
    consulta = actividades.de_la_obra(obra, [semana])
    evaluadas = _evaluadas(obra, consulta, semana, avance_conocido)
    por_presupuesto: dict[int, list[Evaluada]] = {}
    for evaluada in evaluadas:
        por_presupuesto.setdefault(evaluada.actividad.presupuesto_id, []).append(evaluada)
    todos = [
        _del_presupuesto(p, por_presupuesto.get(p.pk, []), etapa, manzana)
        for p in vigente.lista_de_presupuestos(obra).en_orden
    ]
    vivienda, urbanizacion = tipo_de_presupuesto.por_tipo(todos)
    if hay_filtro(etapa, manzana):
        return DeLaObra(semana, vivienda, _del_tipo(vivienda), None)
    return DeLaObra(semana, todos, _del_tipo(vivienda), _del_tipo(urbanizacion))


def _del_tipo(presupuestos: list[DelPresupuesto]) -> Cumplimiento | None:
    return _suma(p.cumplimiento for p in presupuestos) if presupuestos else None


def del_presupuesto(
    presupuesto: Presupuesto,
    semana: Semana,
    *,
    etapa=None,
    manzana=None,
    avance_conocido: bool | None = None,
) -> DelPresupuesto:
    obra = presupuesto.obra
    consulta = actividades.de_la_obra(obra, [semana]).filter(presupuesto=presupuesto)
    evaluadas = _evaluadas(obra, consulta, semana, avance_conocido)
    return _del_presupuesto(presupuesto, evaluadas, etapa, manzana)


def del_lote(
    presupuesto: Presupuesto,
    lote: Lote | None,
    semana: Semana,
    *,
    avance_conocido: bool | None = None,
) -> DelLote:
    """Las actividades del lote (sin lotes, del presupuesto) en el orden del presupuesto; las de
    partidas que ya no están en él, al final."""
    obra = presupuesto.obra
    consulta = actividades.de_la_obra(obra, [semana]).filter(
        presupuesto=presupuesto, lote=lote.pk if lote else None
    )
    evaluadas = _evaluadas(obra, consulta, semana, avance_conocido)
    sus_partidas = {e.partida.pk for e in evaluadas}
    orden = {p.pk: i for i, p in enumerate(vigente.partidas(presupuesto, solo=sus_partidas))}
    evaluadas.sort(key=lambda e: (orden.get(e.partida.pk, len(orden)), e.partida.nombre))
    return DelLote(lote, evaluadas, _suma(e.cumplimiento for e in evaluadas))


def _evaluadas(obra, consulta, semana: Semana, avance_conocido: bool | None) -> list[Evaluada]:
    """Cada actividad con su marca y el paso alcanzado al fin de la semana: una consulta de
    capturas y una pregunta por las partidas de las actividades, para todas. Con el saldo inicial
    abierto, sin el paso alcanzado y sin leer capturas."""
    if avance_conocido is None:
        avance_conocido = reglas.avance_conocido(obra)
    marcadas = actividades.con_marca_y_rotulo(obra, consulta)
    if not avance_conocido:
        return [Evaluada(a, None, m) for a, m in marcadas]
    alcanzados = capturas.pasos([(a.partida, a.lote_id) for a, _ in marcadas], al=semana.fin)
    return [Evaluada(a, alcanzados[(a.partida_id, a.lote_id)], m) for a, m in marcadas]


def _del_presupuesto(presupuesto, evaluadas, etapa, manzana) -> DelPresupuesto:
    if presupuesto.nivel_de_lotificacion is None:
        elegidas = [] if hay_filtro(etapa, manzana) else evaluadas
        lotes = (
            [DelLote(None, elegidas, _suma(e.cumplimiento for e in elegidas))] if elegidas else []
        )
        return DelPresupuesto(presupuesto, lotes, _suma(f.cumplimiento for f in lotes))
    por_lote: dict[int, list[Evaluada]] = {}
    for evaluada in evaluadas:
        por_lote.setdefault(evaluada.actividad.lote_id, []).append(evaluada)
    orden = [*vigente.lotes(presupuesto), *vigente.lotes_retirados(presupuesto)]
    lotes = [
        DelLote(lote, por_lote[lote.pk], _suma(e.cumplimiento for e in por_lote[lote.pk]))
        for lote in orden
        if lote.pk in por_lote and pasa(lote.etapa_id, etapa) and pasa(lote.manzana_id, manzana)
    ]
    return DelPresupuesto(presupuesto, lotes, _suma(f.cumplimiento for f in lotes))
