"""Programa de suministros (ADR 0013): lo que pide el programa semanal de cada insumo en una
semana de la obra. Es el único lugar donde se calcula la necesidad; no se guarda nada: cada vez
se parte de las actividades vigentes.

    necesidades(obra, semana, *, hoy=None, avance=None) -> [Necesidad]  # solo la necesidad
    de_la_semana(obra, semana, *, hoy=None) -> [Suministro]  # además, las columnas informativas
    avance_de_la_semana(obra, semana, *, hoy=None) -> {(partida, lote): paso}  # del que parte
    por_partida(obra, filas) -> [[PartidaQuePide]]  # los cargos de cada fila, por posición

    Necesidad(insumo, cantidad, cargos)       # cargos: (Cargo(partida, lote, cantidad), ...)
    Suministro(insumo, cantidad, cargos, existencia, sin_recibir, por_requisitar)
    PartidaQuePide(partida, cantidad, cargos)  # una posición: su total y un cargo por lote

**Necesidad** de un insumo en la semana (`programa.semanas.Semana`), en unidad de Opus:

    Σ explosión de la partida en su lote × (paso esperado - paso anterior) / 100

sobre las actividades de la semana que cuentan (`actividades.que_cuentan`: sin retiradas ni
pendientes). La explosión es la del saldo por requisitar (`presupuesto.vigente.
explosion_por_partida`), solo de insumos requisitables con cantidad (`compras.models.
es_requisitable`). El **paso anterior** es el mayor entre la semana anterior programada de esa
partida en ese lote (aunque esté congelada) y su avance validado a `hoy`: lo que el avance ya
rebasó no se pide otra vez. Sin semana anterior, el avance (enmienda al ADR 0013). Las reglas solo
impiden bajar dentro de las semanas editables: si una semana congelada o el avance quedaron arriba,
la diferencia es negativa y esa actividad no pide nada (se acota en 0, actividad por actividad).

Cada **cargo** es lo que pide una partida de control en su lote; la cantidad del insumo es la
suma de sus cargos. Con ellos la requisición propuesta carga cada renglón a las partidas y lotes
que lo piden. Solo salen los insumos con necesidad, en orden de descripción, y en cada uno los
cargos con algo, en orden de presupuesto, lote y partida.

**Columnas informativas** (`de_la_semana`), en unidad de Opus: existencia en el almacén de la
obra (`almacen.libro.existencias`; si lo comparte, la misma que leen las demás, también de lo que
solo ha movido otra), pedido sin recibir (`compras.recepciones.sin_recibir`) y saldo por requisitar
de las partidas de sus cargos, como se lee partida por partida (`compras.saldo.lectura`: lo que a
una le queda a menos de 0.0001 de cero cuenta 0; lo rebasado resta y puede dejarlo negativo). Sin
costos: nada de aquí lleva importes.

**Por partida** (`por_partida`), solo para la pantalla: los cargos de cada insumo agrupados por la
posición de su partida (`presupuesto.vigente.posiciones`: la de la rama modelo con sus réplicas),
las posiciones en el orden del árbol y, en cada una, sus lotes en el orden de los lotes. La
requisición propuesta no lo usa: reparte por cargo.
"""

import datetime
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.utils import timezone

from almacen import libro
from avance import capturas
from compras import recepciones, saldo
from compras.models import es_requisitable
from presupuesto import vigente
from presupuesto.agrupar import agrupar
from presupuesto.models import Insumo, Lote, PartidaDeControl
from programa import actividades
from programa.models import ActividadProgramada
from programa.semanas import Semana

CERO = Decimal(0)


@dataclass(frozen=True)
class Cargo:
    """Lo que pide de un insumo una partida de control en su lote (None sin lotes)."""

    partida: PartidaDeControl
    lote: Lote | None
    cantidad: Decimal


@dataclass(frozen=True)
class Necesidad:
    insumo: Insumo
    cantidad: Decimal  # la suma de los cargos
    cargos: tuple[Cargo, ...]


@dataclass(frozen=True)
class Suministro(Necesidad):
    existencia: Decimal
    sin_recibir: Decimal
    por_requisitar: Decimal  # lo que se lee de las partidas de sus cargos (`saldo.lectura`)


@dataclass(frozen=True)
class PartidaQuePide:
    """Lo que pide de un insumo una posición de la partida: la suma de sus cargos y los cargos,
    uno por lote, en el orden de los lotes. `partida`, la del primero, la nombra y da su
    etiqueta de ubicación (la misma en todas sus réplicas)."""

    partida: PartidaDeControl
    cantidad: Decimal
    cargos: tuple[Cargo, ...]

    @property
    def lotes(self) -> int:
        return sum(1 for c in self.cargos if c.lote is not None)


