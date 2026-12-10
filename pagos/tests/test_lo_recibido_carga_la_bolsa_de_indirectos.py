"""Lo cargado a la bolsa de indirectos (spec #36, #55): lo recibido de sus artículos, sin IVA y
menos lo devuelto, más los gastos indirectos. Lo pedido no carga, ni lo de la bolsa de la obra.

Los datos están en `pagos.tests.casos_de_lo_recibido_de_indirectos`: Arboleda al 6.03 %, con el
total en $3,215.04 y $2,050.50 de gastos; CA-1 lleva B-1 (bolsa de la obra), B-2 y B-3.
"""

from decimal import Decimal as D

import pytest

from compras import devoluciones
from pagos import bolsa_de_indirectos, lo_por_pagar
from pagos.tests.casos_de_lo_recibido_de_indirectos import Recibidos

pytestmark = pytest.mark.django_db


def _cifras(obra) -> tuple:
    bolsa = bolsa_de_indirectos.de(obra)
    return bolsa.total, bolsa.cargado, bolsa.disponible


def test_ca1_emitido_y_sin_recibir_no_carga(time_machine, archivos_en_memoria):
    c = Recibidos(time_machine, archivos_en_memoria, con_lo_del_20_oct=False)

    assert _cifras(c.arboleda) == (D("3215.04"), D("2050.50"), D("1164.54"))


def test_lo_recibido_el_20_oct_carga_los_garrafones_sin_iva_y_sin_los_guantes(
    time_machine, archivos_en_memoria
):
    c = Recibidos(time_machine, archivos_en_memoria)

    # Con IVA daría $2,456.50; contando los guantes, $2,520.50.
    assert _cifras(c.arboleda) == (D("3215.04"), D("2400.50"), D("814.54"))


def test_lo_devuelto_al_proveedor_deja_de_cargar(time_machine, archivos_en_memoria):
    c = Recibidos(time_machine, archivos_en_memoria)
    recepcion = c.ca1.recepciones.get()
    garrafones = recepcion.renglones.get(renglon__articulo=c.b2)

    devoluciones.devolver(c.a, recepcion, {garrafones: D("2")}, motivo="Llegaron rotos")

    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2330.50")


def test_lo_recibido_de_otra_obra_no_carga_cumbres(time_machine, archivos_en_memoria):
    c = Recibidos(time_machine, archivos_en_memoria)

    assert _cifras(c.cumbres) == (D("0.00"), D("0.00"), D("0.00"))
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2400.50")  # control


def test_ca1_sale_en_lo_por_pagar_como_cualquier_pedido_por_facturar(
    time_machine, archivos_en_memoria
):
    c = Recibidos(time_machine, archivos_en_memoria)

    renglones = [r for r in lo_por_pagar.de(c.c1).renglones if r.pedido == c.ca1]

    assert [(r.factura, r.saldo) for r in renglones] == [(None, D("3851.20"))]
