"""Las reglas del programa semanal, en un solo lugar (ADR 0008 con su enmienda, 0011 y 0013). Las
aplica `actividades.guardar` (la hoja del lote, la captura en masa y la reprogramación sugerida);
la hoja pregunta a `admite` qué ofrece la celda de una partida al 100 % y a `marcas` qué no se
edita (la semana congelada y los pasos que no superan el avance los resuelve ella, con las mismas
reglas), y el cumplimiento y los suministros preguntan qué actividad cuenta.

    PASOS                                -> (25, 50, 75, 100): los que se programan
    POR_PASOS                            -> el porqué, cuando un paso no es uno de ellos
    Marca                                -> RETIRADA o PENDIENTE: por qué una actividad no cuenta
    Marcada(marca, rotulo)               -> la marca y lo que dice su fila (dónde está hoy, si se
                                            sabe)
    marcadas(obra, pares)                -> {(partida, pk del lote): Marcada | None}
    Cambio(partida, lote, semana, paso)  -> lo que se pide; `paso=None` borra la actividad
    en_su_lote(obra, cambios)            -> {(pk de la partida, pk del lote): NoSeCaptura | None}
    rechazos(obra, cambios, motivos=, hoy=None)
                                         -> {(pk de la partida, pk del lote): NoSePuede}
    NoSePuede(clase, frase, avance)      -> por qué no: su clase (`Porque`), la frase completa y
                                            el avance validado que se leyó
    porque_fuera_de_los_lotes(partida)   -> el porqué de la que quedó fuera de los lotes
    admite(avance, guardado)             -> Admite(pasos, quitar, porque): qué admite una celda
    avance_conocido(obra)                -> bool: ¿el avance de la obra ya se conoce?
    avance_conocido_con(saldo)           -> bool: lo mismo, con su saldo inicial ya leído
    SALDO_ABIERTO                        -> el aviso, cuando no se conoce
    aviso_del_saldo(avance_conocido)     -> SALDO_ABIERTO, o "" si el avance se conoce

`marcadas` y `en_su_lote` preguntan qué partidas están pendientes para control de obra
(`avance.reglas.por_que_no`), solo por las de sus pares. `rechazos` recibe la respuesta de
`en_su_lote` (`motivos`): así `actividades.guardar` pregunta antes del candado de la obra y la
aplica bajo él sin leer el presupuesto.

- Solo se editan las 4 semanas siguientes a la en curso (`semanas.editables`); la en curso está
  congelada y nadie la desbloquea.
- El paso esperado es acumulado y va por los pasos del avance (sus atajos), sin el 0 (sin
  actividad se borra).
- Qué partida se programa en qué lote lo dice `avance.reglas.por_que_no`: la retirada (o su
  lote, o movida a otro lote o fuera de los lotes por una versión nueva) y la pendiente para
  control de obra no se programan. Su actividad ya guardada se conserva marcada (`marcadas`), no
  se edita y no cuenta. La de la movida y la de fuera de los lotes se marcan como la retirada,
  pero su fila dice dónde está hoy la partida (`Marcada.rotulo`, con las palabras de la hoja de
  avance: `avance.reglas.donde_esta_hoy`).
- El paso esperado supera el avance validado al capturar: una partida al 100 % no se programa.
- Las semanas editables de una partida en un lote no bajan de una a la siguiente: bajar una que
  deja otra posterior por debajo se rechaza. Las semanas congeladas no entran en la cuenta: lo
  esperado ahí ya pasó y lo mide el cumplimiento; el piso del programa es el avance validado.
- La que una versión dejó fuera de los lotes (`PartidaDeControl.fuera_de_los_lotes`) no tiene
  ubicación y no se programa (#471), ni desde su lote viejo ni sin lote. Sin lote es pendiente,
  sea de la rama modelo o réplica (#486), pero el porqué que se dice es el de estar fuera de los
  lotes, más preciso: se revisa antes que el de pendiente, y las reglas de su avance y de las
  semanas que no bajan no le llegan.

Los cambios de una misma partida en un mismo lote se revisan juntos, contra lo guardado; el
primer porqué que aplique es el de todos ellos.

**El saldo inicial abierto** (spec #792): mientras control de obra captura el saldo inicial de
avance (`avance.saldo_inicial.abierto`), el avance de la obra no se conoce: los pasos del saldo
viven aparte hasta su cierre y `avance.capturas` lee 0. `avance_conocido` lo pregunta, una vez
por pantalla y sin tomar la obra. La hoja del lote, «Programar en varios lotes» y el programa de
suministros funcionan igual y dicen `SALDO_ABIERTO`; la requisición propuesta no se genera ni se
ofrece generarla de nuevo hasta el cierre (`programa.propuestas`).
"""

