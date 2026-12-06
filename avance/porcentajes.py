"""% físico ponderado por el importe de Opus (#196; ADR 0001 y 0011).

    de_la_obra(obra, etapa=, manzana=, montos=)       -> DeLaObra: sus presupuestos con su %, y la
                                                         cifra de vivienda y la de urbanización
    del_presupuesto(presupuesto, etapa=, manzana=, montos=) -> DelPresupuesto: sus lotes con su %
    de_la_hoja(hoja, montos=)                         -> DeLaHoja: el lote y cada etiqueta
    por_posicion(presupuesto)                         -> [(Posicion, Avance)]: en todos los lotes
    de_la_posicion(posicion)                          -> DeLaPosicion: en todos sus lotes y en
                                                         cada uno
    por_grupo(grupos, avance=)                        -> [DelGrupo]: cada grupo de lotes con su %

El % de un grupo de lotes (los de una etapa o una manzana: `ficha_del_lote.por_clasificacion`)
suma sus lotes con la misma regla que el presupuesto, Σ(importe × paso) / Σ importe, y no es el
promedio de los % de sus lotes.

El % de una partida de control en un lote es su paso de hoy. El de un lote es
Σ(importe × paso) / Σ importe de sus partidas, con el importe de Opus de cada partida en la
versión vigente, sin la bolsa de la obra (cada concepto cuenta en una sola partida:
`vigente.importes_del_fisico`, la misma cuenta que la vista por semana del reporte de costo). El
de un presupuesto suma sus lotes (sin lotes, sus partidas). La obra no tiene uno: se lee la cifra
de sus presupuestos de vivienda (con lotes) y aparte la de los de urbanización (sin lotes), y solo
el reporte de costo los junta (ADR 0024). Lo que ninguna partida cubre no entra, y se avisa
(`NoEntra`). Todo se calcula al pedirlo desde las capturas; no hay totales guardados.

Las partidas que cuentan son las vigentes, cada una en su lote de hoy, pendientes incluidas
(su avance se ve aunque no se capture); lo capturado en un lote que ya no es el de la partida no
cuenta en ninguno. La que una versión dejó fuera de los lotes no cuenta en el % de nadie y se
avisa con lo demás que no entra; lo que no tiene más que a ella (su fila, su grupo, una posición
sin réplicas en los lotes) no tiene %: dice «Fuera de los lotes» (`Avance.solo_fuera`).

`etapa` y `manzana` filtran los lotes por su ficha: None, todos; `ficha_del_lote.SIN`, los que no
tienen; o esa. Son solo de lotes (ADR 0024): con un filtro puesto, un presupuesto sin lotes no
cuenta.

Quién ve importes en la obra, en el presupuesto y en los grupos de la hoja de captura lo decide la
vista (`Montos`): el % es el mismo para todos, ponderado sin la bolsa, y los importes que se
muestran son ninguno, sin lo que va en porcentaje (la bolsa de la obra) o completos. Las
posiciones no traen importes para nadie: solo porcentajes.
"""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import Enum

from avance import capturas, hoja
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.agrupar import Grupo
from presupuesto.ficha_del_lote import hay_filtro, pasa
from presupuesto.models import Lote, PartidaDeControl, Presupuesto


class Montos(Enum):
    """Qué importes ve quien pregunta."""

    NINGUNO = "ninguno"  # no ve costos: solo los porcentajes
    SIN_BOLSA = "sin bolsa"  # ve costos y no la bolsa: sin lo que va en porcentaje
    COMPLETOS = "completos"


@dataclass(frozen=True)
class Avance:
    """El avance físico de unas partidas de control, cada una en su lote."""

    ponderado: Decimal = Decimal(0)  # Σ importe × paso / 100
    peso: Decimal = Decimal(0)  # Σ importe, sin la bolsa: con él se pondera
    importe: Decimal | None = None  # Σ importe que se muestra (None si no se muestra)
    partidas: int = 0
    al_100: int = 0  # de ellas, las que están al 100 %
    fuera: int = 0  # las que una versión dejó fuera de los lotes: no cuentan en lo demás

    @property
    def porcentaje(self) -> Decimal | None:
        """None si no hay importe con qué ponderar (ninguna partida o todas en cero)."""
        return self.ponderado * 100 / self.peso if self.peso else None

    @property
    def solo_fuera(self) -> bool:
        """Si no tiene más que partidas fuera de los lotes: no hay % que decir, y tampoco «sin
        importe», porque lo que no tienen es lote."""
        return self.fuera > 0 and self.partidas == 0

    def __add__(self, otro: "Avance") -> "Avance":
        importe = None
        if self.importe is not None or otro.importe is not None:
            importe = (self.importe or 0) + (otro.importe or 0)
        return Avance(
            self.ponderado + otro.ponderado,
            self.peso + otro.peso,
            importe,
            self.partidas + otro.partidas,
            self.al_100 + otro.al_100,
            self.fuera + otro.fuera,
        )


