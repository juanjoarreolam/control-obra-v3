"""Lo que contesta `comprometido.regresar` (spec #92, ticket #96): por renglón de pedido,
cuánto dejó de contar y cuánto volvió a su origen; la diferencia es lo que consumió su excedente.
Lo que regresa no cambia.

Con los datos de `test_excedente_al_recibir_y_regresar`: el pedido de 5 TON de cemento, A (R-1,
Muros E1) 3.75 con 0.75 de excedente y B (R-2, Muros E2) 1.25 con 0.25."""

from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import comprometido, cotizaciones
from compras.cotizaciones import Precio
from compras.tests import test_excedente_al_recibir_y_regresar as base
from compras.tests.utiles import kilo_del_cemento, requisitar

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso = base.g, base.cemex, base.robledo, base.caso


def _de(pedido, origen):
    return pedido.renglones.get(renglon_de_requisicion=origen)


def _contesta(regresos) -> list[tuple]:
    return [(r.renglon.pk, r.dejo_de_contar, r.volvio) for r in regresos]


def test_regresar_0_1_de_b_deja_de_contar_0_1_y_no_vuelve_nada(g, cemex, robledo, caso):
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    de_b = _de(pedido, b)

    regresos = comprometido.regresar([(de_b, D("0.1"))])

    assert _contesta(regresos) == [(de_b.pk, D("0.1"), D("0"))]
    assert base._por_pedir(a, b) == [D("0"), D("0")]


def test_regresar_0_8_de_b_deja_de_contar_0_8_y_vuelven_0_55(g, cemex, robledo, caso):
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    de_b = _de(pedido, b)

    regresos = comprometido.regresar([(de_b, D("0.8"))])

    assert _contesta(regresos) == [(de_b.pk, D("0.8"), D("0.55"))]
    assert base._por_pedir(a, b) == [D("0"), D("0.55")]  # como hoy


def test_el_mismo_renglon_dos_veces_en_el_lote_contesta_una_vez_con_la_suma(
    g, cemex, robledo, caso
):
    """B 0.2 y B 0.3: los 0.25 de su excedente se consumen entre los dos y vuelven 0.25. Por
    entrada serían dos respuestas (0.2 y 0, 0.3 y 0.25)."""
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    de_b = _de(pedido, b)

    regresos = comprometido.regresar([(de_b, D("0.2")), (de_b, D("0.3"))])

    assert _contesta(regresos) == [(de_b.pk, D("0.5"), D("0.25"))]
    assert base._por_pedir(a, b) == [D("0"), D("0.25")]


def test_sin_excedente_vuelve_todo_lo_que_deja_de_contar(g, cemex, robledo, caso):
    a, b = caso
    pedido = base._pedido(g, cemex, robledo, {a: ("3", "0"), b: ("1", "0")})
    de_b = _de(pedido, b)

    regresos = comprometido.regresar([(de_b, D("0.8"))])

    assert _contesta(regresos) == [(de_b.pk, D("0.8"), D("0.8"))]
    assert base._por_pedir(a, b) == [D("0"), D("0.8")]


def test_dos_renglones_en_el_lote_contestan_cada_uno_en_el_orden_del_lote(g, cemex, robledo, caso):
    """B primero y luego A: cada uno con lo suyo, en el orden en que llegan."""
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    de_a, de_b = _de(pedido, a), _de(pedido, b)

    regresos = comprometido.regresar([(de_b, D("1.25")), (de_a, D("1"))])

    assert _contesta(regresos) == [(de_b.pk, D("1.25"), D("1")), (de_a.pk, D("1"), D("0.25"))]
    assert base._por_pedir(a, b) == [D("0.25"), D("1")]


def test_en_tercios_contesta_en_la_unidad_del_renglon_de_pedido(g, cemex, robledo):
    """10 bulto requisitados en Muros E1, pedidos en 30.5 tercio de 0.3333333333 bulto (0.5 de
    excedente): regresar 1 tercio deja de contar 1 y vuelve 0.5; después, 0.5 vuelve 0.5. En
    tercios, no en bultos (0.1666666667)."""
    tercio = unidades.definir(g.compras, g.insumo("MAT-CEM"), "tercio", D("0.3333333333"))
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("65"), tercio)])
    cemento = base._renglon(g, 1)
    pedido = base._pedido(g, cemex, robledo, {cemento: ("30.5", "0.5")})
    renglon = _de(pedido, cemento)

    primero = comprometido.regresar([(renglon, D("1"))])
    segundo = comprometido.regresar([(renglon, D("0.5"))])

    assert _contesta(primero) == [(renglon.pk, D("1"), D("0.5"))]
    assert _contesta(segundo) == [(renglon.pk, D("0.5"), D("0.5"))]
    assert base._por_pedir(cemento) == [D("0.3333333333")]


def test_en_kilos_regresar_15_deja_de_contar_15_y_vuelven_5(g, cemex, robledo):
    """10 bulto pedidos en 510 kilo de 0.02 bulto (10 de excedente)."""
    kilo = kilo_del_cemento(g)
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("4.10"), kilo)])
    cemento = base._renglon(g, 1)
    pedido = base._pedido(g, cemex, robledo, {cemento: ("510", "10")})
    renglon = _de(pedido, cemento)

    regresos = comprometido.regresar([(renglon, D("15"))])

    assert _contesta(regresos) == [(renglon.pk, D("15"), D("5"))]
    assert base._por_pedir(cemento) == [D("0.1")]
