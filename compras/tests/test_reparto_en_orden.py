"""El reparto en orden (spec #667, ADR 0027): una cantidad escrita para el insumo del pedido se
reparte entre sus renglones, primero la requisición más antigua y, en ella, el orden del árbol;
cada uno se llena hasta lo que admite y lo que sobra va al último. La devolución, al revés.

Caso base (`cemento_en_tres_lotes`): el orden del reparto del cemento es R-1 E1 (4), R-1 E2 (6),
R-2 E3 (5), aunque R-1 se capturó con el E2 primero.
"""

from decimal import Decimal as D

import pytest

from compras import pedidos, proveedores, reparto
from compras.insumo_del_pedido import insumos_del_pedido
from compras.tests.utiles import arboleda, cemento_en_tres_lotes


@pytest.fixture
def cemento(db):
    """Los renglones del cemento en la propuesta a Cemex, en el orden del reparto, por lote."""
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cemento_en_tres_lotes(g, cemex)
    lote = {g.muros(n).pk: f"E{n}" for n in (1, 2, 3)}
    [_, de_cemento] = insumos_del_pedido(pedidos.propuesta(g.obra, cemex))
    return {lote[r.origen.partida_id]: r for r in de_cemento.renglones}, list(de_cemento.renglones)


def _por_lote(cemento, repartido) -> dict[str, D]:
    lotes, _ = cemento
    del_renglon = {id(renglon): lote for lote, renglon in lotes.items()}
    return {del_renglon[id(renglon)]: cantidad for renglon, cantidad in repartido}


@pytest.mark.parametrize(
    ("cantidad", "esperado"),
    [
        ("7", {"E1": "4", "E2": "3", "E3": "0"}),  # por orden de captura saldría E2 6, E1 1
        ("12", {"E1": "4", "E2": "6", "E3": "2"}),
        ("15", {"E1": "4", "E2": "6", "E3": "5"}),
        ("0", {"E1": "0", "E2": "0", "E3": "0"}),
    ],
)
def test_llena_primero_la_requisicion_mas_antigua_y_en_ella_el_orden_del_arbol(
    cemento, cantidad, esperado
):
    _, en_orden = cemento

    repartido = reparto.en_orden(D(cantidad), [(r, r.cantidad) for r in en_orden])

    assert _por_lote(cemento, repartido) == {lote: D(c) for lote, c in esperado.items()}


def test_lo_que_sobra_despues_de_llenarlos_todos_va_al_ultimo(cemento):
    _, en_orden = cemento

    repartido = reparto.en_orden(D("17"), [(r, r.cantidad) for r in en_orden])

    assert _por_lote(cemento, repartido) == {"E1": D("4"), "E2": D("6"), "E3": D("7")}


def test_la_devolucion_descuenta_desde_el_ultimo(cemento):
    lotes, en_orden = cemento
    recibido = {"E1": D("4"), "E2": D("6"), "E3": D("5")}
    lote_de = {id(renglon): lote for lote, renglon in lotes.items()}

    repartido = reparto.en_orden_inverso(D("7"), [(r, recibido[lote_de[id(r)]]) for r in en_orden])

    assert _por_lote(cemento, repartido) == {"E3": D("5"), "E2": D("2"), "E1": D("0")}


def test_la_devolucion_solo_reparte_entre_los_que_recibieron(cemento):
    lotes, _ = cemento
    recibidos = [(lotes["E1"], D("4")), (lotes["E2"], D("3"))]

    repartido = reparto.en_orden_inverso(D("4"), recibidos)

    assert _por_lote(cemento, repartido) == {"E2": D("3"), "E1": D("1")}


# El reparto, directo: sus bordes sin la base.


def test_regresa_cada_uno_en_el_orden_en_que_llego():
    assert reparto.en_orden(D("5"), [("a", D("2")), ("b", D("2")), ("c", D("2"))]) == [
        ("a", D("2")),
        ("b", D("2")),
        ("c", D("1")),
    ]
    assert reparto.en_orden_inverso(D("5"), [("a", D("2")), ("b", D("2")), ("c", D("2"))]) == [
        ("a", D("1")),
        ("b", D("2")),
        ("c", D("2")),
    ]


def test_en_la_devolucion_lo_que_sobra_va_al_primero():
    assert reparto.en_orden_inverso(D("9"), [("a", D("2")), ("b", D("3"))]) == [
        ("a", D("6")),
        ("b", D("3")),
    ]


def test_un_renglon_que_no_admite_nada_se_salta_salvo_si_es_el_ultimo():
    assert reparto.en_orden(D("3"), [("a", D("0")), ("b", D("2")), ("c", D("0"))]) == [
        ("a", D("0")),
        ("b", D("2")),
        ("c", D("1")),
    ]


def test_lo_que_admite_menos_de_cero_cuenta_como_cero():
    assert reparto.en_orden(D("3"), [("a", D("-2")), ("b", D("2"))]) == [
        ("a", D("0")),
        ("b", D("3")),
    ]


def test_con_decimales_justos_llena_sin_residuo():
    assert reparto.en_orden(D("1.3"), [("a", D("0.8")), ("b", D("0.75"))]) == [
        ("a", D("0.8")),
        ("b", D("0.5")),
    ]


def test_sin_renglones_no_reparte_nada_salvo_cero():
    assert reparto.en_orden(D("0"), []) == []
    with pytest.raises(ValueError):
        reparto.en_orden(D("1"), [])


def test_una_cantidad_negativa_no_se_reparte():
    with pytest.raises(ValueError):
        reparto.en_orden(D("-1"), [("a", D("2"))])
    with pytest.raises(ValueError):
        reparto.en_orden_inverso(D("-1"), [("a", D("2"))])
