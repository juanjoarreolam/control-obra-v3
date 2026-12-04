"""Pagado contra valor ganado de mano de obra de una obra (ADR 0015 y su enmienda del 12 nov): lo
que se le pagó a la cuadrilla de cada maistro mayor contra lo que valía lo que avanzó a salario
base, por semana de la obra.

    de_la_obra(obra, hoy=None) -> Comparacion

    comparacion.semanas -> [DeLaSemana]   # de la primera con nómina o avance con maistro a la
                                          # en curso, en orden; vacía si no hay ninguna
    semana.renglones -> [renglon]         # cada maistro con nómina o avance esa semana, por
                                          # nombre, y al final lo «sin maistro» si lo hubo
    semana.total -> renglon               # la semana en la obra, lo «sin maistro» incluido
    comparacion.acumulado -> [renglon]    # cada maistro en todas las semanas, y lo «sin maistro»
    comparacion.previa -> renglon         # la nómina previa contra el ganado del saldo inicial
    comparacion.total -> renglon          # la obra: la previa, las semanas y lo «sin maistro»
    comparacion.sin_salario_base -> {Presupuesto: SinSalarioBase}  # los vigentes sin salario
                                          # base, con qué categorías y por qué (el aviso lo
                                          # escribe): con alguno, todo se compara a salario real

    renglon: RenglonDeLaComparacion

    renglon.maistro    # None en lo «sin maistro», en la previa y en los totales
    renglon.pagado     # None si no hay nada capturado (no es cero: la nómina puede ir atrasada)
    renglon.ganado     # el valor ganado de mano de obra (`nomina.valor_ganado`) a salario
                       # base (a salario real si la obra no lo trae), ya en centavos: las sumas
                       # y las diferencias cuadran con lo que se ve
    renglon.a_salario_real  # el mismo a salario real, como dato: no entra en la diferencia;
                       # None si la obra ya se compara a salario real
    renglon.diferencia # ganado - pagado; None si no hay pagado. En un total (de la semana o
                       # de la obra), la suma de las diferencias de los renglones con pagado:
                       # el ganado de lo aún sin nómina (nómina atrasada, lo «sin maistro»)
                       # cuenta en el ganado del total y no en su diferencia; None si ningún
                       # renglón tiene pagado

    sin_costos(comparacion) -> Comparacion  # solo lo pagado: ganado, diferencia y salario
                                            # real en None, sin lo «sin maistro» ni el aviso

Una semana con avance y sin nómina sale con el pagado vacío, sin aviso. Lo «sin maistro» de
semanas anteriores a la primera fila cuenta en su acumulado y en el total de la obra. Todo se
calcula al consultar. Quién ve el ganado y la diferencia lo decide la vista (`costos.ver`): a
quien no ve costos le pasa `sin_costos(...)`; lo pagado lo ve quien ve la nómina.
"""

import datetime
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from nomina import previa as nomina_previa
from nomina import valor_ganado
from nomina.models import NominaSemanal
from nomina.valor_ganado import Ganado
from obras.models import Maistro, Obra
from presupuesto import vigente
from presupuesto.models import Presupuesto
from programa import semanas
from programa.semanas import Semana

_CERO = Decimal(0)


@dataclass(frozen=True)
class RenglonDeLaComparacion:
    maistro: Maistro | None
    pagado: Decimal | None
    ganado: Decimal | None
    diferencia: Decimal | None
    a_salario_real: Decimal | None


@dataclass(frozen=True)
class DeLaSemana:
    semana: Semana
    renglones: list[RenglonDeLaComparacion]
    total: RenglonDeLaComparacion


@dataclass(frozen=True)
class Comparacion:
    semanas: list[DeLaSemana]
    acumulado: list[RenglonDeLaComparacion]
    previa: RenglonDeLaComparacion
    total: RenglonDeLaComparacion
    sin_salario_base: dict[Presupuesto, vigente.SinSalarioBase]


