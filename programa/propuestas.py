"""Requisición propuesta desde el programa de suministros (#217, ADR 0013): lo que la app propone
requisitar de una semana de la obra y si el programa cambió desde entonces. La requisición la
guarda, edita y envía `compras` (`compras.propuestas`, `compras.requisiciones`).

    propuestos(obra, semana, *, resta_existencia, hoy=None)
        -> ([Propuesto], {(insumo, partida): necesidad})
    generar(obra, semana, *, reemplazar=False, hoy=None) -> Requisicion
    revisar(propuesta, *, hoy=None) -> compras.propuestas.Revision

**Cantidad** de cada insumo, en unidad de Opus (ADR 0013):

    necesidad de la semana - existencia en el almacén - pedido sin recibir, nunca negativa

En una obra que comparte almacén (`almacen.almacenes.comun`) la existencia **no** se resta: las
obras del almacén contarían con el mismo material y todas pedirían de menos. Queda la necesidad
menos lo pedido sin recibir de esa obra; la propuesta lo guarda (`compras.propuestas.crear`,
`resta_existencia`) y su pantalla enseña cuánto hay para que el residente decida. Mientras se
genera, la obra no cambia de almacén (`almacenes.compartir`): la existencia que se lee es la del
almacén con que se decidió si se resta.

La cantidad va exacta: a los decimales de la captura la pasa cada renglón, según el saldo de su
partida (`compras.propuestas`). El insumo que a `DECIMALES` (los de la captura) queda en cero no
entra. Lo requisitado que compras aún no pide **no** se resta: el ADR manda esa fórmula y la
propuesta solo mira lo que ya está en camino (pedido) o, si no comparte almacén, en obra. Si el
residente ya lo requisitó, lo verá en el saldo por requisitar, que sí lo descuenta, y edita o quita
el renglón.

**Reparto**: la cantidad de un insumo se reparte entre las partidas de control que lo piden (cada
una en su lote) en proporción a lo que pide cada una, a la precisión de una cantidad (diez
decimales) y sin que ninguna reciba más de lo que pide (necesidad 10 = 6 + 4, propuesta 3 → 1.8 y
1.2). Como cada renglón se redondea solo, su suma puede diferir de la cantidad en los decimales de
la captura (1 entre tres iguales: 0.3333 cada una). Un cargo al que a `DECIMALES` le toca cero no
lleva renglón.

**Revisión**: al generar se guarda lo que pedía el programa por insumo y partida y el avance
validado del que partía (`suministros.avance_de_la_semana`; el paso anterior es el mayor entre él
y la semana anterior programada); `revisar` lo compara con lo que pide hoy
(`suministros.necesidades`, sin almacén ni compras) partiendo de ese mismo avance. Cambió si
algún par pide otra cantidad, aparece o desaparece; se marcan los renglones propuestos de esos
pares (lo agregado a mano no lo propuso el programa). La existencia, lo pedido y el avance que se
capture después no cuentan como cambio del programa. Si la semana ya no es una de las visibles,
la revisión no ofrece generarla de nuevo (enlace vacío): ya no se puede.

**Con el saldo inicial de avance abierto** (spec #792) el avance se lee en 0 y la propuesta
pediría material de trabajo que la obra ya traía hecho: `generar` la rechaza con
`reglas.SALDO_ABIERTO` antes de preguntar si ya hay una (con una ya generada, la petición recibe
ese rechazo y no la confirmación de reemplazo), y la revisión de la que ya existía sin enviar
trae el aviso (`Revision.aviso_del_saldo`) y ningún enlace para generarla de nuevo. La pregunta es
la de `reglas` (`avance_conocido`), sin tomar la obra: si el saldo se abre en el mismo instante,
la propuesta queda como una generada antes de abrirlo.

**Al cierre del saldo inicial de avance** (spec #792): si el de la obra se cerró después de crear
la propuesta (`cerrado_en` contra `creada_en`), la revisión toma, en los pares del avance
guardado que el saldo trajo, el paso con que se cerró (sus capturas, de origen
`capturas.Origen.SALDO_INICIAL`) en lugar del avance guardado; el paso anterior sigue siendo el
mayor entre él y la semana anterior programada. Los pares que cambian partiendo del avance
guardado son cambio del programa (`Revision.cambio`); los que cambian solo por el paso del
saldo, del cierre (`Revision.cierre`), y se marcan los renglones de los dos. Una captura normal
hecha después sigue sin contar, y una propuesta enviada no se revisa. El saldo se lee una vez
por revisión: de él salen si el avance se conoce (`reglas.avance_conocido_con`) y si se cerró
después.
"""

import datetime
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.urls import reverse

from almacen import almacenes
from almacen.unidades import a_diez_decimales, hacia_abajo
from avance import capturas, saldo_inicial
from compras import propuestas
from compras.models import Requisicion
from compras.propuestas import PropuestaRechazada, Propuesto, Revision
from programa import reglas, semanas, suministros
from programa.semanas import Semana

DECIMALES = 4
_PASO = Decimal(1).scaleb(-DECIMALES)
CERO = Decimal(0)


def propuestos(
    obra, semana: Semana, *, resta_existencia: bool, hoy: datetime.date | None = None
) -> tuple[list[Propuesto], dict[tuple[int, int], Decimal]]:
    """Los renglones que propone el programa de la `semana` y lo que pide, por (pk del insumo,
    pk de la partida de control). `resta_existencia`: False si la obra comparte almacén."""
    filas = suministros.de_la_semana(obra, semana, hoy=hoy)
    renglones = []
    for fila in filas:
        ya_hay = fila.existencia if resta_existencia else CERO
        cantidad = max(fila.cantidad - ya_hay - fila.sin_recibir, CERO)
        partes = [_parte(cantidad, cargo.cantidad, fila.cantidad) for cargo in fila.cargos]
        renglones += [
            Propuesto(fila.insumo, cargo.partida, parte)
            for cargo, parte in zip(fila.cargos, partes, strict=True)
            if _se_captura(parte)
        ]
    return renglones, _por_par(filas)


