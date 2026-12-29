"""`unidades.repartir`: una cantidad entre varios, en proporción a un peso y a diez decimales. Las
partes suman siempre la cantidad exacta."""

from decimal import Decimal as D

import pytest

from almacen import unidades

TERCIO = D("3.3333333333")
MINIMA = D("0.0000000001")


@pytest.mark.parametrize(
    ("cantidad", "pesos", "partes"),
    [
        pytest.param("10", ["1", "2"], [TERCIO, D("6.6666666667")], id="en-proporcion"),
        # Sin el resto sumarían 9.9999999999.
        pytest.param("10", ["1", "1", "1"], [TERCIO, TERCIO, TERCIO + MINIMA], id="tres-iguales"),
        # A cada uno de los tres le tocaría una mínima, y solo hay dos: ni la tercera ni la última
        # reciben una parte, tampoco una negativa.
        pytest.param(
            "0.0000000002", ["1", "1", "1", "0.0000001"], [MINIMA, MINIMA], id="uno-infimo"
        ),
        # El último con peso, y no el último de la lista, se lleva el resto.
        pytest.param(
            "10", ["1", "1", "1", "0"], [TERCIO, TERCIO, TERCIO + MINIMA], id="uno-en-cero"
        ),
        pytest.param("10", ["1", "3", "-2"], [D("2.5"), D("7.5")], id="uno-negativo"),
        pytest.param("10", ["0", "0"], [], id="todos-en-cero"),
    ],
)
def test_reparte_en_proporcion_y_suma_exacto(cantidad, pesos, partes):
    reparto = unidades.repartir(D(cantidad), dict(enumerate(map(D, pesos))))

    # Los que se quedan sin parte van al final de `pesos`.
    assert reparto == dict(enumerate(partes))
    assert sum(reparto.values()) == (D(cantidad) if partes else 0)
