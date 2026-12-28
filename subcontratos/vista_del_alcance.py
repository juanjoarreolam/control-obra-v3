"""El alcance de un contrato con contratista como lo pinta su detalle (spec #329): agrupado por
presupuesto › etiqueta de ubicación, con las posiciones en el orden del árbol y los lotes de
cada renglón por etapa o manzana.

    agrupado(contrato, renglones, opus, *, con_montos, con_bolsa) -> list[GrupoDelAlcance]

`renglones` es `contratos.alcance(contrato)`, que conserva su orden de entrada (el de captura):
aquí solo se reordena lo que se pinta. `opus` es `contratos.importes_de_opus` ({pk del renglón:
importe}, vacío sin costos).

Sin `con_montos`, nada de lo que devuelve lleva precio ni monto: lo que no se debe ver no se pasa
a la plantilla (README, Convenciones). Por eso las filas copian lo que se pinta en lugar de traer
el renglón del contrato, y sus lotes en lugar de traer `PartidaDelAlcance`, que trae consigo su
renglón y con él su precio.

- Los presupuestos salen en el orden común (`vigente.lista_de_presupuestos`); dentro de cada
  uno, las posiciones en el orden del árbol (`vigente.posiciones`) y al final las que ya no
  están en el presupuesto vigente (`FilaDelAlcance.retirada`), agrupadas por su etiqueta con
  `agrupar.por_etiqueta` (lo sin etiqueta, al final con el rótulo único). La banda dice
  «presupuesto › etiqueta».
- Cada grupo lleva el subtotal de su monto solo `con_montos` (ver costos). El de Opus, en un
  subcontrato, solo si además `con_bolsa` (ver la bolsa); en un destajo, cuyo Opus es su mano de
  obra y no lleva la bolsa, con `con_montos` basta, como en su renglón y su total (spec #824).
  Sin ellos son None y el pie no los pinta.
- Los lotes de cada renglón se agrupan por etapa o, si la obra no tiene etapas, por manzana
  (`ficha_del_lote.agrupar_por` sin elección, `por_clasificacion`); None si la obra no tiene
  ninguna de las dos o el renglón es de un presupuesto sin lotes. Si un renglón tiene lotes lo
  dicen el nivel de lotificación de su presupuesto y los lotes de su alcance guardado (#600); no
  el lote de la partida que identifica la posición, que una versión puede dejar fuera de los
  lotes. Qué rótulo lleva lo sin etiqueta lo decide `por_etiqueta` con el presupuesto.
- Lo que ya no entra al alcance lo dice la misma pregunta con que el envío y la autorización lo
  rechazan (`contratos.no_entran_al_alcance`, una sola por pantalla).
  `FilaDelAlcance.lotes_retirados` dice cuáles de sus partidas × lote ya no están en el
  presupuesto vigente: su lote se retiró o su partida ya no está en él. Sin lotes no hay de qué
  hablar: la partida es su posición y es `retirada`. Las que siguen en él pero ya son de otro
  lote (o quedaron fuera de los lotes) o están pendientes para control de obra llevan su motivo en
  `LoteDelAlcance.no_entra` y, en `por_que_no_entra`, el texto del rechazo. Todas siguen contando
  en el monto hasta sacarlas: el monto pactado no se recalcula solo.
- Cada partida × lote dice desde qué paso cuenta en el monto (`LoteDelAlcance.desde`): su paso
  base o, mientras el contrato no se autoriza, el de hoy. Lo anterior a ese paso es lo que el monto
  del renglón descuenta (`FilaDelAlcance.ya_hecho`): por eso no es su precio por sus lotes.
"""

import dataclasses
import datetime
from dataclasses import dataclass
from decimal import Decimal

from avance.reglas import NoSeCaptura
from presupuesto import ficha_del_lote, vigente
from presupuesto.agrupar import Grupo, agrupar, por_etiqueta
from presupuesto.models import Lote, Presupuesto
from subcontratos import contratos
from subcontratos.contratos import CERO, RenglonEnElAlcance
from subcontratos.models import ContratoConContratista, TipoDeContrato