def _suma(avances) -> Avance:
    return sum(avances, Avance())


# Qué es lo que no entra en el %, con las mismas palabras en Avance y en el reporte de costo.
QUE_NO_ENTRA = (
    "lo que ninguna partida de control cubre y las partidas que una versión dejó fuera de los lotes"
)


@dataclass(frozen=True)
class NoEntra:
    """Lo que no entra en el % (`vigente.ImportesDelFisico.no_entra`), para avisarlo: que `hay` lo
    lee todo el que ve el %; su `importe`, solo quien ve costos (None si no se muestran importes),
    el mismo, sin la bolsa, para quien la ve y para quien no. No se filtra por etapa ni manzana:
    con un filtro puesto, `de_todo` dice de qué es (None sin filtro)."""

    hay: bool = False
    importe: Decimal | None = None
    de_todo: str | None = None  # «la vivienda de toda la obra» o «todo el presupuesto»

    @property
    def que(self) -> str:
        return QUE_NO_ENTRA


@dataclass(frozen=True)
class DelLote:
    lote: Lote
    avance: Avance


@dataclass(frozen=True)
class DelPresupuesto:
    presupuesto: Presupuesto
    avance: Avance  # el de lo que pasa el filtro
    lotes: list[DelLote]  # los vigentes que pasan el filtro; sin lotes, ninguno
    no_entra: NoEntra  # el de todo el presupuesto


@dataclass(frozen=True)
class DeUnTipo:
    """La cifra de los presupuestos de vivienda (con lotes) o la de los de urbanización (sin
    lotes), con lo que no entra en ella."""

    avance: Avance
    no_entra: NoEntra


@dataclass(frozen=True)
class DeLaObra:
    """No hay cifra que junte la vivienda y la urbanización (ADR 0024)."""

    presupuestos: list[DelPresupuesto]
    vivienda: DeUnTipo | None  # None si la obra no tiene presupuestos con lotes
    urbanizacion: DeUnTipo | None  # None si no tiene presupuestos sin lotes o hay un filtro puesto

    @property
    def con_importe(self) -> bool:
        """Si a quien pregunta se le muestra el importe de alguno de sus presupuestos."""
        return any(p.avance.importe is not None for p in self.presupuestos)


@dataclass(frozen=True)
class _Pesos:
    """Con qué se ponderan unas partidas vigentes de un presupuesto, cada una en su lote de hoy:
    su importe del % físico (`pesos`, los que entran de `vigente.importes_del_fisico`), su paso
    (`pasos`, por partida y lote) y, si se muestra, su importe (`mostrados`). La única cuenta del
    % de una partida, de todo el presupuesto (`_de_todo`) o de unas (`_de_unas`)."""

    pesos: dict[int, Decimal]
    pasos: dict[tuple[int, int | None], int]
    mostrados: dict[int, Decimal] | None = None

    def avance(self, partidas) -> Avance:
        """El de esas partidas."""
        return _suma(self.de(p) for p in partidas)

    def de(self, partida) -> Avance:
        """El de una partida con su paso, ponderado con su importe del % físico. La que una versión
        dejó fuera de los lotes no se mide: solo se cuenta aparte (`Avance.fuera`)."""
        if partida.pk not in self.pesos:
            return Avance(fuera=1)
        peso, paso = self.pesos[partida.pk], self.paso(partida)
        mostrado = self.mostrados[partida.pk] if self.mostrados else None
        return Avance(peso * paso / 100, peso, mostrado, 1, int(paso == 100))

    def paso(self, partida) -> int:
        return self.pasos[(partida.pk, partida.lote_id)]


@dataclass(frozen=True)
class _DeTodo:
    """Las partidas vigentes de un presupuesto, leídas una vez, con sus pesos y lo que no entra."""

    partidas: list[PartidaDeControl]
    pesos: _Pesos
    no_entra: NoEntra


