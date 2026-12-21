"""Lo facturado de más en Pagos (`compras.facturado_de_mas`): lo que se le debe al proveedor se
sigue viendo completo, con sus fechas, y lo que se puede pagar ya es lo que se propone. Los datos,
en `compras.tests.facturado_de_mas`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import por_pagar
from compras.tests.facturado_de_mas import Caso, autorizar, dic, umbral
from pagos import fechas, lo_por_pagar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


_umbral, _dic = umbral, dic


def test_8_la_factura_que_espera_conserva_su_fecha_programada(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "11600.00", fecha=_dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=_dic(5))

    fechas.mover_programada(a.contabilidad, f2, datetime.date(2026, 12, 20))

    assert [d.factura for d in por_pagar.de(pedido).esperan] == [f2]
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)
    autorizar(a.g.direccion, pedido)
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)


def test_18_la_empresa_cuyo_unico_saldo_espera_sigue_en_el_filtro_de_pagos(a):
    pedido = a.de_11600()
    _umbral(a, "70000.00")
    a.factura(pedido, 1, "58000.00")
    a.pagar(pedido, "30000.00")
    _umbral(a, "50000.00")
    assert por_pagar.de(pedido).pagable == D("0.00")

    assert list(lo_por_pagar.con_algo(a.contabilidad)) == [a.robledo]


def test_lo_por_pagar_marca_el_renglon_y_propone_lo_pagable(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")

    (renglon,) = lo_por_pagar.de(a.contabilidad).renglones
    assert (renglon.saldo, renglon.propuesto) == (D("58000.00"), D("11600.00"))
    client.force_login(a.contabilidad)
    (fila,) = elementos(client.get(reverse("pagos:lo_por_pagar")).text, "[data-renglon]")
    assert texto(elemento(fila, "[data-espera-autorizacion]")) == (
        "Del pedido, $46,400.00 espera autorización"
    )
    assert "$58,000.00" in texto(elemento(fila, "[data-saldo]"))
    # Al cierre de un día, todo lo que se debía, sin marca.
    (al_cierre,) = lo_por_pagar.al_cierre(a.contabilidad, datetime.date.today()).renglones
    assert al_cierre.en_espera_del_pedido is None
