"""Pagos a la vez que otras operaciones (ADR 0010): registrar un pago bloquea solo el pedido.

Un pago se detiene dentro de su transacción, ya con el candado del pedido (justo después de leer
su saldo por pagar), mientras la otra operación corre en otro hilo con su propia conexión.

En el sintético, 3 bultos de cemento a 195 sin IVA son 585 + 93.60 de IVA = 678.60.
"""

import datetime
from decimal import Decimal as D

import pytest

from compras import cotizaciones, empresas, pagos, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

HOY = datetime.date(2026, 10, 15)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )


def _requisitar_cemento(g, cuantos: str) -> None:
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(cuantos), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)


def _pedir(g, cemex, robledo) -> Pedido:
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


@pytest.fixture
def pedido(g, cemex, robledo):
    """Emitido: 3 bultos de cemento a 195 + IVA = 678.60."""
    _requisitar_cemento(g, "3")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return _pedir(g, cemex, robledo)


def test_mientras_se_registra_un_pago_se_crean_pedidos_de_la_misma_obra(
    monkeypatch, g, contabilidad, cemex, robledo, pedido
):
    _requisitar_cemento(g, "2")
    pago_detenido = hilos.detener(monkeypatch, pagos, "lo_que_se_puede_pagar")
    pago = hilos.en_otro_hilo(
        lambda: pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("300"), referencia="1")
    )
    pago_detenido.esperar()

    otro = hilos.en_otro_hilo(lambda: _pedir(g, cemex, robledo))
    termino = otro.termina_en(5)  # no espera al pago
    pago_detenido.soltar()

    assert termino
    assert otro.resultado().obra == g.obra
    assert pago.resultado().monto == D("300")


def test_dos_pagos_a_la_vez_del_mismo_pedido_no_rebasan_su_saldo_por_pagar(
    monkeypatch, contabilidad, pedido
):
    def pagar(monto: str, referencia: str):
        return lambda: pagos.registrar(
            contabilidad, pedido, fecha=HOY, monto=D(monto), referencia=referencia
        )

    primero_detenido = hilos.detener(monkeypatch, pagos, "lo_que_se_puede_pagar")
    # El segundo espera el candado del pedido.
    primero, segundo = hilos.la_segunda_espera(
        primero_detenido, pagar("600", "SPEI 1"), pagar("100", "SPEI 2")
    )

    assert primero.resultado().monto == D("600")
    with pytest.raises(pagos.PagoRechazado, match="rebasa el saldo por pagar"):
        segundo.resultado()
    assert pagos.saldo_por_pagar(pedido) == D("78.60")