import datetime
import itertools
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum

from django.utils import timezone

from avance import capturas, saldo_inicial
from avance import reglas as del_avance
from avance.reglas import NoSeCaptura
from cuentas.fechas import fecha
from presupuesto.ficha_del_lote import FUERA_DE_LOS_LOTES
from presupuesto.models import Lote, PartidaDeControl
from programa import semanas
from programa.models import ActividadProgramada

PASOS = tuple(paso for paso in del_avance.ATAJOS if paso)
POR_PASOS = "El programa va por pasos: 25, 50, 75 o 100 %."
SALDO_ABIERTO = (
    "Control de obra está capturando el saldo inicial de avance: el avance se lee en 0 hasta "
    "que lo cierre."
)


def avance_conocido(obra) -> bool:
    """¿El avance de la obra ya se conoce? No, mientras su saldo inicial de avance está abierto:
    el paso de hoy se lee en 0 hasta el cierre (`SALDO_ABIERTO`). Una consulta: llamarla una vez
    por pantalla. No toma la obra."""
    return not saldo_inicial.abierto(obra)


def avance_conocido_con(saldo) -> bool:
    """`avance_conocido` con el saldo inicial de avance de la obra ya leído
    (`avance.saldo_inicial.de`, None si no tiene): quien además necesita su hora de cierre (la
    revisión de la propuesta) lo lee una sola vez."""
    return saldo is None or not saldo.abierto


def aviso_del_saldo(conocido: bool) -> str:
    """Lo que dice la pantalla del saldo inicial de avance: `SALDO_ABIERTO` si el avance de la
    obra no se conoce (`avance_conocido`); si se conoce, nada."""
    return "" if conocido else SALDO_ABIERTO


class Marca(Enum):
    """Por qué una actividad guardada se conserva marcada, no se edita y no cuenta."""

    RETIRADA = "retirada"  # su partida o su lote ya no están, o la partida ya no es de este lote
    PENDIENTE = "pendiente para control de obra"


@dataclass(frozen=True)
class Marcada:
    """La marca de una actividad guardada (`Marca`) y lo que dice su fila: el `value` de la
    marca o, de la partida que hoy es de otro lote o quedó fuera de los lotes, dónde está hoy
    («ahora en Entrega de Edificio 2», «ahora fuera de los lotes»)."""

    marca: Marca
    rotulo: str


_MARCA = {
    NoSeCaptura.DE_OTRA_OBRA: Marca.RETIRADA,
    NoSeCaptura.LOTE_RETIRADO: Marca.RETIRADA,
    NoSeCaptura.PARTIDA_RETIRADA: Marca.RETIRADA,
    NoSeCaptura.EN_OTRO_LOTE: Marca.RETIRADA,
    NoSeCaptura.FUERA_DE_LOS_LOTES: Marca.RETIRADA,
    NoSeCaptura.PENDIENTE: Marca.PENDIENTE,
}

_NO_SE_PROGRAMA = {
    NoSeCaptura.DE_OTRA_OBRA: "«{}» no es de esta obra.",
    NoSeCaptura.LOTE_RETIRADO: "«{}» es de un lote retirado: no se programa.",
    NoSeCaptura.PARTIDA_RETIRADA: "«{}» ya no está en el presupuesto vigente: no se programa.",
    NoSeCaptura.EN_OTRO_LOTE: "«{}» ya es de otro lote: se programa donde está hoy.",
    NoSeCaptura.PENDIENTE: "«{}» está pendiente para control de obra: no se programa.",
}


