"""Lo pagado del costo real de la obra cuenta cada renglón de una transferencia en la obra de su
pedido (spec #172, ticket #180), como el reporte de pagos: el renglón sin factura, en la de su
pedido; el que nombra una factura, en la del pedido al que la factura está ligada; el de una
factura por ligar que sí cuenta, en ninguna (`cuadre._a_su_pedido`).

Con los datos comunes de la spec (`tests.pagos_por_factura`). La transferencia «TR-3», del 12 Dic
2026, paga $13,000.00: F-101 $6,000.00 y F-102 $4,000.00 (de PE-10, Torre Arce) y F-201 $3,000.00
(de PE-11, Bosque Sur).
"""

import datetime
from decimal import Decimal as D

import pytest

from compras import facturas
from reportes import costo
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db

DIC_6, DIC_11, DIC_12 = (datetime.date(2026, 12, d) for d in (6, 11, 12))


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 21, 15, tzinfo=datetime.UTC), tick=False)
    c = DatosComunes(archivos_en_memoria)
    transferencia(
        c.rosa,
        (c["F-101"], "6000.00"),
        (c["F-102"], "4000.00"),
        (c["F-201"], "3000.00"),
        fecha=DIC_12,
        referencia="TR-3",
    )
    return c


def _pagado(obra, al: datetime.date) -> D:
    """Lo pagado de pedidos en el cuadre del costo real de la obra, a esa fecha."""
    return costo.de_la_obra(obra, al, con_bolsa=False).cuadre.pagado


def test_lo_pagado_de_torre_arce_al_12_dic_es_10_000_y_al_11_dic_cero(c):
    assert _pagado(c.torre_arce, DIC_12) == D("10000.00")
    assert _pagado(c.torre_arce, DIC_11) == D("0.00")
    assert _pagado(c.bosque_sur, DIC_12) == D("3000.00")


def test_tomas_desliga_f102_y_sus_4_000_no_cuentan_en_ninguna_obra(c):
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    assert _pagado(c.torre_arce, DIC_12) == D("6000.00")
    assert _pagado(c.bosque_sur, DIC_12) == D("3000.00")


def test_la_liga_a_pe11_y_sus_4_000_cuentan_en_bosque_sur(c):
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])

    assert _pagado(c.torre_arce, DIC_12) == D("6000.00")
    assert _pagado(c.bosque_sur, DIC_12) == D("7000.00")


def test_tr1_de_5_000_a_pe10_del_6_dic_cuenta_en_torre_arce_desde_ese_dia(c):
    transferencia(
        c.rosa, (c["PE-10"], "5000.00"), fecha=DIC_6, referencia="TR-1", folio_de_factura="F-101"
    )

    assert _pagado(c.torre_arce, DIC_6) == D("5000.00")
    assert _pagado(c.torre_arce, DIC_12) == D("15000.00")
    assert _pagado(c.bosque_sur, DIC_6) == D("0.00")
