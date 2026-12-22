"""El pago que nombra una factura se aplica a esa factura (spec #172, ticket #174): hasta lo que
cobra, y no a la más antigua del pedido. Los pagos sin factura siguen cubriendo en orden lo que
quede, después lo por facturar, y lo que sobra queda a favor.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. Los renglones que nombran una
factura se arman directo en la base, sin pasar por el registro del pago, que tiene sus pruebas en
`test_registrar_una_transferencia.py`.
"""

import datetime
from decimal import Decimal as D

import pytest

from compras import cuadre, por_pagar
from tests.pagos_por_factura import DatosComunes, deben, saldos_de, transferencia

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


# El pago que nombra una factura va a esa y no a la más antigua.


def test_un_pago_de_4000_que_nombra_f102_la_deja_en_cero_y_f101_sigue_en_6000(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)

    # En orden habrían quedado F-101 en $2,000.00 y F-102 en $4,000.00.
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("6000.00"),
        "F-102": D("0.00"),
        "por facturar": D("9940.00"),
        "a favor": D("0.00"),
    }


# Una factura se paga en parcialidades.


def test_1500_a_f102_la_dejan_en_2500_y_otros_2500_en_cero_sin_tocar_f101(c):
    transferencia(c.rosa, (c["F-102"], "1500.00"), fecha=DIA)

    primero = saldos_de(c["PE-10"])
    assert (primero["F-102"], primero["F-101"]) == (D("2500.00"), D("6000.00"))

    transferencia(c.rosa, (c["F-102"], "2500.00"), fecha=DIA + datetime.timedelta(days=1))

    despues = saldos_de(c["PE-10"])
    assert (despues["F-102"], despues["F-101"]) == (D("0.00"), D("6000.00"))


# El pago sin factura cubre en orden lo que quede.


def test_solo_un_pago_sin_factura_de_7000_cubre_f101_y_deja_f102_en_3000(c):
    transferencia(c.rosa, (c["PE-10"], "7000.00"), fecha=DIA)

    saldos = saldos_de(c["PE-10"])

    assert (saldos["F-101"], saldos["F-102"]) == (D("0.00"), D("3000.00"))
    assert saldos["por facturar"] == D("9940.00")


def test_el_pago_sin_factura_y_4000_que_nombran_f102_dejan_por_facturar_8940_y_nada_a_favor(c):
    transferencia(c.rosa, (c["PE-10"], "7000.00"), fecha=DIA)
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)

    assert saldos_de(c["PE-10"]) == {
        "F-101": D("0.00"),
        "F-102": D("0.00"),
        "por facturar": D("8940.00"),
        "a favor": D("0.00"),
    }


# Lo pagado del cuadre suma los dos tipos, solo en su pedido.


def test_el_cuadre_de_pe10_dice_pagado_11000_y_el_de_pe11_cero(c):
    transferencia(c.rosa, (c["PE-10"], "7000.00"), fecha=DIA)
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    pe10, pe11 = c["PE-10"], c["PE-11"]

    cuadres = cuadre.de_varios([pe10, pe11])

    assert (cuadres[pe10.pk].pagado, cuadres[pe11.pk].pagado) == (D("11000.00"), D("0.00"))
    assert cuadre.de(pe10).pagado == D("11000.00")
    lecturas = por_pagar.de_varios([pe10, pe11])
    assert (lecturas[pe10.pk].pagado, lecturas[pe11.pk].pagado) == (D("11000.00"), D("0.00"))
    assert por_pagar.de(pe10).saldo == D("8940.00")


# El pendiente «Lo por pagar» cuenta los mismos pedidos: la cuenta en la base y la lectura de los
# que deben.


def test_pe15_con_3000_que_nombran_f501_no_debe(c):
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)

    _, con_saldo, lecturas = deben(c)

    assert "PE-15" not in con_saldo
    assert "PE-15" not in lecturas
    # Control: los demás de Encinal sí deben.
    assert con_saldo == set(lecturas) == {"PE-10", "PE-11", "PE-12", "PE-13"}


def test_pe15_con_2999_99_que_nombran_f501_debe_un_centavo(c):
    transferencia(c.rosa, (c["F-501"], "2999.99"), fecha=DIA)

    _, con_saldo, lecturas = deben(c)

    assert "PE-15" in con_saldo
    assert lecturas["PE-15"] == D("0.01")