class Porque(Enum):
    """La clase de un porqué de `rechazos`, además de su frase: quien resume muchos rechazos
    (la pantalla de varios lotes) lo hace con ella, sin leer las frases."""

    SEMANA = "la semana no se programa"  # no es una de las 4 editables
    PASO = "no va por pasos"
    FUERA_DE_LOS_LOTES = "fuera de los lotes"
    RETIRADA = "retirada"  # de otra obra, su lote retirado, retirada o ya de otro lote
    PENDIENTE = "pendiente para control de obra"
    AL_100 = "ya está al 100 %"
    NO_SUPERA_SU_AVANCE = "el paso no supera su avance"
    NO_BAJA = "el programa no baja de una semana a otra"


_CLASE = {
    NoSeCaptura.DE_OTRA_OBRA: Porque.RETIRADA,
    NoSeCaptura.LOTE_RETIRADO: Porque.RETIRADA,
    NoSeCaptura.PARTIDA_RETIRADA: Porque.RETIRADA,
    NoSeCaptura.EN_OTRO_LOTE: Porque.RETIRADA,
    NoSeCaptura.PENDIENTE: Porque.PENDIENTE,
}


@dataclass(frozen=True)
class NoSePuede:
    """Por qué no se pueden los cambios de una partida en un lote: la clase, la frase completa
    (la que dicen la hoja del lote y la reprogramación sugerida) y el avance validado que las
    reglas leyeron."""

    clase: Porque
    frase: str
    avance: int


def porque_fuera_de_los_lotes(partida: PartidaDeControl) -> str:
    """Por qué no se programa la que una versión dejó fuera de los lotes: no tiene ubicación."""
    return f"«{partida.nombre}» está {FUERA_DE_LOS_LOTES.lower()}: no se programa."


@dataclass(frozen=True)
class Admite:
    """Qué admite una celda del programa según el avance validado y el paso guardado: los pasos
    que se pueden elegir, si lo guardado se puede quitar y, si la partida no se programa, la
    clase del porqué (su `value` es el porqué corto)."""

    pasos: tuple[int, ...]
    quitar: bool
    porque: Porque | None = None


def admite(avance: int, guardado: int | None) -> Admite:
    """Al 100 %, ningún paso nuevo (`Porque.AL_100`) y lo guardado se quita: el guardado acepta
    borrar y rechaza cualquier paso (`rechazos`). Por debajo, los `PASOS`; cuáles superan el
    avance, la semana congelada, el lote retirado y la marca los resuelve quien pregunta."""
    quitar = guardado is not None
    if avance == 100:
        return Admite((), quitar, Porque.AL_100)
    return Admite(PASOS, quitar)


def marcadas(obra, pares) -> dict:
    """Para cada par `(partida, pk del lote)`, por qué su actividad no cuenta y lo que dice su
    fila (`Marcada`), o None si cuenta (y se edita en las semanas editables). Lee lo que deciden
    las partidas de los pares: llamarla una vez por pantalla con todos los pares. El lote de hoy
    de la partida viene con ella (`vigente.para_nombrar`)."""
    pares = list(pares)
    motivos = del_avance.por_que_no(obra, pares) if pares else {}
    return {par: _marcada(m, par[0]) if m else None for par, m in motivos.items()}


def _marcada(motivo: NoSeCaptura, partida) -> Marcada:
    marca = _MARCA[motivo]
    return Marcada(marca, del_avance.donde_esta_hoy(motivo, partida) or marca.value)


@dataclass(frozen=True)
class Cambio:
    """Lo que se pide para una partida de control en un lote (None sin lotes) y una semana: su
    paso esperado, o None para borrar la actividad. La partida y el lote traen lo de nombrarlos
    (`vigente.partidas`, `vigente.para_nombrar`)."""

    partida: PartidaDeControl
    lote: Lote | None
    semana: datetime.date  # el día de inicio de la semana de la obra
    paso: int | None

    @property
    def par(self) -> tuple[int, int | None]:
        return (self.partida.pk, self.lote.pk if self.lote else None)


