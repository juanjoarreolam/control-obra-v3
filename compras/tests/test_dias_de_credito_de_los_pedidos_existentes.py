"""Los días de crédito de los pedidos que ya existían (spec #35, ticket #38): una migración se los da
con las cotizaciones de sus renglones tal como están: los menores de ellas, o cero si un renglón es
de contado, no tiene cotización o la suya no dice los días. El estado del pedido no importa.

Las cotizaciones son de Cemex en Bosques Arboleda: Q30 (crédito a 30 días) y Q15 (crédito a 15),
con el cemento (MAT-CEM) o la arena (MAT-ARE) requisitados para los muros del Edificio 1. Los
pedidos se crean hoy con los servicios y se dejan como los de antes: en cero días.
"""

import functools
import importlib
from decimal import Decimal as D

import pytest
from django.db.migrations.loader import MigrationLoader

from compras import cotizaciones, pedidos, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import EstadoDePedido, FormaDePago, Pedido, RenglonDePedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    constructora_robledo,
    requisitar,
)

pytestmark = pytest.mark.django_db

MIGRACION = "0030_dias_de_credito_de_los_pedidos_existentes"
migracion = importlib.import_module(f"compras.migrations.{MIGRACION}")

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"
PRECIOS = {CEMENTO: "195", ARENA: "380"}
Q30 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=30)
Q15 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15)


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@functools.cache
def _modelos_de_la_migracion():
    """Los modelos como los ve la migración al correr, sin los métodos ni las propiedades de los
    de hoy."""
    return MigrationLoader(None).project_state(("compras", MIGRACION), at_end=False).apps


def _migrar() -> None:
    """La migración, sobre la base de la prueba y con sus modelos, no con los de hoy: la base de
    pruebas la corre vacía, así que lo que solo truena con datos se vería hasta producción."""
    migracion.llenar(_modelos_de_la_migracion(), None)


def _pedido(g, cemex, robledo, *cotizadas: tuple[Condiciones, str]) -> Pedido:
    """Requisita 2 de cada insumo, Cemex cotiza cada uno con sus condiciones y se le pide todo.
    Deja el pedido como los de antes: en cero días."""
    for condiciones, clave in cotizadas:
        requisitar(g, (g.muros(1), clave, "2"))
        cotizaciones.capturar(
            g.compras,
            g.obra,
            cemex,
            [Precio(g.insumo(clave), D(PRECIOS[clave]))],
            condiciones=condiciones,
        )
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    Pedido.objects.filter(pk=pedido.pk).update(dias_de_credito=0)
    return Pedido.objects.get(pk=pedido.pk)


def _dias(pedido) -> int:
    return Pedido.objects.get(pk=pedido.pk).dias_de_credito


def test_el_emitido_de_Q30_y_Q15_toma_15(g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo, (Q30, CEMENTO), (Q15, ARENA))
    assert (pedido.estado, pedido.renglones.count()) == (EstadoDePedido.EMITIDO, 2)

    _migrar()

    assert _dias(pedido) == 15


def test_el_emitido_con_un_renglon_sin_cotizacion_queda_en_cero(g, cemex, robledo):
    sin_cotizacion = _pedido(g, cemex, robledo, (Q30, CEMENTO), (Q30, ARENA))
    RenglonDePedido.objects.filter(
        pedido=sin_cotizacion, renglon_de_requisicion__insumo__clave=ARENA
    ).update(cotizacion=None)
    solo_q30 = _pedido(g, cemex, robledo, (Q30, CEMENTO))  # control: este sí toma sus días

    _migrar()

    assert (_dias(sin_cotizacion), _dias(solo_q30)) == (0, 30)


def test_el_cancelado_de_Q30_toma_30_su_estado_no_importa(g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo, (Q30, CEMENTO))
    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")
    assert Pedido.objects.get(pk=pedido.pk).estado == EstadoDePedido.CANCELADO

    _migrar()

    assert _dias(pedido) == 30


def test_el_cerrado_de_solo_Q30_toma_30(g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo, (Q30, CEMENTO))
    Pedido.objects.filter(pk=pedido.pk).update(estado=EstadoDePedido.CERRADO)

    _migrar()

    assert _dias(pedido) == 30
