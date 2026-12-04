"""La nómina previa (#234, ADR 0015): lo pagado de mano de obra propia antes de usar la app, un
solo monto por obra a una fecha; se propone la del saldo inicial de avance. Se edita."""

import datetime
from decimal import Decimal as D

import pytest

from avance import saldo_inicial
from nomina import previa
from obras.tests.utiles import crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

CORTE = datetime.date(2026, 10, 1)  # la fecha de corte de `crear_obra`


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def rh():
    return crear_usuario("recursos-humanos")


def test_se_captura_una_vez_por_obra_y_se_edita(obra, rh):
    otra = crear_usuario("otra-de-rh")
    assert previa.de(obra) is None

    previa.guardar(rh, obra, CORTE, D("187500.00"))
    previa.guardar(otra, obra, datetime.date(2026, 9, 30), D("190000.00"))

    guardada = previa.de(obra)
    assert (guardada.fecha, guardada.monto, guardada.capturada_por) == (
        datetime.date(2026, 9, 30),
        D("190000.00"),
        otra,
    )


def test_cada_obra_tiene_la_suya(obra, rh):
    valle = crear_obra("Real del Valle")

    previa.guardar(rh, obra, CORTE, D("187500.00"))

    assert previa.de(valle) is None
    assert previa.de(obra).monto == D("187500.00")


def test_la_fecha_propuesta_es_la_del_saldo_inicial_de_avance(obra, rh):
    assert previa.fecha_propuesta(obra) is None

    saldo_inicial.abrir(crear_usuario("control"), obra)

    assert previa.fecha_propuesta(obra) == CORTE


@pytest.mark.parametrize(
    ("fecha", "monto", "porque"),
    [
        (CORTE, D("-1"), "negativo"),
        (datetime.date(2026, 10, 21), D("187500.00"), "aún no llega"),
    ],
    ids=["monto-negativo", "fecha-futura"],
)
def test_un_monto_negativo_o_una_fecha_futura_se_rechazan(obra, rh, fecha, monto, porque):
    with pytest.raises(previa.NominaPreviaRechazada, match=porque):
        previa.guardar(rh, obra, fecha, monto)

    assert previa.de(obra) is None