# Lo que ya no está en el presupuesto vigente se rotula «retirado»; lo que sigue en él pero ya no
# entra, con su motivo. Una de otra obra no llega: el alcance la rechaza al entrar.
_RETIRADA = {NoSeCaptura.LOTE_RETIRADO, NoSeCaptura.PARTIDA_RETIRADA}
_YA_NO_ENTRA = {NoSeCaptura.EN_OTRO_LOTE, NoSeCaptura.PENDIENTE}


@dataclass(frozen=True)
class LoteDelAlcance:
    """Una partida × lote que sigue en el alcance."""

    pk: int
    lote: Lote | None  # None sin lotes
    vigente: bool
    paso_base: int | None
    entro_el: datetime.date | None
    desde: int  # el paso desde el que cuenta en el monto (`RenglonEnElAlcance.desde`)
    no_entra: str  # su rótulo si ya es de otro lote o está pendiente; vacío si no
    por_que_no_entra: str  # entonces, con qué la rechaza el envío


@dataclass(frozen=True)
class SalioDelAlcance:
    """Una partida × lote que salió del alcance."""

    lote: Lote | None  # None sin lotes
    quitada_el: datetime.date
    paso_al_quitar: int
    devengado: Decimal | None  # hasta el paso con que salió; None sin costos


@dataclass(frozen=True)
class FilaDelAlcance:
    nombre: str
    posicion_id: int
    etiqueta: str  # la de ubicación de su posición
    con_lotes: bool  # tiene lotes: su presupuesto los tiene y su alcance guardado, alguno (#600)
    partidas: list[LoteDelAlcance]
    quitadas: list[SalioDelAlcance]
    precio: Decimal | None  # None sin costos, como todos sus montos
    monto: Decimal | None
    ya_hecho: Decimal | None  # lo que el monto descuenta por el avance con que cuenta cada lote
    devengado_de_lo_que_salio: Decimal | None
    opus: Decimal | None  # su importe de Opus
    retirada: bool  # su posición ya no está en el presupuesto vigente
    lotes: list[Grupo] | None  # `partidas` por etapa o manzana; None: sin agrupar
    lotes_retirados: set[int]  # el pk de sus partidas × lote que ya no están en el presupuesto

    @property
    def lotes_con_avance(self) -> int:
        """En cuántos de sus lotes hay algo `ya_hecho` (0 si la posición no tiene lotes)."""
        return sum(1 for p in self.partidas if p.lote is not None and p.desde)

    @property
    def se_abre(self) -> bool:
        """Si su pantalla abre: `contratos.opciones` rechaza la posición retirada de la que el
        contrato ya no tiene ninguna partida × lote."""
        return not self.retirada or bool(self.partidas)


@dataclass(frozen=True)
class GrupoDelAlcance:
    grupo: Grupo  # filas: FilaDelAlcance; subtotal: el del monto, None sin costos
    opus: Decimal | None  # el subtotal de Opus; None si no lo ve (el módulo dice quién)