def _se_captura(cantidad: Decimal) -> bool:
    """¿Llega a los decimales de la captura, al medio hacia arriba?"""
    return cantidad.quantize(_PASO, ROUND_HALF_UP) > 0


def _parte(cantidad: Decimal, pide: Decimal, total: Decimal) -> Decimal:
    """Lo que le toca de `cantidad` a quien pide `pide` de `total`: al medio hacia arriba a diez
    decimales y nunca más de lo que pide."""
    return hacia_abajo(min(a_diez_decimales(cantidad * pide / total), pide), 10)


@transaction.atomic
def generar(
    obra, semana: Semana, *, reemplazar: bool = False, hoy: datetime.date | None = None
) -> Requisicion:
    """Arma la propuesta de la `semana`. Con el saldo inicial de avance de la obra abierto,
    `compras.propuestas.PropuestaRechazada` con `reglas.SALDO_ABIERTO`, antes que nada. Si ya
    hay una, `compras.propuestas.YaHayPropuesta` salvo con `reemplazar` (la anterior se descarta
    con sus ediciones); si no queda nada que proponer, `compras.propuestas.PropuestaRechazada`.

    Comparte la liga de la obra con su almacén antes de leer nada de él: si la están conectando o
    separando, espera; y quien la quiera mover espera a que la propuesta quede."""
    if not reglas.avance_conocido(obra):
        raise PropuestaRechazada(reglas.SALDO_ABIERTO)
    almacenes.compartir([obra.pk])
    # Con esto se hace la cuenta y es lo que la propuesta guarda.
    resta_existencia = almacenes.comun(obra) is None
    renglones, necesidades = propuestos(obra, semana, resta_existencia=resta_existencia, hoy=hoy)
    return propuestas.crear(
        obra,
        semana.inicio,
        renglones,
        necesidades=necesidades,
        avance=suministros.avance_de_la_semana(obra, semana, hoy=hoy),
        resta_existencia=resta_existencia,
        reemplazar=reemplazar,
    )


def revisar(propuesta: Requisicion, *, hoy: datetime.date | None = None) -> Revision:
    obra = propuesta.obra
    semana = semanas.de(obra, propuesta.semana)
    # Una lectura para las dos preguntas: ¿se conoce el avance? ¿Se cerró después de generarla?
    saldo = saldo_inicial.de(obra)
    conocido = reglas.avance_conocido_con(saldo)
    antes = propuestas.necesidades_al_generar(propuesta)
    desde = propuestas.avance_al_generar(propuesta)
    del_programa = _distintos(antes, _pide(obra, semana, desde, hoy))
    del_cierre: set[tuple[int, int]] = set()
    if conocido and saldo is not None and saldo.cerrado_en > propuesta.creada_en:
        al_cierre = _con_el_saldo(obra, desde)
        if al_cierre != desde:
            del_cierre = _distintos(antes, _pide(obra, semana, al_cierre, hoy)) - del_programa
    distintos = del_programa | del_cierre
    propuestos = propuesta.renglones.filter(cantidad_propuesta__isnull=False)
    renglones = frozenset(
        pk
        for pk, insumo, partida in propuestos.values_list("pk", "insumo", "partida")
        if (insumo, partida) in distintos
    )
    cambio, cierre = bool(del_programa), bool(del_cierre)
    if not conocido:  # no se genera de nuevo hasta el cierre del saldo
        return Revision(cambio, renglones, enlace="", aviso_del_saldo=reglas.SALDO_ABIERTO)
    if semana.inicio not in {s.inicio for s in semanas.visibles(obra, hoy)}:
        return Revision(cambio, renglones, enlace="", cierre=cierre)  # ya pasó: no se genera
    enlace = reverse("programa:suministros", args=[obra.pk])
    return Revision(
        cambio, renglones, enlace=f"{enlace}?semana={semana.inicio.isoformat()}", cierre=cierre
    )


def _pide(obra, semana: Semana, avance, hoy) -> dict[tuple[int, int], Decimal]:
    """Lo que pide hoy el programa de la `semana` por (insumo, partida), partiendo de `avance`."""
    return _por_par(suministros.necesidades(obra, semana, hoy=hoy, avance=avance))


def _distintos(antes: dict, ahora: dict) -> set[tuple[int, int]]:
    """Los pares que piden otra cantidad, aparecen o desaparecen."""
    return {par for par in antes.keys() | ahora.keys() if antes.get(par) != ahora.get(par)}


def _con_el_saldo(obra, desde: dict[tuple[int, int | None], int]) -> dict:
    """`desde` (el avance guardado al generar, por par) con el paso con que se cerró el saldo
    inicial de avance en los pares que trajo: sus capturas, con la fecha de corte de la obra."""
    if not desde:
        return desde
    cambios = capturas.cambios_de_paso(list(desde), al=obra.fecha_de_corte)
    del_saldo = {
        par: cambio.paso
        for par, de_la_pareja in cambios.items()
        for cambio in de_la_pareja
        if cambio.origen is capturas.Origen.SALDO_INICIAL
    }
    return {**desde, **del_saldo}


def _por_par(necesidades) -> dict[tuple[int, int], Decimal]:
    por_par: dict[tuple[int, int], Decimal] = defaultdict(lambda: CERO)
    for necesidad in necesidades:
        for cargo in necesidad.cargos:
            por_par[(necesidad.insumo.pk, cargo.partida.pk)] += cargo.cantidad
    return dict(por_par)