def de_la_obra(obra: Obra, hoy: datetime.date | None = None) -> Comparacion:
    ganado = valor_ganado.de_la_obra(obra)
    # El ganado de quien no avanzó, en la base de la obra.
    nada = Ganado(None if ganado.sin_salario_base else _CERO, _CERO)
    pagado: dict[Semana, dict[Maistro, Decimal]] = defaultdict(dict)
    for nomina in NominaSemanal.objects.filter(obra=obra).select_related("maistro"):
        pagado[semanas.de(obra, nomina.semana)][nomina.maistro] = nomina.monto

    filas = []
    con_algo = sorted({*pagado, *ganado.con_maistro})
    if con_algo:
        semana, en_curso = con_algo[0], semanas.en_curso(obra, hoy)
        while semana <= en_curso:
            filas.append(_de_la_semana(semana, pagado.get(semana, {}), ganado.de(semana), nada))
            semana = semana.siguiente()

    acumulado_pagado: dict[Maistro, Decimal] = defaultdict(lambda: _CERO)
    for de_la_semana in pagado.values():
        for maistro, monto in de_la_semana.items():
            acumulado_pagado[maistro] += monto
    acumulado_ganado: dict[Maistro | None, Ganado] = defaultdict(lambda: nada)
    for semana in ganado.semanas:
        for maistro, importe in ganado.de(semana).items():
            acumulado_ganado[maistro] += importe
    acumulado = _renglones(acumulado_pagado, acumulado_ganado, nada)

    guardada = nomina_previa.de(obra)
    de_la_previa = _renglon(None, guardada.monto if guardada else None, ganado.del_saldo_inicial)
    return Comparacion(
        filas,
        acumulado,
        de_la_previa,
        _total([de_la_previa, *acumulado]),
        ganado.sin_salario_base,
    )


def sin_costos(comparacion: Comparacion) -> Comparacion:
    """La misma comparación con solo lo pagado, para quien no ve costos: sin el ganado ni la
    diferencia, y sin lo «sin maistro», que no lleva pagado."""
    return Comparacion(
        [
            DeLaSemana(s.semana, _sin_costos(s.renglones), _sin_ganado(s.total))
            for s in comparacion.semanas
        ],
        _sin_costos(comparacion.acumulado),
        _sin_ganado(comparacion.previa),
        _sin_ganado(comparacion.total),
        {},
    )


def _sin_costos(renglones: list[RenglonDeLaComparacion]) -> list[RenglonDeLaComparacion]:
    return [_sin_ganado(r) for r in renglones if r.maistro is not None]


def _sin_ganado(renglon: RenglonDeLaComparacion) -> RenglonDeLaComparacion:
    return RenglonDeLaComparacion(renglon.maistro, renglon.pagado, None, None, None)


def _de_la_semana(semana: Semana, pagado: dict, ganado: dict, nada: Ganado) -> DeLaSemana:
    renglones = _renglones(pagado, ganado, nada)
    return DeLaSemana(semana, renglones, _total(renglones))


def _renglones(pagado: dict, ganado: dict, nada: Ganado) -> list[RenglonDeLaComparacion]:
    """Un renglón por maistro con pagado o ganado, por nombre; al final, lo «sin maistro».
    `nada`: el ganado de quien no avanzó."""
    maistros = sorted(
        {*pagado, *(m for m in ganado if m is not None)}, key=lambda m: (m.nombre, m.pk)
    )
    renglones = [_renglon(m, pagado.get(m), ganado.get(m, nada)) for m in maistros]
    if None in ganado:
        renglones.append(_renglon(None, None, ganado[None]))
    return renglones


def _renglon(
    maistro: Maistro | None, pagado: Decimal | None, ganado: Ganado
) -> RenglonDeLaComparacion:
    """Lo pagado contra el ganado a salario base, con el de salario real al lado; si la obra no
    trae salario base, contra el de salario real, sin nada al lado."""
    if ganado.a_salario_base is None:
        comparado, al_lado = ganado.a_salario_real, None
    else:
        comparado, al_lado = ganado.a_salario_base, ganado.a_salario_real
    diferencia = None if pagado is None else comparado - pagado
    return RenglonDeLaComparacion(maistro, pagado, comparado, diferencia, al_lado)


def _total(renglones: list[RenglonDeLaComparacion]) -> RenglonDeLaComparacion:
    """El ganado de todos los renglones; lo pagado y la diferencia, solo de los que tienen
    pagado: con la nómina atrasada, lo que aún no se paga no cuenta como diferencia."""
    ganado = sum((r.ganado for r in renglones), _CERO)
    reales = [r.a_salario_real for r in renglones]
    al_lado = None if None in reales else sum(reales, _CERO)
    con_pagado = [r for r in renglones if r.pagado is not None]
    if not con_pagado:
        return RenglonDeLaComparacion(None, None, ganado, None, al_lado)
    pagado = sum((r.pagado for r in con_pagado), _CERO)
    diferencia = sum((r.diferencia for r in con_pagado), _CERO)
    return RenglonDeLaComparacion(None, pagado, ganado, diferencia, al_lado)
