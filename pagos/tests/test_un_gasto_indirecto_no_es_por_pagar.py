"""Un gasto indirecto no es por pagar (spec #36, #53): contabilidad lo captura ya pagado, así que no
sale en lo por pagar de Pagos ni en el reporte de pagos.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`, con el pedido CA-1 de Arboleda:
$1,160.00, sin facturas y con un pago de $1,000.00 del 6 oct.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from pagos import reporte
from pagos.reporte import SEMANA
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, TOPOGRAFIA, VIGILANCIA, Gastos, dia
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

GASTOS = (RENTA, VIGILANCIA, TOPOGRAFIA)


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine, con_el_pedido=True)


def test_lo_por_pagar_no_tiene_los_gastos_y_si_lo_por_facturar_de_ca1(client, c):
    client.force_login(c.c1)
    html = client.get(reverse("pagos:lo_por_pagar")).text

    (renglon,) = elementos(elemento(html, "[data-por-pagar]"), "[data-renglon]")
    assert texto(elemento(renglon, "[data-documento]")) == "Por facturar"
    assert texto(elemento(renglon, "[data-pedido-o-contrato]")) == "CA-1"
    assert texto(elemento(renglon, "[data-saldo]")) == "$160.00"
    assert texto(elemento(html, "[data-total]")) == "Total por pagar $160.00"
    assert [g for g in GASTOS if g in html] == []


def test_el_reporte_de_la_semana_del_5_al_11_oct_lleva_el_pago_de_ca1_y_no_la_renta(c):
    lectura = reporte.de(c.c1, SEMANA, dia(10, 5))

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (dia(10, 5), dia(10, 11))
    assert [(g.obra, g.empresa, g.pagado) for g in lectura.grupos] == [
        (c.arboleda, c.robledo, D("1000.00"))
    ]
    # Lo único por pagar al cierre es lo por facturar de CA-1: ningún renglón es un gasto.
    renglones = [
        r
        for g in lectura.grupos
        for r in (*g.de_lo_programado, *g.de_lo_vencido, *g.de_lo_por_vencer)
    ]
    assert [(r.pedido, r.factura, r.saldo) for r in renglones] == [(c.ca1, None, D("160.00"))]


def test_la_pantalla_del_reporte_de_esa_semana_no_dice_la_renta(client, c):
    client.force_login(c.c1)
    html = client.get(reverse("pagos:reporte"), {"periodo": "semana", "dia": "2026-10-05"}).text

    assert [g for g in GASTOS if g in html] == []
    # Control: el grupo de Arboleda-Robledo sí sale, con el pago de CA-1.
    (grupo,) = elementos(elemento(html, "[data-por-grupo]"), "[data-grupo]")
    assert texto(grupo).startswith("Arboleda Constructora Robledo")
    assert texto(elemento(grupo, "[data-pagado]")) == "$1,000.00"