def en_su_lote(obra, cambios) -> dict:
    """Para cada par `(pk de la partida, pk del lote)` de los cambios, si la partida se programa
    en ese lote (None) o por qué no (`avance.reglas.por_que_no`). Es lo que se revisa del
    presupuesto: no depende de lo guardado ni del avance, y `actividades.guardar` lo pregunta
    antes del candado de la obra."""
    primeros: dict[tuple, Cambio] = {}
    for cambio in cambios:
        primeros.setdefault(cambio.par, cambio)
    if not primeros:
        return {}
    motivos = del_avance.por_que_no(obra, [(c.partida, par[1]) for par, c in primeros.items()])
    return {par: motivos[(c.partida, par[1])] for par, c in primeros.items()}


def rechazos(obra, cambios, *, motivos: dict, hoy: datetime.date | None = None) -> dict:
    """Por qué no se pueden los cambios de cada par `(pk de la partida, pk del lote)`
    (`NoSePuede`); los que se pueden no salen. Lee lo guardado y el avance validado a `hoy`, de
    una vez para todos. `motivos`: lo que respondió `en_su_lote` para (al menos) esos cambios."""
    cambios = list(cambios)
    hoy = hoy or timezone.localdate()
    por_par: dict[tuple, list[Cambio]] = defaultdict(list)
    for cambio in cambios:
        por_par[cambio.par].append(cambio)
    if not por_par:
        return {}
    primeros = {par: lista[0] for par, lista in por_par.items()}
    avance = capturas.pasos([(c.partida, par[1]) for par, c in primeros.items()], al=hoy)
    editables = [s.inicio for s in semanas.editables(obra, hoy)]
    guardadas: dict[tuple, dict[datetime.date, int]] = defaultdict(dict)
    for partida, lote, semana, paso in ActividadProgramada.objects.filter(
        obra=obra, semana__in=editables, partida__in=[par[0] for par in por_par]
    ).values_list("partida", "lote", "semana", "paso"):
        guardadas[(partida, lote)][semana] = paso

    resultado = {}
    for par, lista in por_par.items():
        motivo = _rechazo(
            lista,
            motivos[par],
            avance[par],
            guardadas[par],
            editables,
        )
        if motivo:
            resultado[par] = motivo
    return resultado


def _rechazo(lista, motivo, avance, guardadas, editables) -> NoSePuede | None:
    partida = lista[0].partida
    nombre = partida.en(lista[0].lote)

    def porque(clase: Porque, frase: str) -> NoSePuede:
        return NoSePuede(clase, frase, avance)

    for cambio in lista:
        if cambio.semana not in editables:
            return porque(
                Porque.SEMANA,
                f"La semana del {fecha(cambio.semana)} no se programa: solo las 4 siguientes a "
                "la en curso.",
            )
        if cambio.paso is not None and cambio.paso not in PASOS:
            return porque(Porque.PASO, POR_PASOS)
    if motivo is NoSeCaptura.FUERA_DE_LOS_LOTES or (
        motivo is NoSeCaptura.PENDIENTE and partida.fuera_de_los_lotes
    ):
        return porque(Porque.FUERA_DE_LOS_LOTES, porque_fuera_de_los_lotes(partida))
    if motivo is not None:
        return porque(_CLASE[motivo], _NO_SE_PROGRAMA[motivo].format(nombre))
    pasos = [c.paso for c in lista if c.paso is not None]
    if pasos and avance == 100:
        return porque(Porque.AL_100, f"«{nombre}» ya está al 100 %: no se programa.")
    if pasos and min(pasos) <= avance:
        return porque(
            Porque.NO_SUPERA_SU_AVANCE,
            f"El paso esperado de «{nombre}» debe superar su avance ({avance} %).",
        )
    serie = dict(guardadas)
    for cambio in lista:
        if cambio.paso is None:
            serie.pop(cambio.semana, None)
        else:
            serie[cambio.semana] = cambio.paso
    for (antes, de), (despues, a) in itertools.pairwise(sorted(serie.items())):
        if a < de:
            return porque(
                Porque.NO_BAJA,
                f"«{nombre}» quedaría en {a} % la semana del {fecha(despues)}, por debajo de "
                f"los {de} % de la del {fecha(antes)}: el programa no baja de una semana a otra.",
            )
    return None
