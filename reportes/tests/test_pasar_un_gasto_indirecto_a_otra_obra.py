"""Pasar un gasto indirecto a otra obra (#74) lo mueve en el renglón «Indirectos» del reporte de
costo: sale de lo real de la obra de la que sale y entra a lo de la obra a la que llega.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`, sin sus gastos: Arboleda al
6.03 % y Cumbres al 0 %.
"""

from decimal import Decimal as D

import pytest

from pagos import gastos_indirectos
from pagos.tests.casos_de_los_gastos_indirectos import HOY, Gastos, dia
from reportes import costo

pytestmark = pytest.mark.django_db


def _real(obra):
    """Lo real del renglón «Indirectos» de `obra` a hoy, o None si la obra no lo trae."""
    reporte = costo.de_la_obra(obra, HOY, con_bolsa=True)
    return reporte.indirectos.real if reporte.indirectos else None


def test_pasar_la_renta_de_1500_a_cumbres_la_mueve_en_el_renglon_indirectos(time_machine):
    c = Gastos(time_machine, con_gastos=False)
    renta = c.capturar(c.c1, c.arboleda, "Renta de oficina", dia(10, 5), "1500.00")
    c.capturar(c.c1, c.arboleda, "Otro gasto", dia(10, 6), "800.00")
    assert (_real(c.arboleda), _real(c.cumbres)) == (D("2300.00"), None)

    gastos_indirectos.corregir(
        c.c1, renta, "Renta de oficina", dia(10, 5), D("1500.00"), obra=c.cumbres
    )

    assert _real(c.arboleda) == D("800.00")
    assert _real(c.cumbres) == D("1500.00")
