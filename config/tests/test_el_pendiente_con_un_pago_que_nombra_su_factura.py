"""El pendiente «Lo por pagar» cuenta los pedidos que deben con los pagos que nombran una factura
(spec #172, ticket #174): la cuenta en la base suma a lo pagado del pedido los renglones que
nombran a sus facturas ligadas. Y decide igual que la lectura cuando un egreso deja pagado de más
a una factura (ticket #175). Los datos comunes están en `tests.pagos_por_factura`."""

import datetime

import pytest

from config import pendientes
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _de_torre_arce(c):
    (pendiente,) = [
        p for p in pendientes.de(c.lupe) if p.que == "Lo por pagar" and p.obra == c.torre_arce
    ]
    return pendiente.cifra, pendiente.detalle


def test_sin_pagos_debe_pe15_con_los_demas_de_torre_arce(c):
    """Control: PE-10 $19,940.00, PE-13 $700.00, PE-15 $3,000.00 e IR-5 $1,000.00."""
    assert _de_torre_arce(c) == ("$24,640.00", "4 pedidos con saldo por pagar")


def test_pe15_con_3000_que_nombran_f501_no_debe(c):
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)

    assert _de_torre_arce(c) == ("$21,640.00", "3 pedidos con saldo por pagar")


def test_pe15_con_2999_99_que_nombran_f501_debe_un_centavo(c):
    transferencia(c.rosa, (c["F-501"], "2999.99"), fecha=DIA)

    assert _de_torre_arce(c) == ("$21,640.01", "4 pedidos con saldo por pagar")


def test_pe15_con_3000_a_f501_y_el_egreso_de_200_no_debe(c):
    """Los $200.00 pagados de más a F-501 quedan a favor de PE-15: no debe."""
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)
    c.egreso(88, "200.00", c["F-501"], dia=12)

    assert _de_torre_arce(c) == ("$21,640.00", "3 pedidos con saldo por pagar")


def test_pe15_con_2800_a_f501_y_sin_egreso_debe_200(c):
    transferencia(c.rosa, (c["F-501"], "2800.00"), fecha=DIA)

    assert _de_torre_arce(c) == ("$21,840.00", "4 pedidos con saldo por pagar")