def _de_todo(presupuesto: Presupuesto, montos: Montos) -> _DeTodo:
    """Lo que pondera todas las partidas vigentes del presupuesto: las lee una vez, y los importes
    no las vuelven a leer."""
    vigentes = vigente.partidas(presupuesto)
    del_fisico = vigente.importes_del_fisico(presupuesto, vigentes=vigentes)
    mostrados = None
    if montos is Montos.COMPLETOS:
        mostrados = vigente.importes(presupuesto, vigentes=vigentes).partidas
    elif montos is Montos.SIN_BOLSA:
        mostrados = del_fisico.entran
    no_entra = del_fisico.no_entra
    return _DeTodo(
        vigentes,
        _Pesos(del_fisico.entran, capturas.pasos(vigentes), mostrados),
        NoEntra(bool(no_entra), None if montos is Montos.NINGUNO else no_entra),
    )


def _de_unas(
    presupuesto: Presupuesto, partidas, pasos=None, montos: Montos = Montos.NINGUNO
) -> _Pesos:
    """Lo que pondera unas partidas vigentes del presupuesto, leídas con su lugar, leyendo solo lo
    que cuelga de ellas (`vigente.importes_del_fisico` y `vigente.importes` con `solo`), con
    los importes que se muestran según `montos`, como en `_de_todo`. `pasos`: los que quien
    pregunta ya leyó; sin ellos, se leen aquí."""
    partidas = list(partidas)
    pesos = vigente.importes_del_fisico(presupuesto, solo=partidas).entran
    mostrados = None
    if montos is Montos.COMPLETOS:
        mostrados = vigente.importes(presupuesto, solo=partidas).partidas
    elif montos is Montos.SIN_BOLSA:
        mostrados = pesos
    return _Pesos(pesos, capturas.pasos(partidas) if pasos is None else pasos, mostrados)


def de_la_obra(obra, *, etapa=None, manzana=None, montos: Montos = Montos.NINGUNO) -> DeLaObra:
    """Sus presupuestos vigentes en el orden en que se muestran (`vigente.lista_de_presupuestos`),
    cada uno con su %, y la cifra de vivienda y la de urbanización, que suman los suyos, cada una
    con lo que no entra en ella. Con un filtro puesto, solo salen los que tienen lotes y la cifra
    de vivienda (ADR 0024), y lo que no entra es el de toda la vivienda de la obra: no se filtra,
    y lo de urbanización no va bajo una cifra que no la mide."""

    presupuestos = vigente.lista_de_presupuestos(obra).en_orden
    if hay_filtro(etapa, manzana):
        # Con un filtro, los de urbanización no se calculan: el resultado no los lleva.
        vivienda = [
            del_presupuesto(p, etapa=etapa, manzana=manzana, montos=montos)
            for p in presupuestos
            if p.tipo == tipo_de_presupuesto.VIVIENDA
        ]
        no_entra = _no_entra(vivienda, montos, "la vivienda de toda la obra")
        return DeLaObra(vivienda, _del_tipo(vivienda, no_entra), None)
    todos = [del_presupuesto(p, etapa=etapa, manzana=manzana, montos=montos) for p in presupuestos]
    vivienda, urbanizacion = tipo_de_presupuesto.por_tipo(todos)
    return DeLaObra(
        todos,
        _del_tipo(vivienda, _no_entra(vivienda, montos)),
        _del_tipo(urbanizacion, _no_entra(urbanizacion, montos)),
    )


def _del_tipo(presupuestos: list[DelPresupuesto], no_entra: NoEntra) -> DeUnTipo | None:
    if not presupuestos:
        return None
    return DeUnTipo(_suma(p.avance for p in presupuestos), no_entra)


def _no_entra(presupuestos: list[DelPresupuesto], montos: Montos, de_todo=None) -> NoEntra:
    importe = None
    if montos is not Montos.NINGUNO:
        importe = sum((p.no_entra.importe for p in presupuestos), Decimal(0))
    return NoEntra(any(p.no_entra.hay for p in presupuestos), importe, de_todo)


def del_presupuesto(
    presupuesto: Presupuesto, *, etapa=None, manzana=None, montos: Montos = Montos.NINGUNO
) -> DelPresupuesto:
    todo = _de_todo(presupuesto, montos)
    filtrado = hay_filtro(etapa, manzana)
    no_entra = replace(todo.no_entra, de_todo="todo el presupuesto") if filtrado else todo.no_entra
    if presupuesto.nivel_de_lotificacion is None:
        elegidas = [] if filtrado else todo.partidas
        return DelPresupuesto(presupuesto, todo.pesos.avance(elegidas), [], no_entra)
    por_lote: dict[int, list] = {}
    for partida in todo.partidas:
        por_lote.setdefault(partida.lote_id, []).append(partida)
    lotes = [
        DelLote(lote, todo.pesos.avance(por_lote.get(lote.pk, [])))
        for lote in vigente.lotes(presupuesto)
        if pasa(lote.etapa_id, etapa) and pasa(lote.manzana_id, manzana)
    ]
    return DelPresupuesto(presupuesto, _suma(f.avance for f in lotes), lotes, no_entra)


