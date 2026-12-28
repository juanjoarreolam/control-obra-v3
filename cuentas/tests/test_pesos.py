"""Cómo se escribe un monto en pesos (`cuentas.pesos`, spec #774): a centavos con la mitad hacia
arriba, con el signo menos tipográfico antes del peso y sin signo lo que redondea a cero."""

from decimal import Decimal as D

import pytest

from cuentas.pesos import pesos, precio

MENOS = "\N{MINUS SIGN}"
RAYA = "\N{EM DASH}"


@pytest.mark.parametrize(
    ("monto", "se_lee"),
    [
        (D("1234.567"), "$1,234.57"),
        (D("1234567.5"), "$1,234,567.50"),
        (D("0"), "$0.00"),
        (D("-1250"), f"{MENOS}$1,250.00"),
        # La mitad hacia arriba, no al par: la cadena con formato daría «$0.12».
        (D("0.125"), "$0.13"),
        (D("0.124"), "$0.12"),
        (D("-0.125"), f"{MENOS}$0.13"),
        # Lo que redondea a cero va sin signo.
        (D("-0.004"), "$0.00"),
        (D("-0.005"), f"{MENOS}$0.01"),
    ],
)
def test_un_monto_se_escribe_a_centavos_con_el_signo_menos_antes_del_peso(monto, se_lee):
    assert pesos(monto) == se_lee


@pytest.mark.parametrize(
    ("monto", "se_lee"),
    [
        (-1250, f"{MENOS}$1,250.00"),
        (0.125, "$0.13"),
        # Un flotante se lee como se escribe: el binario de 2.675 es 2.67499…, que daría «$2.67».
        (2.675, "$2.68"),
        (-2.675, f"{MENOS}$2.68"),
    ],
)
def test_tambien_escribe_un_entero_o_un_flotante(monto, se_lee):
    assert pesos(monto) == se_lee


def test_sin_monto_no_escribe_nada_o_lo_que_pida_quien_lo_llama():
    assert pesos(None) == ""
    assert pesos(None, RAYA) == RAYA
    # Una variable que no existe llega a la plantilla como vacío: tampoco es un monto
    # (`floatformat`, al que el filtro sustituye, no escribía nada).
    assert pesos("") == ""
    assert pesos("", RAYA) == RAYA
    # Control: con monto, la raya no se usa.
    assert pesos(D("0"), RAYA) == "$0.00"


@pytest.mark.parametrize(
    ("monto", "se_lee"),
    [
        (D("195.0000"), "$195.00"),
        (D("1210.5"), "$1,210.50"),
        (D("0.1210"), "$0.121"),
        (D("0.1249"), "$0.1249"),
        (D("1234.5678"), "$1,234.5678"),
        # El que sale de una división trae más de los cuatro que se guardan.
        (D("195") / D("43"), "$4.5349"),
        (D("0.12345"), "$0.1235"),
        (D("0"), "$0.00"),
    ],
)
def test_un_precio_lleva_dos_decimales_o_hasta_cuatro_si_los_tiene(monto, se_lee):
    assert precio(monto) == se_lee


def test_sin_precio_no_escribe_nada_o_lo_que_pida_quien_lo_llama():
    assert precio(None) == ""
    assert precio("") == ""
    assert precio(None, RAYA) == RAYA
