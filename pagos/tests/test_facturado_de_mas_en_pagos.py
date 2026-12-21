"""Lo facturado de más en Pagos (`compras.facturado_de_mas`): lo que se le debe al proveedor se
sigue viendo completo, con sus fechas, y lo que se puede pagar ya es lo que se propone. Los datos,
en `compras.tests.facturado_de_mas`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import por_pagar
from compras.tests.facturado_de_mas import Caso, autorizar, dic, umbral
from pagos import fechas, lo_por_pagar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


def test_8_la_factura_que_espera_conserva_su_fecha_programada(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))

    fechas.mover_programada(a.contabilidad, f2, datetime.date(2026, 12, 20))

    assert [d.factura for d in por_pagar.de(pedido).esperan] == [f2]
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)
    autorizar(a.g.direccion, pedido)
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)


def test_18_la_empresa_cuyo_unico_saldo_espera_sigue_en_el_filtro_de_pagos(a):
    pedido = a.de_11600()
    umbral(a, "70000.00")
    a.factura(pedido, 1, "58000.00")
    a.pagar(pedido, "30000.00")
    umbral(a, "50000.00")
    assert por_pagar.de(pedido).pagable == D("0.00")

    assert list(lo_por_pagar.con_algo(a.contabilidad)) == [a.robledo]


def test_lo_por_pagar_marca_cada_renglon_del_pedido_que_espera_y_propone_lo_pagable(a, client):
    # De $11,600.00, facturado $58,000.00: espera autorización $46,400.00 (F2), y se puede pagar
    # ya $11,600.00 (F1). Otro pedido de $4,640.00, facturado completo, no espera nada.
    pedido = a.de_11600()
    f1 = a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))
    otro = a.de("20", "200")
    f3 = a.factura(otro, 3, "4640.00", fecha=dic(3))

    renglones = lo_por_pagar.de(a.contabilidad).renglones

    # La marca es del pedido: va en cada uno de sus documentos, no solo en el que espera.
    assert {r.factura: (r.saldo, r.propuesto, r.en_espera_del_pedido) for r in renglones} == {
        f1: (D("11600.00"), D("11600.00"), D("46400.00")),
        f2: (D("46400.00"), D("11600.00"), D("46400.00")),
        f3: (D("4640.00"), D("4640.00"), None),
    }
    client.force_login(a.contabilidad)
    filas = elementos(client.get(reverse("pagos:lo_por_pagar")).text, "[data-renglon]")
    marcas = {
        texto(elemento(f, "[data-saldo]")): (
            texto(elemento(f, "[data-espera-autorizacion]"))
            if "data-espera-autorizacion" in f
            else None
        )
        for f in filas
    }
    espera = "Del pedido, $46,400.00 espera autorización"
    # El otro pedido, en la misma pantalla, sin marca.
    assert marcas == {"$11,600.00": espera, "$46,400.00": espera, "$4,640.00": None}
    # Al cierre de un día, todo lo que se debía, sin marca.
    al_cierre = lo_por_pagar.al_cierre(a.contabilidad, timezone.localdate()).renglones
    assert {r.factura: (r.saldo, r.en_espera_del_pedido) for r in al_cierre} == {
        f1: (D("11600.00"), None),
        f2: (D("46400.00"), None),
        f3: (D("4640.00"), None),
    }
