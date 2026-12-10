"""«Agregar por insumo», paso 3 (spec #622): las celdas de los insumos elegidos, en los lotes
marcados. No guarda nada ni pregunta por permisos: lo escrito lo agrega
`requisiciones.agregar_en_celdas`.

Una **celda** es un insumo en una partida de control y su lote. Para cada insumo salen las
partidas de las posiciones cuya explosión lo pide (la de la partida que manda,
`Posicion.manda`), en los lotes marcados (o en un presupuesto sin lotes marcado, o en «Fuera de
los lotes» marcado), con explosión
mayor que cero y saldo por requisitar de 0.0001 o más (`compras.models.se_puede_pedir`, en
unidad de Opus), contando lo que la requisición ya lleva (`saldo.saldos` con `borrador`). Las
que ya no tienen saldo no salen (`Captura.sin_saldo` las cuenta), tampoco la de un resto menor,
el que deja pedir su sugerencia cuando lo que falta trae más decimales (#689); salvo la que llegó
escrita en un envío: el saldo se le acabó mientras se capturaba, y lo escrito no se pierde (pide
motivo al agregar). Lo que suman el lote, la partida, el agrupador y la lista no cuenta esos
restos (`_lo_que_cuenta`).

**Fuera de los lotes** (#732). Lo que la posición ofrece sin lote (`Posicion.se_ofrecen_sin_lote`:
cada partida de la que tiene todas fuera de los lotes) va, si su presupuesto lleva «Fuera de los
lotes» marcado, en un lote más con ese nombre, después de los suyos (`EnLote.clave`, la de lo sin
lote en la requisición: `presupuesto-<pk>`), con las mismas reglas que cualquier celda; lo escrito
se agrega a esa partida, sin lote. La que quedó fuera en una posición con alguna partida en un lote
no es celda (`Posicion.no_se_ofrecen`): la carga sigue a la de su lote, y cada insumo que la
posición pide lo dice (`DeInsumo.no_se_ofrecen`) si su presupuesto tiene algo marcado.

«Agregar otra partida» (#643): cada insumo ofrece (`DeInsumo.otras`) las posiciones con alguna
partida en lo marcado que no es celda suya, porque no lo piden o ya no tienen saldo. Las que se
eligen (`otras`) suman sus partidas en lo marcado a las celdas del insumo (`Celda.otra`), sin
sugerencia: lo que se les escriba rebasa y pide motivo. El insumo sin ninguna celda (el agotado en
lo marcado) sale igual, sin celdas: su única entrada es «Agregar otra partida», que le ofrece todas
las posiciones de lo marcado.

La explosión de las que mandan y los saldos se leen una vez por presupuesto, para todos los
insumos y lotes: el número de consultas no crece con ellos.

- `captura(requisicion, insumos, marcados, escritas=, otras=) -> Captura`: los insumos, con
  celdas o sin ellas, en el orden en que llegan, cada uno con sus `lotes` (`EnLote`:
  presupuesto por presupuesto y sus lotes, en el orden de `marcados`, y al final de los suyos
  «Fuera de los lotes»; un presupuesto sin lotes es uno, con su nombre), sus `partidas`
  (`EnPartida`: sus posiciones, presupuesto por presupuesto en el orden del árbol), sus `otras`
  y sus `no_se_ofrecen`. `Captura.elegir` da el insumo y el lote que
  pide la dirección.
- «Por agrupador» (`agrupadores` del insumo o de un lote, #644): sus partidas sumadas por su
  agrupador, como en la requisición (`por_insumo`): la partida sin agrupador es el suyo.
- `Captura.demasiadas_sin_javascript`: lo que la pantalla manda sin JavaScript
  (`Captura.campos_sin_javascript`) pasa del tope de campos por envío; la pantalla lo avisa.
- Lo que falta y lo que ya lleva van en unidad de Opus; la pantalla los pasa a la unidad en que
  se captura cada insumo (`compras.forms.UnidadDelInsumo`). La sugerencia de cada celda es lo que
  le falta en esa unidad hacia abajo a los decimales de la captura (`Celda.sugerencia_en`):
  capturarla nunca pide motivo. La celda de «Agregar otra partida» no sugiere nada. En una unidad
  de compra, lo que falta en el lote, la partida, el agrupador y la lista es lo que suman las
  sugerencias de sus celdas que cuentan (`falta_en`, #740); en la de Opus, lo que suman sus
  celdas.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import NamedTuple

from django.db.models import Sum

from almacen.unidades import Unidad
from compras import campos_por_envio, saldo
from compras.models import DECIMALES_DE_LA_CAPTURA, VIVOS, RenglonDeRequisicion, se_puede_pedir
from cuentas import enviados
from presupuesto import vigente
from presupuesto.agrupar import Grupo, por_etiqueta
from presupuesto.ficha_del_lote import FUERA_DE_LOS_LOTES

CERO = Decimal(0)


@dataclass(frozen=True)
class Celda:
    """Un insumo en una partida de control (en su lote). `falta`: lo por requisitar, contando lo
    que la requisición ya lleva ahí (`ya`); los dos en unidad de Opus. El nombre es el de su
    posición, en dos partes (`Posicion.partes_del_nombre`)."""

    insumo: object
    partida: object
    posicion: int
    agrupador: str
    propio: str
    lote: str  # la clave de su `EnLote`
    nombre_del_lote: str
    falta: Decimal
    ya: Decimal
    # Si llegó por «Agregar otra partida»: su partida no pide el insumo o ya no tiene saldo, así
    # que no sugiere nada y lo que se le escriba rebasa.
    otra: bool = False

    @property
    def campo(self) -> str:
        """El nombre de su campo en el formulario: su insumo y su partida (de él lo lee
        `insumo_del_campo`)."""
        return f"q-{self.insumo.pk}-{self.partida.pk}"

    def sugerencia_en(self, unidad: Unidad) -> Decimal:
        """Lo que le falta, en `unidad` hacia abajo a los decimales de la captura: capturarla
        nunca pide motivo (`Unidad.tope_desde_opus`, la regla del máx). La pantalla no la
        muestra en la de «Agregar otra partida» (`otra`)."""
        return unidad.tope_desde_opus(max(self.falta, CERO), DECIMALES_DE_LA_CAPTURA)

    @property
    def nombre(self) -> str:
        """«Muros · Entrega de Edificio 1»."""
        partida = f"{self.agrupador} › {self.propio}" if self.agrupador else self.propio
        return f"{partida} · {self.nombre_del_lote}"


def _lo_que_cuenta(falta: Decimal) -> Decimal:
    """Lo que falta, como lo suman el lote, la partida, el agrupador y la lista: lo que no se puede
    pedir (lo rebasado, o un resto menor a 0.0001, `se_puede_pedir`) cuenta como nada, también en
    la celda que sale por «Agregar otra partida» o porque llegó escrita (#689)."""
    return falta if se_puede_pedir(falta) else CERO


_CAMPO_DE_CELDA = re.compile(r"q-(\d+)-\d+")


def insumo_del_campo(nombre: str) -> int | None:
    """El pk del insumo del campo de una celda (`Celda.campo`); None si `nombre` no es uno, o
    si su pk no se lee (`cuentas.enviados`)."""
    m = _CAMPO_DE_CELDA.fullmatch(nombre)
    return enviados.entero(m[1]) if m else None


def _falta(celdas) -> Decimal:
    return sum((_lo_que_cuenta(c.falta) for c in celdas), CERO)


class _SumaCeldas:
    """Lo que suma las celdas del insumo (`celdas`): el lote, la partida, el agrupador y el
    insumo en la lista. `falta`, en unidad de Opus; `falta_en`, como se lee en una unidad."""

    @property
    def falta(self) -> Decimal:
        return _falta(self.celdas)

    def falta_en(self, unidad: Unidad) -> Decimal:
        """Lo que falta, en `unidad`. En la de Opus, lo que suman sus celdas (`falta`, como
        `Unidad.desde_opus`). En una de compra, lo que suman las sugerencias de las que cuentan
        en esa unidad (`Celda.sugerencia_en`, cada una hacia abajo; #740): lo que «lo que falta»
        escribe en ellas. Redondear la suma diría «0.0001 caja» de un lote cuyas celdas sugieren 0,
        e ir hacia abajo sobre ella, «27.9437 caja» de seis que suman 27.9435."""
        if unidad.es_de_opus:
            return unidad.desde_opus(self.falta)
        return sum((c.sugerencia_en(unidad) for c in self.celdas if _lo_que_cuenta(c.falta)), CERO)


@dataclass(frozen=True)
class Agrupador(_SumaCeldas):
    """Las partidas de un agrupador (por su nombre), en el orden del árbol: posiciones
    (`EnPartida`) en «Todos los lotes» o celdas en un lote. `celdas`: las de todas ellas."""

    nombre: str
    partidas: list
    celdas: list[Celda]


def _por_agrupador(partidas) -> list[Agrupador]:
    """`partidas`: lo que lleva `agrupador` y `propio` (las dos partes de su nombre): las
    posiciones (`EnPartida`, con sus celdas) o las celdas (`Celda`)."""
    suyas: dict[str, list] = {}
    for en in partidas:
        suyas.setdefault(en.agrupador or en.propio, []).append(en)
    return [
        Agrupador(
            nombre,
            de_el,
            [c for en in de_el for c in (en.celdas if isinstance(en, EnPartida) else [en])],
        )
        for nombre, de_el in suyas.items()
    ]


@dataclass(frozen=True)
class EnPartida(_SumaCeldas):
    """Una posición con las celdas del insumo en ella: en todos sus lotes (`DeInsumo.partidas`)
    o en uno (`EnLote.celdas`)."""

    clave: int
    agrupador: str
    propio: str
    celdas: list[Celda]


@dataclass(frozen=True)
class EnLote(_SumaCeldas):
    """Un lote marcado (o un presupuesto sin lotes) con las celdas del insumo en él, en el orden
    del árbol. `clave`: la que va en la dirección."""

    clave: str
    nombre: str
    celdas: list[Celda]

    @property
    def agrupadores(self) -> list[Agrupador]:
        return _por_agrupador(self.celdas)


@dataclass(frozen=True)
class Otra:
    """Una posición que «Agregar otra partida» ofrece para un insumo: tiene partidas en los lotes
    marcados que no son celdas suyas. `partida`: la primera de ellas, la que la elige."""

    posicion: object  # vigente.Posicion
    partida: object

    @property
    def nombre(self) -> str:
        return self.posicion.nombre

    @property
    def etiqueta(self) -> str:
        return self.posicion.etiqueta


@dataclass(frozen=True)
class DeInsumo(_SumaCeldas):
    insumo: object
    lotes: list[EnLote]
    partidas: list[EnPartida]
    # Lo que ofrece «Agregar otra partida», agrupado por etiqueta (`agrupar.por_etiqueta`; con
    # varios presupuestos marcados, cada grupo lleva el nombre del suyo).
    otras: list[Grupo] = field(default_factory=list)
    # Las posiciones que lo piden, de un presupuesto con algo marcado, con partidas que quedaron
    # fuera de los lotes y no se ofrecen (`vigente.Posicion.no_se_ofrecen`), en el orden del árbol.
    no_se_ofrecen: list = field(default_factory=list)

    @property
    def celdas(self) -> list[Celda]:
        return [celda for lote in self.lotes for celda in lote.celdas]

    @property
    def agrupadores(self) -> list[Agrupador]:
        return _por_agrupador(self.partidas)


@dataclass(frozen=True)
class Captura:
    insumos: list[DeInsumo]
    sin_saldo: int

    @property
    def celdas(self) -> list[Celda]:
        return [celda for insumo in self.insumos for celda in insumo.celdas]

    @property
    def campos_sin_javascript(self) -> int:
        """Lo que manda la pantalla sin JavaScript, que envía todas las celdas: cada celda, la
        unidad y el motivo de cada insumo, su «Agregar otra partida» si lo trae y, si alguno lo
        trae, el «Agregar» que se pulsa (uno: el de un insumo), y el campo del CSRF."""
        de_cada_insumo = sum(2 + bool(insumo.otras) for insumo in self.insumos)
        pulsado = any(insumo.otras for insumo in self.insumos)
        return campos_por_envio.con_el_csrf(len(self.celdas) + de_cada_insumo + pulsado)

    @property
    def demasiadas_sin_javascript(self) -> bool:
        """¿Lo que manda sin JavaScript pasa del tope de campos por envío
        (`compras.campos_por_envio`)? Django lo rechazaría con un 400. Con JavaScript solo
        viajan las celdas llenas."""
        return campos_por_envio.pasa_del_tope(self.campos_sin_javascript)

    def elegir(
        self, *, insumo: str | None, lote: str | None
    ) -> tuple[DeInsumo | None, EnLote | None]:
        """El insumo (su pk, como texto) y el lote (su `EnLote.clave`) que pide la dirección: lo
        que no esté cae en el primer insumo y en «Todos los lotes» (lote None)."""
        if not self.insumos:
            return None, None
        elegido = next((d for d in self.insumos if str(d.insumo.pk) == insumo), self.insumos[0])
        return elegido, next((suyo for suyo in elegido.lotes if suyo.clave == lote), None)


class _Lugar(NamedTuple):
    """Dónde va una celda: su presupuesto (en el orden de `marcados`), su lote (en el de sus
    lotes marcados) y su posición (en el del árbol). Así ordenadas van por lote; por posición,
    con `en_el_arbol`."""

    presupuesto: int
    lote: int
    posicion: int

    @property
    def en_el_arbol(self) -> tuple[int, int, int]:
        """Para ordenar por posición: el presupuesto, la posición y, en ella, el lote."""
        return (self.presupuesto, self.posicion, self.lote)


class _Candidata(NamedTuple):
    """Un insumo (`insumo`, su pk) en una partida de lo marcado que puede ser celda suya: la pide
    su explosión o se eligió con «Agregar otra partida» (`agregada`)."""

    lugar: _Lugar
    posicion: object  # vigente.Posicion
    partida: object
    lote: str  # la clave de su `EnLote`
    nombre_del_lote: str
    insumo: int
    agregada: bool


def _clave_sin_lotes(presupuesto) -> str:
    """La `EnLote.clave` de un presupuesto sin lotes, o de «Fuera de los lotes» en uno con lotes:
    la de lo sin lote en la requisición (`por_insumo.clave_del_lote`)."""
    return f"presupuesto-{presupuesto.pk}"


def captura(
    requisicion,
    insumos,
    marcados: list[tuple],
    *,
    escritas: Iterable[str] = (),
    otras: Mapping[int, Iterable] | None = None,
) -> Captura:
    """Las celdas de `insumos` en lo marcado en el paso 2: `marcados`, [(presupuesto, sus lotes
    marcados, vigentes y en su orden, si va «Fuera de los lotes»)], los presupuestos en el orden
    común; un presupuesto sin lotes va con la lista vacía y sin «Fuera de los lotes», entero.
    `escritas`: los campos (`Celda.campo`) que llegaron con algo en el envío. `otras`: {pk del
    insumo: partidas elegidas en «Agregar otra partida»}, que ya admiten cargos: cada una trae las
    de su posición en lo marcado."""
    insumos = list(insumos)
    escritas = set(escritas)
    pks = {insumo.pk for insumo in insumos}
    elegidas = {
        pk: {partida.pk for partida in suyas} for pk, suyas in (otras or {}).items() if pk in pks
    }

    candidatas: list[_Candidata] = []
    saldos: dict[saldo.Clave, saldo.Saldo] = {}
    # Las posiciones con partidas en lo marcado, por presupuesto: lo que «Agregar otra partida»
    # puede ofrecer.
    en_lo_marcado: list[tuple[object, list[tuple]]] = []
    no_se_ofrecen: dict[int, list] = {pk: [] for pk in pks}
    for n, (presupuesto, lotes, con_fuera) in enumerate(marcados):
        con_lotes = presupuesto.nivel_de_lotificacion is not None
        suyos = {lote.pk: lote for lote in lotes}
        lugar_del_lote = {pk: lugar for lugar, pk in enumerate(suyos)}
        posiciones = vigente.posiciones(presupuesto)
        de_las_que_mandan = vigente.explosion_por_partida([p.manda for p in posiciones])
        replicas = []
        del_presupuesto = []
        en_lo_marcado.append((presupuesto, del_presupuesto))
        for orden, posicion in enumerate(posiciones):
            piden = {
                e.insumo.pk
                for e in de_las_que_mandan.get(posicion.manda, [])
                if e.insumo.pk in pks and e.cantidad
            }
            if posicion.no_se_ofrecen:
                for pk in piden:
                    no_se_ofrecen[pk].append(posicion)
            if con_lotes:
                en_el_lote = [p for p in posicion.en_sus_lotes if p.lote_id in suyos]
                # «Fuera de los lotes»: cada partida de la posición con todas fuera de ellos.
                en_el_lote += posicion.se_ofrecen_sin_lote if con_fuera else []
            else:  # sin lotes: ninguna lleva lote, pero tampoco la que quedó fuera de ellos
                en_el_lote = [p for p in posicion.partidas if not p.fuera_de_los_lotes]
            if not en_el_lote:
                continue
            del_presupuesto.append((posicion, en_el_lote))
            de_la_posicion = {p.pk for p in posicion.partidas}
            agregada = {pk for pk, suyas in elegidas.items() if suyas & de_la_posicion}
            if not (piden or agregada):
                continue
            for partida in en_el_lote:
                replicas.append(partida)
                if partida.lote_id is not None:
                    lote = str(partida.lote_id)
                    nombre = suyos[partida.lote_id].nombre
                    lugar = lugar_del_lote[partida.lote_id]
                elif con_lotes:  # «Fuera de los lotes», después de sus lotes
                    lote, lugar = _clave_sin_lotes(presupuesto), len(suyos)
                    nombre = FUERA_DE_LOS_LOTES
                else:
                    lote, nombre, lugar = _clave_sin_lotes(presupuesto), presupuesto.nombre, 0
                for pk in piden | agregada:
                    candidatas.append(
                        _Candidata(
                            _Lugar(n, lugar, orden),
                            posicion,
                            partida,
                            lote,
                            nombre,
                            pk,
                            pk in agregada,
                        )
                    )
        if replicas:
            saldos |= saldo.saldos(replicas, borrador=requisicion)

    ya = _lo_que_ya_lleva(requisicion, pks, {c.partida.pk for c in candidatas})
    por_pk = {insumo.pk: insumo for insumo in insumos}
    sin_saldo = 0
    celdas: dict[int, list[tuple[_Lugar, Celda]]] = {pk: [] for pk in pks}
    for lugar, posicion, partida, lote, nombre, pk, agregada in candidatas:
        suyo = saldos.get((partida.pk, pk))
        pide = suyo is not None and suyo.explosion > 0
        if not (pide or agregada):
            continue
        celda = Celda(
            por_pk[pk],
            partida,
            posicion.clave,
            *posicion.partes_del_nombre,
            lote,
            nombre,
            suyo.por_requisitar if suyo is not None else CERO,
            ya.get((partida.pk, pk), CERO),
        )
        if not pide or (not se_puede_pedir(celda.falta) and celda.campo not in escritas):
            # No salió entre sus celdas: si se eligió con «Agregar otra partida», es una.
            if not agregada:
                sin_saldo += 1
                continue
            celda = replace(celda, otra=True)
        celdas[pk].append((lugar, celda))
    # También el que no tiene celdas (decisión del dueño, 19 nov 2026): sin ellas, se carga por
    # «Agregar otra partida».
    armados = [
        _de_insumo(insumo, celdas[insumo.pk], en_lo_marcado, no_se_ofrecen[insumo.pk])
        for insumo in insumos
    ]
    return Captura(armados, sin_saldo)


def _otras(con_celda: set[int], en_lo_marcado) -> list[Grupo]:
    """Lo que «Agregar otra partida» ofrece a un insumo cuyas celdas son `con_celda` (pk de las
    partidas): las posiciones con alguna partida en lo marcado que no es celda suya."""
    grupos = []
    for presupuesto, posiciones in en_lo_marcado:
        ofrecidas = [
            Otra(posicion, faltan[0])
            for posicion, en_el_lote in posiciones
            if (faltan := [p for p in en_el_lote if p.pk not in con_celda])
        ]
        for grupo in por_etiqueta(ofrecidas, presupuesto):
            if len(en_lo_marcado) > 1:
                grupo = replace(grupo, etiqueta=f"{presupuesto.nombre} · {grupo.etiqueta}")
            grupos.append(grupo)
    return grupos


def _lo_que_ya_lleva(requisicion, insumos, partidas) -> dict[saldo.Clave, Decimal]:
    """Lo que la requisición ya lleva de esos insumos en esas partidas, en unidad de Opus: una
    consulta."""
    if not partidas:
        return {}
    sumas = (
        RenglonDeRequisicion.objects.filter(
            requisicion=requisicion, partida__in=partidas, insumo__in=insumos, estado__in=VIVOS
        )
        .values("partida", "insumo")
        .annotate(total=Sum("cantidad_en_opus"))
    )
    return {(s["partida"], s["insumo"]): s["total"] for s in sumas}


def _de_insumo(
    insumo, celdas: list[tuple[_Lugar, Celda]], en_lo_marcado, no_se_ofrecen
) -> DeInsumo:
    """Sus celdas (con su `_Lugar`) por lote y por posición, lo que le ofrece «Agregar otra
    partida» y las posiciones que lo piden con partidas que no se ofrecen."""
    por_lote: dict[str, list[Celda]] = {}
    for _, celda in sorted(celdas, key=lambda par: par[0]):
        por_lote.setdefault(celda.lote, []).append(celda)
    lotes = [EnLote(clave, suyas[0].nombre_del_lote, suyas) for clave, suyas in por_lote.items()]
    por_posicion: dict[int, list[Celda]] = {}
    for _, celda in sorted(celdas, key=lambda par: par[0].en_el_arbol):
        por_posicion.setdefault(celda.posicion, []).append(celda)
    partidas = [
        EnPartida(clave, suyas[0].agrupador, suyas[0].propio, suyas)
        for clave, suyas in por_posicion.items()
    ]
    otras = _otras({celda.partida.pk for _, celda in celdas}, en_lo_marcado)
    return DeInsumo(insumo, lotes, partidas, otras, no_se_ofrecen)
