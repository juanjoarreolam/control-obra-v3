"""Dos registros de pagos a un proveedor a la vez (spec #172, ticket #177; ADR 0010): registrar
una transferencia toma los candados de todos los pedidos que toca, por pk, y después los de sus
facturas, y lee el tope de cada renglón con ellos tomados. El primero se detiene dentro de su
operación justo después de leer lo por pagar (`por_pagar.de_varios`), ya con sus candados; el
segundo, en otro hilo con su propia conexión, espera el candado de un pedido que comparten.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. El reloj se queda el 12 Dic
2026 a mediodía.
"""

import datetime
import uuid
from decimal import Decimal as D

import pytest

from compras import pagos, por_pagar
from compras.models import Transferencia
from tests import hilos
from tests.pagos_por_factura import DatosComunes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

HOY = datetime.date(2026, 12, 12)


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 12, 18, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


def _pago(c, referencia: str, *renglones):
    """El registro de Rosa, de Encinal a Materiales del Bajío, cada uno con su formulario (su
    token): cada renglón `(folio, monto)`."""
    montos = [(c[folio], D(cuanto)) for folio, cuanto in renglones]
    return lambda: pagos.registrar_transferencia(
        c.rosa,
        c.encinal,
        c.bajio,
        fecha=HOY,
        referencia=referencia,
        monto=sum((cuanto for _, cuanto in montos), D(0)),
        renglones=montos,
        token=uuid.uuid4(),
    )


def test_dos_de_4000_a_f102_a_la_vez_dejan_uno_y_el_otro_se_rechaza_por_el_saldo(monkeypatch, c):
    detenido = hilos.detener(monkeypatch, por_pagar, "de_varios")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        _pago(c, "SPEI-1", ("F-102", "4000.00")),
        _pago(c, "SPEI-2", ("F-102", "4000.00")),
    )

    assert primero.resultado().referencia == "SPEI-1"
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        segundo.resultado()
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar de la factura F-102: $0.00."
    assert list(Transferencia.objects.values_list("referencia", flat=True)) == ["SPEI-1"]
    assert pagos.pagado(c["PE-10"]) == D("4000.00")


def test_dos_sin_factura_de_2500_a_pe12_a_la_vez_dejan_uno_y_el_otro_se_rechaza(monkeypatch, c):
    # Sin factura no hay otro candado: los forma en fila el del pedido.
    detenido = hilos.detener(monkeypatch, por_pagar, "de_varios")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        _pago(c, "SPEI-1", ("PE-12", "2500.00")),
        _pago(c, "SPEI-2", ("PE-12", "2500.00")),
    )

    assert primero.resultado().referencia == "SPEI-1"
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        segundo.resultado()
    assert str(rechazo.value) == (
        "El pago rebasa lo que le queda por facturar al pedido PE-12: $0.00."
    )
    assert pagos.pagado(c["PE-12"]) == D("2500.00")


def test_dos_que_comparten_pedidos_en_orden_contrario_se_forman_en_fila(monkeypatch, c):
    detenido = hilos.detener(monkeypatch, por_pagar, "de_varios")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        _pago(c, "SPEI-1", ("F-201", "3000.00"), ("F-101", "6000.00")),
        _pago(c, "SPEI-2", ("F-102", "4000.00"), ("PE-11", "1000.00")),
    )

    assert primero.resultado().referencia == "SPEI-1"
    assert segundo.resultado().referencia == "SPEI-2"
    assert pagos.pagado(c["PE-10"]) == D("10000.00")
    assert pagos.pagado(c["PE-11"]) == D("4000.00")
