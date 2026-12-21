"""Lo por pagar de Pagos sigue el saldo real de cada factura cuando un pago la nombra (spec #172,
ticket #174): la lectura de `compras.por_pagar` aplica ese pago a su factura y no a la más
antigua del pedido. Los datos comunes están en `tests.pagos_por_factura`."""

import datetime
from decimal import Decimal as D

import pytest

from pagos import lo_por_pagar
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 12, 10)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _de_pe10(c) -> list[tuple[str, D, datetime.date | None]]:
    """Los renglones de PE-10 en lo por pagar de Rosa: el folio de su factura (vacío en lo por
    facturar), su saldo y su vencimiento."""
    return [
        (r.folio, r.saldo, r.vence)
        for r in lo_por_pagar.de(c.rosa, HOY).renglones
        if r.pedido == c["PE-10"]
    ]


def test_con_4000_a_f102_no_sale_f102_y_f101_sale_con_6000_y_vence_el_31_dic(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=datetime.date(2026, 12, 9))

    assert _de_pe10(c) == [
        ("F-101", D("6000.00"), datetime.date(2026, 12, 31)),
        ("", D("9940.00"), None),
    ]


def test_sin_pagos_salen_las_dos_facturas_de_pe10(c):
    """Control: sin el pago, F-102 sí sale, con su total, y vence el 4 Ene 2027."""
    assert _de_pe10(c) == [
        ("F-101", D("6000.00"), datetime.date(2026, 12, 31)),
        ("F-102", D("4000.00"), datetime.date(2027, 1, 4)),
        ("", D("9940.00"), None),
    ]
