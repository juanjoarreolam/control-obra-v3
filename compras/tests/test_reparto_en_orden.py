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


# Con excedente (spec #78, enmienda del 2026-12-10 al ADR 0027): lo que cubre lo que admite cada
# renglón se reparte en orden; lo que pasa de ahí se divide en proporción a lo que admite cada uno,
# a 10 decimales, y el residuo va al último. A y B, en el orden del reparto.


@pytest.mark.parametrize(
    ("cantidad", "a", "b", "esperado"),
    [
        ("5", "3", "1", [("A", "3.75", "0.75"), ("B", "1.25", "0.25")]),
        (
            "4",
            "2.5",
            "1.2",
            [("A", "2.7027027027", "0.2027027027"), ("B", "1.2972972973", "0.0972972973")],
        ),
        ("4", "3", "1", [("A", "3", "0"), ("B", "1", "0")]),
    ],
)
def test_el_excedente_se_divide_en_proporcion_a_lo_que_admite_cada_renglon(
    cantidad, a, b, esperado
):
    repartido = reparto.con_excedente(D(cantidad), [("A", D(a)), ("B", D(b))])

    assert repartido == [(r, D(toca), D(excedente)) for r, toca, excedente in esperado]
    assert sum(toca for _, toca, _ in repartido) == D(cantidad)


def test_con_un_solo_renglon_todo_el_excedente_es_suyo():
    assert reparto.con_excedente(D("3.4"), [("A", D("3"))]) == [("A", D("3.4"), D("0.4"))]


def test_sin_excedente_se_reparte_en_orden():
    """Lo que no completa a todos se reparte como `en_orden`: el último se queda corto."""
    assert reparto.con_excedente(D("3.5"), [("A", D("3")), ("B", D("1"))]) == [
        ("A", D("3"), D("0")),
        ("B", D("0.5"), D("0")),
    ]


def test_el_residuo_de_decimales_va_al_ultimo():
    assert reparto.en_proporcion(D("1"), [("a", D("1")), ("b", D("1")), ("c", D("1"))]) == [
        ("a", D("0.3333333333")),
        ("b", D("0.3333333333")),
        ("c", D("0.3333333334")),
    ]


def test_en_proporcion_redondea_cada_parte_a_10_decimales_al_mas_cercano():
    """2/3 de 1 es 0.666…: al más cercano, 0.6666666667, no 0.6666666666."""
    assert reparto.en_proporcion(D("1"), [("a", D("2")), ("b", D("1"))]) == [
        ("a", D("0.6666666667")),
        ("b", D("0.3333333333")),
    ]


def test_en_proporcion_un_renglon_que_no_admite_nada_no_recibe_nada():
    assert reparto.en_proporcion(D("1"), [("a", D("0")), ("b", D("-1")), ("c", D("4"))]) == [
        ("a", D("0")),
        ("b", D("0")),
        ("c", D("1")),
    ]


def test_en_proporcion_si_ninguno_admite_nada_todo_va_al_ultimo():
    assert reparto.en_proporcion(D("1"), [("a", D("0")), ("b", D("0"))]) == [
        ("a", D("0")),
        ("b", D("1")),
    ]


def test_en_proporcion_cero_no_da_nada_a_nadie():
    assert reparto.en_proporcion(D("0"), [("a", D("2")), ("b", D("1"))]) == [
        ("a", D("0")),
        ("b", D("0")),
    ]


def test_en_proporcion_ni_negativo_ni_sin_renglones():
    with pytest.raises(ValueError):
        reparto.en_proporcion(D("-1"), [("a", D("2"))])
    with pytest.raises(ValueError):
        reparto.en_proporcion(D("1"), [])
    assert reparto.en_proporcion(D("0"), []) == []
    with pytest.raises(ValueError):
        reparto.con_excedente(D("-1"), [("a", D("2"))])


def test_en_proporcion_el_redondeo_no_deja_al_ultimo_bajo_cero():
    """Una diezmilmillonésima entre dos que pesan igual: a cada uno le toca media, que al más
    cercano es una entera. La primera se la lleva «a» y a «b» ya no le queda nada; sin ese tope, «b»
    recibiría otra y el último quedaría en -0.0000000001."""
    repartido = reparto.en_proporcion(
        D("0.0000000001"), [("a", D("1")), ("b", D("1")), ("c", D("0"))]
    )

    assert repartido == [("a", D("0.0000000001")), ("b", D("0")), ("c", D("0"))]
