"""Pendientes lee una sola vez, por carga, lo facturado de más que espera autorización
(`compras.por_pagar.de_los_que_esperan`): la lectura que filtra a los pedidos es la que los arma.

Umbral de $50,000.00. Los pedidos son de $11,600.00 (`compras.tests.facturado_de_mas`).
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import por_pagar
from compras.tests.facturado_de_mas import Caso
from config import pendientes

pytestmark = pytest.mark.django_db

QUE = "Facturado de más por autorizar"


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


def test_pendientes_lee_una_sola_vez_a_los_que_esperan(a, monkeypatch):
    con_46400 = a.de_11600()
    a.factura(con_46400, 1, "58000.00")
    con_58000 = a.de_11600()
    a.factura(con_58000, 2, "69600.00")
    sin_espera = a.de_11600()
    a.factura(sin_espera, 3, "11600.00")
    lecturas = []
    leer = por_pagar.de_los_que_esperan

    def contada(pedidos):
        lecturas.append(pedidos)
        return leer(pedidos)

    monkeypatch.setattr(por_pagar, "de_los_que_esperan", contada)

    de_mas = [p for p in pendientes.de(a.g.direccion) if p.que == QUE]

    assert len(lecturas) == 1
    assert sorted((p.url, p.cifra) for p in de_mas) == sorted(
        [
            (reverse("compras:pedido", args=[con_46400.pk]), "$46,400.00"),
            (reverse("compras:pedido", args=[con_58000.pk]), "$58,000.00"),
        ]
    )
    assert por_pagar.de(sin_espera).en_espera == D("0")  # control: el tercero no espera nada
    assert pendientes.contar(a.g.direccion) == len(pendientes.de(a.g.direccion))


def test_los_de_una_obra_salen_con_la_lectura_de_esa_obra(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")

    (de_mas,) = [p for p in pendientes.de_la_obra(a.g.direccion, a.obra) if p.que == QUE]

    assert (de_mas.url, de_mas.cifra) == (
        reverse("compras:pedido", args=[pedido.pk]),
        "$46,400.00",
    )
