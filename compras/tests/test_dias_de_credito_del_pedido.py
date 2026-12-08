"""Los días de crédito del pedido (spec #35, ticket #38): al crearse toma los menores de las
cotizaciones de sus renglones, y un renglón de contado, sin cotización o con una cotización a
crédito sin días o sin forma de pago lo deja en cero. Quedan congelados al crearlo: corregir
después la cotización no los mueve, tampoco si el pedido espera a que dirección lo autorice.

Las cotizaciones son de Cemex en Bosques Arboleda: Q30 (crédito a 30 días), Q15 (crédito a 15),
QC (contado), QS (crédito sin días) y QB (sin forma de pago: el proveedor no la dijo). Cada una
cotiza el cemento (MAT-CEM), la arena (MAT-ARE) o los dos, requisitados para los muros del
Edificio 1.
"""

import dataclasses
from decimal import Decimal as D

import pytest

from compras import cotizaciones, pedidos, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import EstadoDePedido, FormaDePago, Pedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    constructora_robledo,
    requisitar,
)

pytestmark = pytest.mark.django_db

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"
PRECIOS = {CEMENTO: "195", ARENA: "380"}

Q30 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=30)
Q15 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15)
QC = Condiciones(forma_de_pago=FormaDePago.CONTADO)
QS = Condiciones(forma_de_pago=FormaDePago.CREDITO)
QB = Condiciones()
A_45 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=45)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _precios(g, claves) -> list[Precio]:
    return [Precio(g.insumo(clave), D(PRECIOS[clave])) for clave in claves]


def _cotizar(g, cemex, condiciones: Condiciones, *claves: str):
    """Requisita 2 de cada insumo de `claves` y Cemex los cotiza con `condiciones`."""
    requisitar(g, *[(g.muros(1), clave, "2") for clave in claves])
    return cotizaciones.capturar(
        g.compras, g.obra, cemex, _precios(g, claves), condiciones=condiciones
    )


def _corregir(g, cotizacion, condiciones: Condiciones, *claves: str) -> None:
    """La misma cotización, con sus mismos precios y otras condiciones."""
    cotizaciones.corregir(
        g.compras,
        cotizacion,
        _precios(g, claves),
        fecha=cotizacion.fecha,
        condiciones=condiciones,
    )


def _pedir(g, cemex, robledo, renglones=None) -> Pedido:
    """El pedido a Cemex de todo lo por pedir (o de `renglones`), con motivo por si rebasa el
    umbral."""
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex) if renglones is None else renglones,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _dias(pedido) -> int:
    """Los días de crédito guardados del pedido."""
    return Pedido.objects.get(pk=pedido.pk).dias_de_credito


@pytest.mark.parametrize(
    ("cotizadas", "dias"),
    [
        ([(Q30, CEMENTO)], 30),
        ([(Q30, CEMENTO), (Q15, ARENA)], 15),
        ([(Q30, CEMENTO, ARENA)], 30),
        ([(Q30, CEMENTO), (QC, ARENA)], 0),
        ([(Q30, CEMENTO), (QS, ARENA)], 0),
        ([(Q30, CEMENTO), (QB, ARENA)], 0),
        ([(QC, CEMENTO)], 0),
    ],
    ids=[
        "solo-Q30",
        "Q30-y-Q15-da-15-no-0",
        "dos-renglones-de-Q30-dan-30-no-60",
        "Q30-y-QC",
        "Q30-y-QS",
        "Q30-y-QB",
        "solo-QC",
    ],
)
def test_al_crearse_toma_los_menores_dias_de_las_cotizaciones_de_sus_renglones(
    g, cemex, robledo, cotizadas, dias
):
    for condiciones, *claves in cotizadas:
        _cotizar(g, cemex, condiciones, *claves)

    pedido = _pedir(g, cemex, robledo)

    assert pedido.renglones.count() == sum(len(claves) for _, *claves in cotizadas)
    assert _dias(pedido) == dias


def test_un_renglon_sin_cotizacion_deja_al_pedido_en_cero(g, cemex, robledo):
    _cotizar(g, cemex, Q30, CEMENTO, ARENA)
    propuesta = pedidos.propuesta(g.obra, cemex)
    sin_la_de_la_arena = [
        dataclasses.replace(r, cotizacion=None) if r.fila.insumo.clave == ARENA else r
        for r in propuesta
    ]

    pedido = _pedir(g, cemex, robledo, sin_la_de_la_arena)

    assert [r.cotizacion is None for r in pedido.renglones.order_by("descripcion")] == [
        True,  # Arena
        False,  # Cemento gris, de Q30
    ]
    assert _dias(pedido) == 0


@pytest.mark.parametrize(
    "corregida",
    [A_45, QC],
    ids=["a-45-dias", "a-contado"],
)
def test_corregir_la_cotizacion_despues_no_mueve_los_dias_del_pedido(
    g, cemex, robledo, corregida
):
    q30 = _cotizar(g, cemex, Q30, CEMENTO)
    pedido = _pedir(g, cemex, robledo)

    _corregir(g, q30, corregida, CEMENTO)

    q30.refresh_from_db()
    assert (q30.forma_de_pago, q30.dias_de_credito) == (
        corregida.forma_de_pago,
        corregida.dias_de_credito,
    )
    assert _dias(pedido) == 30


def test_un_pedido_nuevo_toma_la_cotizacion_ya_corregida(g, cemex, robledo):
    q30 = _cotizar(g, cemex, Q30, CEMENTO)
    _corregir(g, q30, A_45, CEMENTO)

    pedido = _pedir(g, cemex, robledo)

    assert _dias(pedido) == 45


def test_el_pedido_por_autorizar_conserva_los_dias_de_cuando_se_creo(g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    q30 = _cotizar(g, cemex, Q30, CEMENTO)
    pedido = _pedir(g, cemex, robledo)
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    _corregir(g, q30, A_45, CEMENTO)

    pedidos.autorizar(g.direccion, pedido)

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.dias_de_credito) == (EstadoDePedido.EMITIDO, 30)
