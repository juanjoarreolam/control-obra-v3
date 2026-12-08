"""El tope de un pago a un pedido es su por pagar (#40): lo que cobran sus facturas más lo por
facturar, menos lo pagado; el rechazo lo dice con la misma cifra. Las demás validaciones del pago
siguen como estaban.

Los datos comunes y lo que dan están en `compras.tests.lo_por_pagar`.
"""

from decimal import Decimal as D

import pytest

from compras import pagos, pedidos
from compras.tests.lo_por_pagar import DE_F1, DE_F2, Arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Arboleda(archivos_en_memoria)


@pytest.fixture
def cajero(a):
    """Registra pagos sin ver costos (ningún rol de serie es así)."""
    return con_rol(
        crear_administrador("admin2"), crear_usuario("cajero"), a.obra, Accion.REGISTRAR_PAGOS
    )


def _ca1(a):
    """CA-1 con los datos comunes: por pagar $5,512.50."""
    ca1 = a.pedido(1, "11600.00")
    a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F2)
    a.pagar(ca1, "6000.00")
    return ca1


def _ca5(a):
    """CA-5, pagado completo sin factura y cerrado con faltante: $1,160.00 a favor."""
    ca5 = a.pedido(5, "2320.00")
    a.pagar(ca5, "2320.00")
    a.cerrar_con_faltante(ca5, "1160.00")
    return ca5


def _rechazo(a, pedido, monto: str, *, quien=None) -> str:
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        a.pagar(pedido, monto, quien=quien)
    return str(rechazo.value)


def test_se_paga_justo_el_por_pagar_del_pedido(a):
    ca1 = _ca1(a)

    a.pagar(ca1, "5512.50")

    assert pagos.saldo_por_pagar(ca1) == D("0.00")


def test_un_centavo_mas_se_rechaza_con_el_por_pagar_a_quien_ve_costos(a, cajero):
    ca1 = _ca1(a)

    assert _rechazo(a, ca1, "5512.51") == (
        "El pago rebasa el saldo por pagar del pedido CA-1: $5,512.50."
    )
    assert _rechazo(a, ca1, "5512.51", quien=cajero) == (
        "El pago rebasa el saldo por pagar del pedido CA-1."
    )
    assert [p.monto for p in pagos.de(ca1)] == [D("6000.00")]


def test_con_saldo_a_favor_el_rechazo_dice_cuanto_a_quien_ve_costos(a, cajero):
    ca5 = _ca5(a)

    assert _rechazo(a, ca5, "0.01") == (
        "El pedido CA-5 ya no tiene saldo por pagar: tiene $1,160.00 a favor."
    )
    assert _rechazo(a, ca5, "0.01", quien=cajero) == "El pedido CA-5 ya no tiene saldo por pagar."


def test_la_factura_que_rebasa_lo_que_sigue_pedido_se_paga_completa(a):
    ca4 = a.pedido(4, "5800.00")
    a.cerrar_con_faltante(ca4, "1160.00")  # siguen pedidos $4,640.00
    a.factura(ca4, 4, "5800.00", fecha=DE_F2)

    assert _rechazo(a, ca4, "5800.01") == (
        "El pago rebasa el saldo por pagar del pedido CA-4: $5,800.00."
    )
    a.pagar(ca4, "5800.00")  # con el tope de antes, se rechazaba desde $4,640.01

    assert [p.monto for p in pagos.de(ca4)] == [D("5800.00")]


def test_las_demas_validaciones_siguen_igual(a):
    ca1 = _ca1(a)

    assert _rechazo(a, ca1, "0.00") == "El monto debe ser mayor que cero."

    otro = a.pedido(2, "2320.00")
    pedidos.cancelar(a.g.compras, otro, "Ya no se necesita")
    assert _rechazo(a, otro, "100.00") == "El pedido CA-2 no se puede pagar: está cancelado."
    assert pagos.de(otro) == []
