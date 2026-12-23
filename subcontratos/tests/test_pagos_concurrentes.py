"""Dos pagos a la vez del mismo contrato (ADR 0010): el segundo espera al primero en el candado
del contrato, relee el saldo y se rechaza si ya no alcanza.

El primero se detiene dentro de su transacción, ya con el candado del contrato (justo después de
leer el saldo por pagar), mientras el segundo corre en otro hilo con su propia conexión.
"""

import datetime
from decimal import Decimal as D

import pytest

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import contratos, pagos
from subcontratos.tests.utiles import autorizado, con_alcance, contrato
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

AYER = datetime.date(2026, 10, 1)


def _con_anticipo_por_pagar():
    """Un contrato autorizado con anticipo de 1 000 sin IVA."""
    obra = crear_obra()
    control, direccion, contabilidad = (
        crear_usuario(n) for n in ("control", "direccion", "contabilidad")
    )
    asignar(control, "control-de-obra", obra)
    asignar(direccion, "direccion", obra)
    asignar(contabilidad, "contabilidad", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=1)
    pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    elegido = con_alcance(contrato(obra, control, iva=D("0")), pb, D("5000"), 1)
    contratos.editar(elegido.creado_por, elegido, contratos.Anticipo(D("1000"), AYER))
    return contabilidad, autorizado(elegido, control, direccion)


def test_dos_pagos_a_la_vez_que_juntos_rebasan_el_saldo_dejan_uno_solo(monkeypatch):
    contabilidad, elegido = _con_anticipo_por_pagar()

    def pagar(referencia: str):
        return lambda: pagos.registrar(
            contabilidad, elegido, fecha=AYER, monto=D("600"), referencia=referencia
        )

    primero_detenido = hilos.detener(monkeypatch, pagos, "saldo_por_pagar")
    primero = hilos.en_otro_hilo(pagar("SPEI 1"))
    primero_detenido.esperar()
    segundo = hilos.en_otro_hilo(pagar("SPEI 2"))
    assert not segundo.termina_en(1)  # espera el candado del contrato
    primero_detenido.soltar()

    assert primero.resultado().referencia == "SPEI 1"
    with pytest.raises(pagos.PagoRechazado, match="rebasa el saldo por pagar"):
        segundo.resultado()
    assert [p.referencia for p in pagos.de(elegido)] == ["SPEI 1"]
    assert pagos.saldo_por_pagar(elegido) == D("400.00")
