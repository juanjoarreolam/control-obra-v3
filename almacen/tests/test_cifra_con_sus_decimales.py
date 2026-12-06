"""`almacen.cifras.con_sus_decimales`: una cantidad con todos los decimales que trae y con la
coma de miles, para leerla junto a un campo y escribirla tal cual (el total de la medida del
avance, #23 de la spec #20). `cifra` la cortaría a 4 decimales."""

from decimal import Decimal as D

import pytest

from almacen import cifras


@pytest.mark.parametrize(
    ("valor", "se_lee"),
    [
        (D("40.000000"), "40"),
        (D("498.800000"), "498.8"),
        (D("1234.500000"), "1,234.5"),
        (D("12.345678"), "12.345678"),  # `cifra` daría 12.3457
        (D("0.000001"), "0.000001"),
        (None, ""),
    ],
)
def test_la_cantidad_se_lee_con_todos_sus_decimales_y_la_coma_de_miles(valor, se_lee):
    assert cifras.con_sus_decimales(valor) == se_lee


def test_lo_que_se_lee_se_vuelve_a_escribir_tal_cual():
    escrito = cifras.con_sus_decimales(D("1234.567891"))

    assert escrito == "1,234.567891"
    assert D(cifras.sin_coma_de_miles(escrito)) == D("1234.567891")
