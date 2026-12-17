"""Cómo se escribe una lista de nombres (`cuentas.listas`)."""

import pytest

from cuentas.listas import en_lista


@pytest.mark.parametrize(
    "nombres, dice",
    [
        ([], ""),
        (["A1"], "A1"),
        (["A1", "A3"], "A1 y A3"),
        (["A1", "A3", "A4"], "A1, A3 y A4"),
        (["A1", "A3", "A4", "A7"], "A1, A3, A4 y A7"),
    ],
)
def test_coma_entre_los_primeros_y_la_y_antes_del_ultimo(nombres, dice):
    assert en_lista(nombres) == dice