def agrupado(
    contrato: ContratoConContratista,
    renglones: list[RenglonEnElAlcance],
    opus: dict,
    *,
    con_montos: bool,
    con_bolsa: bool,
) -> list[GrupoDelAlcance]:
    obra = contrato.obra
    filtro = ficha_del_lote.FiltroDeLotes(obra)  # el «Agrupar por» por omisión: no hay selector
    no_entran = _por_que_no_entran(obra, renglones)
    con_subtotal_de_opus = con_montos and (con_bolsa or contrato.tipo == TipoDeContrato.DESTAJO)

    def lote(renglon: RenglonEnElAlcance, f) -> LoteDelAlcance:
        motivo = no_entran.get(f.pk)
        ya_no_entra = motivo in _YA_NO_ENTRA
        return LoteDelAlcance(
            f.pk,
            f.lote,
            f.vigente,
            f.paso_base,
            f.entro_el,
            renglon.desde(f),
            motivo.value if ya_no_entra else "",
            contratos.por_que_no_entra(motivo, f.partida.en(f.lote)) if ya_no_entra else "",
        )

    def fila(
        renglon: RenglonEnElAlcance, retirada: bool, presupuesto: Presupuesto
    ) -> FilaDelAlcance:
        posicion = renglon.renglon.posicion
        # Por su presupuesto y los lotes de su alcance guardado, como «Elige la posición»; no
        # por el lote de la partida que identifica la posición, que una versión puede dejar
        # fuera de los lotes (#600).
        de_lotes = presupuesto.nivel_de_lotificacion is not None and any(
            f.lote_id is not None for f in renglon.partidas
        )
        partidas = [lote(renglon, f) for f in renglon.partidas]
        return FilaDelAlcance(
            nombre=renglon.nombre,
            posicion_id=renglon.renglon.posicion_id,
            etiqueta=posicion.etiqueta,
            con_lotes=de_lotes,
            partidas=partidas,
            quitadas=[
                SalioDelAlcance(
                    q.fila.lote,
                    q.fila.quitada_el,
                    q.fila.paso_al_quitar,
                    q.devengado if con_montos else None,
                )
                for q in renglon.quitadas_con_devengado
            ],
            precio=renglon.precio if con_montos else None,
            monto=renglon.monto if con_montos else None,
            ya_hecho=renglon.ya_hecho if con_montos else None,
            devengado_de_lo_que_salio=renglon.devengado_de_lo_que_salio if con_montos else None,
            opus=opus.get(renglon.renglon.pk) if con_montos else None,
            retirada=retirada,
            lotes=filtro.grupos(partidas) if de_lotes else None,
            lotes_retirados={
                f.pk
                for f in renglon.partidas
                if f.lote_id is not None and no_entran.get(f.pk) in _RETIRADA
            },
        )

    del_contrato = {r.presupuesto.pk for r in renglones}
    vigentes = {
        p.pk: p for p in vigente.lista_de_presupuestos(obra).en_orden if p.pk in del_contrato
    }
    resultado = []
    for de_un_presupuesto in agrupar(renglones, lambda r: r.presupuesto.pk, orden=list(vigentes)):
        presupuesto = de_un_presupuesto.filas[0].presupuesto
        arbol = (
            {p.clave: i for i, p in enumerate(vigente.posiciones(vigentes[presupuesto.pk]))}
            if presupuesto.pk in vigentes
            else {}
        )
        en_orden = sorted(
            de_un_presupuesto.filas,
            key=lambda r: (r.renglon.posicion_id not in arbol, arbol.get(r.renglon.posicion_id, 0)),
        )
        filas = [fila(r, r.renglon.posicion_id not in arbol, presupuesto) for r in en_orden]
        for grupo in por_etiqueta(filas, presupuesto):
            resultado.append(
                GrupoDelAlcance(
                    dataclasses.replace(
                        grupo,
                        etiqueta=f"{presupuesto.nombre} › {grupo.etiqueta}",
                        subtotal=_suma(f.monto for f in grupo.filas) if con_montos else None,
                    ),
                    _suma(f.opus for f in grupo.filas) if con_subtotal_de_opus else None,
                )
            )
    return resultado


def _por_que_no_entran(obra, renglones: list[RenglonEnElAlcance]) -> dict[int, NoSeCaptura]:
    """Por qué ya no entra cada partida × lote del alcance que no entra, por su pk: la pregunta
    con que el envío y la autorización la rechazan (`contratos.por_que_no_entra`)."""
    filas = [f for r in renglones for f in r.partidas]
    motivos = contratos.no_entran_al_alcance(obra, [(f.partida, f.lote_id) for f in filas])
    return {f.pk: motivo for f in filas if (motivo := motivos[(f.partida, f.lote_id)]) is not None}


def _suma(montos) -> Decimal:
    return sum((m or CERO for m in montos), CERO)