@dataclass(frozen=True)
class DeLaHoja:
    """El importe de cada grupo, solo a quien ve costos (`Montos`), como en el presupuesto; el
    del lote, sin monto para nadie."""

    avance: Avance  # el del lote (sin lotes, el del presupuesto), sin monto
    grupos: list[tuple[hoja.Grupo, Avance]]  # cada etiqueta de la hoja, en su orden


def de_la_hoja(la_hoja: hoja.Hoja, *, montos: Montos = Montos.NINGUNO) -> DeLaHoja:
    """El % del lote de la hoja y el de cada etiqueta de ubicación (cada grupo de la hoja) y, a
    quien ve costos, el importe de cada grupo (`montos`), con la regla del presupuesto: sin la
    bolsa para quien no la ve. Lo que la hoja trae aparte (`otras`: ya no es de este lote) no
    cuenta. Pondera con los importes del % físico de las partidas de la hoja, solo de ellas, y el
    paso que la hoja ya trae de cada una."""
    pesos = _de_unas(
        la_hoja.presupuesto,
        [fila.partida for fila in la_hoja.filas],
        pasos={(fila.partida.pk, fila.partida.lote_id): fila.paso for fila in la_hoja.filas},
        montos=montos,
    )
    grupos = [
        (grupo, pesos.avance(fila.partida for fila in grupo.filas)) for grupo in la_hoja.grupos
    ]
    # El del lote, sin monto: el importe va solo en los grupos.
    return DeLaHoja(replace(_suma(avance for _, avance in grupos), importe=None), grupos)


def por_posicion(presupuesto: Presupuesto) -> list[tuple[vigente.Posicion, Avance]]:
    """Cada posición del presupuesto (la partida en todos los lotes), en el orden del árbol, con
    su % en todos ellos, sin importes ni la que una versión dejó fuera de los lotes (si no tiene
    más que a ella, `Avance.solo_fuera`). Lee las partidas una vez, para los pesos y para armar
    las posiciones."""
    todo = _de_todo(presupuesto, Montos.NINGUNO)
    return [
        (p, todo.pesos.avance(p.partidas))
        for p in vigente.posiciones(presupuesto, vigentes=todo.partidas)
    ]


@dataclass(frozen=True)
class EnSuLote:
    """Una partida de la posición (la misma partida en uno de los lotes) con su paso de hoy y su
    avance; la que quedó fuera de los lotes no tiene % que decir (`Avance.solo_fuera`)."""

    partida: PartidaDeControl
    paso: int
    avance: Avance


@dataclass(frozen=True)
class DeLaPosicion:
    """La partida en todos los lotes, sin importes."""

    # El de todos sus lotes, sin la que una versión dejó fuera de ellos (si no tiene más que a
    # ella, `Avance.solo_fuera`).
    avance: Avance
    filas: list[EnSuLote]  # cada partida de la posición, en su orden; la de fuera, también


def de_la_posicion(posicion: vigente.Posicion) -> DeLaPosicion:
    """Pondera con los importes del % físico de las partidas de la posición, solo de ellas."""
    pesos = _de_unas(posicion.presupuesto, posicion.partidas)
    filas = [EnSuLote(p, pesos.paso(p), pesos.de(p)) for p in posicion.partidas]
    return DeLaPosicion(_suma(f.avance for f in filas), filas)


@dataclass(frozen=True)
class DelGrupo:
    grupo: Grupo  # sus filas son las de la pantalla
    avance: Avance  # el de sus lotes juntos


def por_grupo(grupos: list[Grupo] | None, avance=lambda fila: fila.avance) -> list[DelGrupo] | None:
    """Cada grupo de filas de lotes (`ficha_del_lote.por_clasificacion`) con el avance de todas
    juntas; `avance(fila)` da el de cada fila (por omisión `fila.avance`, el de `DelLote`). None
    sin grupos (con «ninguno» la lista va plana). El importe del grupo es el que traen sus filas:
    si a quien pregunta no se le muestran, tampoco el del grupo."""
    if grupos is None:
        return None
    return [DelGrupo(g, _suma(avance(fila) for fila in g.filas)) for g in grupos]
