"""Corregir y quitar a la vez el mismo gasto indirecto (spec #36, #53; ADR 0010): los dos toman
primero el renglón del gasto, así que el segundo espera al primero y decide con lo que este dejó.

El primero se detiene dentro de su transacción, ya con el renglón tomado (justo después de
preguntar «Registrar pagos», que es lo que sigue a tomarlo), mientras el segundo corre en otro
hilo con su propia conexión. Sin el candado, corregir un gasto que alguien quita mientras tanto
lo volvería a crear: su `save()` no halla el renglón y lo inserta.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`.
"""

from decimal import Decimal as D

import pytest

from pagos import gastos_indirectos
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, VIGILANCIA, Gastos, dia
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _de_arboleda(c) -> list[tuple]:
    return [
        (g.concepto, g.monto)
        for g in GastoIndirecto.objects.filter(obra=c.arboleda).order_by("fecha")
    ]


def test_quitar_espera_a_la_correccion_y_el_gasto_no_vuelve(c, monkeypatch):
    primera_detenida = hilos.detener(monkeypatch, gastos_indirectos, "puede")

    corregir, quitar = hilos.la_segunda_espera(
        primera_detenida,
        lambda: gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00")),
        lambda: gastos_indirectos.quitar(c.c1, c.renta),
    )

    assert corregir.resultado().monto == D("1300.00")
    quitar.resultado()
    assert _de_arboleda(c) == [(VIGILANCIA, D("850.50"))]


def test_corregir_espera_a_que_lo_quiten_y_se_rechaza_porque_ya_no_existe(c, monkeypatch):
    primera_detenida = hilos.detener(monkeypatch, gastos_indirectos, "puede")

    quitar, corregir = hilos.la_segunda_espera(
        primera_detenida,
        lambda: gastos_indirectos.quitar(c.c1, c.renta),
        lambda: gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00")),
    )

    quitar.resultado()
    with pytest.raises(gastos_indirectos.GastoRechazado, match="ya no existe"):
        corregir.resultado()
    assert _de_arboleda(c) == [(VIGILANCIA, D("850.50"))]
