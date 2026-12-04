"""La fecha de corte fija (#291): `avance` registra «saldo inicial de avance» en `obras.ficha`.
Cuenta el saldo abierto y el cerrado; el de otra obra no."""

import datetime

import pytest

from avance import saldo_inicial
from compras.tests.utiles import arboleda
from obras import ficha
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db

SALDO = "saldo inicial de avance"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def control(g):
    usuario = crear_usuario("control-del-saldo")
    asignar(usuario, "control-de-obra", g.obra)
    return usuario


def test_el_saldo_abierto_fija_la_fecha_de_corte_de_su_obra_y_no_la_de_otra(g, control):
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    assert SALDO not in ficha.usos_de_la_fecha_de_corte(g.obra)

    saldo_inicial.abrir(control, g.obra)

    assert SALDO in ficha.usos_de_la_fecha_de_corte(g.obra)
    assert SALDO not in ficha.usos_de_la_fecha_de_corte(otra.obra)


def test_el_saldo_cerrado_tambien_fija_la_fecha_de_corte(g, control, time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.abrir(control, g.obra)
    muros = g.muros(1)
    saldo_inicial.guardar(g.presupuesto, muros.lote, {g.cimentacion(1): 50, muros: 50})
    saldo_inicial.cerrar(control, g.obra)
    assert not saldo_inicial.abierto(g.obra)

    assert SALDO in ficha.usos_de_la_fecha_de_corte(g.obra)