def necesidades(
    obra,
    semana: Semana,
    *,
    hoy: datetime.date | None = None,
    avance: dict[tuple[int, int | None], int] | None = None,
) -> list[Necesidad]:
    """Lo que pide cada insumo requisitable en la `semana` de la obra, con sus cargos.

    `avance` ({(pk de la partida, pk del lote): paso}, el de `avance_de_la_semana`): el avance
    validado de los pares que lo traen, en vez de leerlo a `hoy`; el paso anterior de cada par es
    el mayor entre él y su semana anterior programada."""
    hoy = hoy or timezone.localdate()
    de_la_semana = actividades.que_cuentan(obra, actividades.de_la_obra(obra, [semana]))
    if not de_la_semana:
        return []
    pasos = _pasos_anteriores(obra, semana, de_la_semana, hoy, avance or {})
    explosiones = vigente.explosion_por_partida([a.partida for a in de_la_semana])
    por_insumo: dict[Insumo, list[Cargo]] = defaultdict(list)
    for actividad in sorted(de_la_semana, key=_orden):
        incremento = actividad.paso - pasos[(actividad.partida_id, actividad.lote_id)]
        if incremento <= 0:
            continue
        for explotado in explosiones.get(actividad.partida, []):
            if explotado.cantidad is None or not es_requisitable(explotado.insumo):
                continue
            cantidad = explotado.cantidad * incremento / 100
            if cantidad > 0:
                por_insumo[explotado.insumo].append(
                    Cargo(actividad.partida, actividad.lote, cantidad)
                )
    return [
        Necesidad(insumo, sum((c.cantidad for c in cargos), CERO), tuple(cargos))
        for insumo, cargos in sorted(por_insumo.items(), key=lambda par: _nombre(par[0]))
    ]


def de_la_semana(obra, semana: Semana, *, hoy: datetime.date | None = None) -> list[Suministro]:
    """`necesidades` con la existencia, lo pedido sin recibir y el saldo por requisitar."""
    pedidas = necesidades(obra, semana, hoy=hoy)
    if not pedidas:
        return []
    existencias = libro.existencias(obra)
    sin_recibir = recepciones.sin_recibir(obra)
    saldos = saldo.saldos({c.partida for n in pedidas for c in n.cargos})
    filas = []
    for necesidad in pedidas:
        pk = necesidad.insumo.pk
        partidas = {c.partida.pk for c in necesidad.cargos}
        por_requisitar = saldo.lectura(
            saldos[(p, pk)].por_requisitar for p in partidas if (p, pk) in saldos
        ).se_lee
        filas.append(
            Suministro(
                necesidad.insumo,
                necesidad.cantidad,
                necesidad.cargos,
                existencia=existencias.get(pk, CERO),
                sin_recibir=sin_recibir.get(pk, CERO),
                por_requisitar=por_requisitar,
            )
        )
    return filas


def por_partida(obra, filas) -> list[list[PartidaQuePide]]:
    """Los cargos de cada fila (`Necesidad` o `Suministro`), agrupados por posición de la partida
    en el orden del árbol, en el orden de las filas. Una consulta de partidas por presupuesto
    vigente de la obra."""
    filas = list(filas)
    if not filas:
        return []
    lugar: dict[int, int] = {}  # pk de la partida: su lugar, posición por posición
    posicion_de: dict[int, int] = {}  # pk de la partida: clave de su posición
    for presupuesto in vigente.lista_de_presupuestos(obra).en_orden:
        for posicion in vigente.posiciones(presupuesto):
            for partida in posicion.partidas:
                lugar[partida.pk] = len(lugar)
                posicion_de[partida.pk] = posicion.clave

    def clave(cargo: Cargo) -> int:
        return posicion_de.get(cargo.partida.pk, cargo.partida.pk)

    def en_el_arbol(cargo: Cargo) -> int:
        return lugar.get(cargo.partida.pk, len(lugar))

    return [
        [
            PartidaQuePide(
                grupo.filas[0].partida,
                sum((c.cantidad for c in grupo.filas), CERO),
                tuple(grupo.filas),
            )
            for grupo in agrupar(sorted(fila.cargos, key=en_el_arbol), clave)
        ]
        for fila in filas
    ]


def avance_de_la_semana(
    obra, semana: Semana, *, hoy: datetime.date | None = None
) -> dict[tuple[int, int | None], int]:
    """El avance validado a `hoy` de cada par (pk de la partida, pk del lote) de las actividades
    de la semana que cuentan: con su semana anterior programada, el mayor de los dos es el paso
    del que parte la necesidad. La requisición propuesta lo guarda al generarse para que su
    revisión no tome el avance capturado después por un cambio del programa."""
    hoy = hoy or timezone.localdate()
    de_la_semana = actividades.que_cuentan(obra, actividades.de_la_obra(obra, [semana]))
    pares = {(a.partida_id, a.lote_id) for a in de_la_semana}
    return capturas.pasos(pares, al=hoy) if pares else {}


def _pasos_anteriores(obra, semana: Semana, de_la_semana, hoy, avance) -> dict[tuple, int]:
    """El paso anterior de cada par `(pk de la partida, pk del lote)` de las actividades de la
    semana: el mayor entre el de su semana programada más reciente antes de esta (aunque esté
    congelada) y su avance, el dado en `avance` o, si no lo trae, el validado a hoy. Sin semana
    anterior, el avance."""
    pares = {(a.partida_id, a.lote_id) for a in de_la_semana}
    anteriores = ActividadProgramada.objects.filter(
        obra=obra, partida__in={p for p, _ in pares}, semana__lt=semana.inicio
    ).order_by("semana")
    programados = {}
    for partida, lote, paso in anteriores.values_list("partida", "lote", "paso"):
        if (partida, lote) in pares:
            programados[(partida, lote)] = paso  # la última gana: van en orden de semana
    por_leer = [par for par in pares if par not in avance]
    leido = capturas.pasos(por_leer, al=hoy) if por_leer else {}
    return {
        par: max(programados.get(par, 0), avance[par] if par in avance else leido[par])
        for par in pares
    }


def _orden(actividad: ActividadProgramada) -> tuple:
    return (actividad.presupuesto_id, actividad.lote_id or 0, actividad.partida_id)


def _nombre(insumo: Insumo) -> tuple[str, str]:
    return (insumo.descripcion.casefold(), insumo.clave)
