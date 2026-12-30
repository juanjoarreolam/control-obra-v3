"""La división en proporción (`almacen.proporcion`), sin la base, y la del reparto del inventario
inicial entre las obras (`almacen.reparto.repartir`), que redondea hacia abajo. La del excedente del
pedido, al más cercano, está en `compras/tests/test_reparto_en_orden.py`."""

from decimal import Decimal as D

import pytest

from almacen.proporcion import en_proporcion
from almacen.reparto import repartir
from almacen.unidades import a_diez_decimales, hacia_abajo


def _diez_hacia_abajo(parte: D) -> D:
    return hacia_abajo(parte, 10)


def test_cada_obra_se_lleva_su_parte_hacia_abajo_y_la_ultima_el_resto():
    # Al más cercano serían 6.6666666667 y 3.3333333333.
    assert repartir(D(10), {7: D(2), 9: D(1)}, decimales=10) == {
        7: D("6.6666666666"),
        9: D("3.3333333334"),
    }


def test_con_menos_decimales_las_partes_van_a_esos():
    assert repartir(D(10), {7: D(2), 9: D(1)}, decimales=2) == {7: D("6.66"), 9: D("3.34")}


def test_la_parte_de_la_ultima_obra_nunca_es_negativa():
    # Al más cercano, las tres primeras se llevarían 0.0000000001 cada una y a la última le
    # quedarían -0.0000000001.
    pesos = {1: D(3), 2: D(3), 3: D(3), 4: D(1)}

    partes = repartir(D("0.0000000002"), pesos, decimales=10)

    assert partes == {1: 0, 2: 0, 3: 0, 4: D("0.0000000002")}


def test_sin_pesos_no_le_toca_a_nadie():
    assert repartir(D(10), {}, decimales=10) == {}


def test_nadie_se_lleva_mas_de_lo_que_queda_aunque_se_redondee_al_mas_cercano():
    partes = en_proporcion(D("0.0000000002"), [D(3), D(3), D(3), D(1)], a_diez_decimales)

    assert partes == [D("0.0000000001"), D("0.0000000001"), 0, 0]


def test_no_redondea_antes_de_tiempo():
    """La primera pesa casi todo: su parte de 1 es 0.99…9 con 30 nueves, y con 28 dígitos ya
    llegaría a 1."""
    pesos = [D("99999999999999999999.9999999999"), D("0.0000000001")]

    assert en_proporcion(D(1), pesos, _diez_hacia_abajo) == [D("0.9999999999"), D("0.0000000001")]


@pytest.mark.parametrize(
    ("pesos", "partes"),
    [
        ([D(-1), D(1), D(3)], [0, D("2.5"), D("7.5")]),  # el negativo cuenta como cero
        ([D(0), D(0)], [0, D(10)]),  # nadie pesa: todo es de la última
        ([], []),
    ],
)
def test_los_pesos_de_cero_negativos_o_ninguno(pesos, partes):
    assert en_proporcion(D(10), pesos, a_diez_decimales) == partes
