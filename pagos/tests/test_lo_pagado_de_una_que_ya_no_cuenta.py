"""El pago que nombra una factura que ya no cuenta (cancelada, sustituida o que el SAT no encuentra)
y ya no está ligada, en General › Pagos (spec #172, historias 34 y 41): cuenta en el último pedido
al que ella estuvo ligada, así que «Registrar pago» no vuelve a ofrecer lo que ya cubrió, lo a
favor lleva al pedido cancelado que lo tiene, y el reporte y el filtro de empresa lo cuentan en la
obra y la empresa de ese pedido.

La regla y las cifras de cada pedido están en
`compras/tests/test_el_pago_de_una_factura_que_ya_no_cuenta.py`; los datos comunes, en
`tests.pagos_por_factura`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db.models import Sum

from compras import facturas, pedidos
from compras.models import RenglonDeTransferencia
from pagos import lo_por_pagar, registrar_pago, reporte
from tests.pagos_por_factura import (
    DatosComunes,
    documentos_en_registrar_pago,
    en_el_sat,
    transferencia,
)

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)
HOY = datetime.date(2026, 12, 21)


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 21, 15, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


def _a_favor(c) -> dict[str, D]:
    """Lo a favor de cada pedido que tiene, por su folio, en lo por pagar de Rosa."""
    return {a.pedido.folio: a.monto for a in lo_por_pagar.de(c.rosa, HOY).a_favor}


def test_registrar_pago_no_ofrece_f201b_que_ya_cubre_el_pago_de_f201_desligada(client, c):
    transferencia(c.rosa, (c["F-201"], "3000.00"), fecha=DIA)
    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    facturas.desligar(c.tomas, c["F-201"], c["PE-11"])

    client.force_login(c.rosa)
    html = client.get(registrar_pago.direccion(c.encinal, c.bajio)).text

    ofrecidos = set(documentos_en_registrar_pago(html))
    assert registrar_pago.clave(f201b) not in ofrecidos
    # Control: sí ofrece los demás, también lo por facturar de su mismo pedido.
    los_demas = ("F-101", "F-102", "F-501", "PE-10", "PE-11", "PE-12")
    assert ofrecidos == {registrar_pago.clave(c[folio]) for folio in los_demas}


def test_pe15_cancelado_lleva_a_favor_los_3000_a_f501_cancelada_en_el_sat(c):
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)
    en_el_sat(c["F-501"])

    pedidos.cancelar(c.g_torre.compras, c["PE-15"], "Ya no se ocupa")

    assert _a_favor(c) == {"PE-15": D("3000.00")}


def test_pe15_cancelado_con_f501_vigente_no_lleva_nada_a_favor_y_pe12_si_lo_suyo(c):
    """El pago de F-501, que sí cuenta, se va con ella. Control: el de PE-12, sin factura, sí queda
    a favor al cancelarlo."""
    transferencia(
        c.rosa, (c["F-501"], "3000.00"), (c["PE-12"], "700.00"), fecha=DIA, referencia="TR-5"
    )

    pedidos.cancelar(c.g_torre.compras, c["PE-15"], "Ya no se ocupa")
    pedidos.cancelar(c.g_bosque.compras, c["PE-12"], "Ya no se ocupa")

    assert _a_favor(c) == {"PE-12": D("700.00")}


def test_el_reporte_lleva_a_torre_arce_los_4000_a_f102_desligada_solo_si_el_sat_la_cancela(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    assert reporte.de(c.rosa, reporte.SEMANA, DIA).pagado == D("0.00")

    en_el_sat(c["F-102"])

    lectura = reporte.de(c.rosa, reporte.SEMANA, DIA)
    por_obra = {g.obra.nombre: g.pagado for g in lectura.grupos if g.pagado}
    assert por_obra == {"Torre Arce": D("4000.00")}
    renglones = RenglonDeTransferencia.objects.aggregate(suma=Sum("monto"))["suma"]
    assert lectura.pagado == renglones == D("4000.00")


def test_el_filtro_de_empresa_ofrece_a_roble_por_los_1000_a_f301_solo_si_el_sat_la_cancela(c):
    """IR-5, cancelado, no debe nada y Roble no tiene otro pedido: la ofrece solo lo pagado."""
    transferencia(c.rosa, (c["F-301"], "1000.00"), fecha=DIA)
    pedidos.cancelar(c.g_torre.compras, c["IR-5"], "Ya no se ocupa")
    assert list(lo_por_pagar.con_algo(c.rosa)) == [c.encinal]

    en_el_sat(c["F-301"])

    assert list(lo_por_pagar.con_algo(c.rosa)) == [c.encinal, c.roble]
