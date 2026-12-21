"""Dos pedidos a la vez en una obra, y un cambio del umbral a la vez (ADR 0036, enmienda del ADR
0010): `pedidos.crear` toma la obra al final, con `FOR NO KEY UPDATE`, y con ella tomada relee el
umbral y suma los pedidos recientes a su proveedor. Así se forman en fila y el segundo ve al
primero.

Umbral de $50,000.00. Cemex cotiza el cemento y la arena a $25,862.07: un bulto de cemento, para
los muros del Edificio 1, y un m3 de arena, para los del Edificio 2, son $30,000.00 cada uno, de
orígenes distintos. Para que el segundo espere, el primero se detiene con la obra tomada, en cuanto
suma los recientes (`umbral.recientes`).
"""

from decimal import Decimal as D

import pytest

from compras import cotizaciones, pedidos, proveedores, umbral
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests.utiles import arboleda, constructora_robledo, requisitar
from cuentas import historial
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

URGENTE = "Urgente: colado del lunes"


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    requisitar(g, (g.muros(2), "MAT-ARE", "1"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("25862.07")), Precio(g.insumo("MAT-ARE"), D("25862.07"))],
    )
    return cemex


def _crear(g, cemex, robledo, clave, motivo=URGENTE):
    """El pedido a Cemex de lo por pedir del insumo `clave`."""
    renglones = [r for r in pedidos.propuesta(g.obra, cemex) if r.fila.insumo.clave == clave]
    return lambda: pedidos.crear(
        g.compras, g.obra, cemex, robledo, renglones, motivo_de_autorizacion=motivo
    )


def test_dos_a_la_vez_el_segundo_suma_al_primero(monkeypatch, g, cemex, robledo):
    detenida = hilos.detener(monkeypatch, umbral, "recientes")

    primero, segundo = hilos.la_segunda_espera(
        detenida, _crear(g, cemex, robledo, "MAT-CEM"), _crear(g, cemex, robledo, "MAT-ARE")
    )

    uno, otro = primero.resultado(), segundo.resultado()
    assert (uno.estado, uno.recientes_para_el_umbral) == (EstadoDePedido.EMITIDO, D("0.00"))
    assert (otro.estado, otro.recientes_para_el_umbral) == (
        EstadoDePedido.POR_AUTORIZAR,
        D("30000.00"),
    )
    assert list(Pedido.objects.get(pk=otro.pk).sumados_al_umbral.all()) == [uno]


def test_si_el_segundo_viene_sin_motivo_no_queda_nada_de_el(monkeypatch, g, cemex, robledo):
    detenida = hilos.detener(monkeypatch, umbral, "recientes")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _crear(g, cemex, robledo, "MAT-CEM"),
        _crear(g, cemex, robledo, "MAT-ARE", motivo=""),
    )

    uno = primero.resultado()
    with pytest.raises(pedidos.SinMotivo):
        segundo.resultado()
    assert list(Pedido.objects.all()) == [uno]
    arena = RenglonDeRequisicion.objects.get(insumo__clave="MAT-ARE")
    assert (arena.estado, arena.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("1"))


def _cambiar_el_umbral(g, cifra: str):
    admin = crear_administrador("admin-del-umbral")
    obra = Obra.objects.get(pk=g.obra.pk)
    return lambda: parametros.cambiar(
        admin,
        obra,
        nombre=obra.nombre,
        fecha_de_corte=obra.fecha_de_corte,
        umbral_de_autorizacion=D(cifra),
    )


def test_un_pedido_que_espera_al_cambio_del_umbral_usa_el_nuevo(monkeypatch, g, cemex, robledo):
    """El umbral baja a $20,000.00 mientras se crea el pedido de $30,000.00, que la pantalla abrió
    con el de $50,000.00: espera al cambio y se mide con el que quedó."""
    detenido = hilos.detener(monkeypatch, historial, "registrar_cambio")

    cambio, pedido = hilos.la_segunda_espera(
        detenido, _cambiar_el_umbral(g, "20000.00"), _crear(g, cemex, robledo, "MAT-CEM")
    )

    cambio.resultado()
    assert pedido.resultado().estado == EstadoDePedido.POR_AUTORIZAR


def test_el_cambio_del_umbral_espera_al_pedido_que_se_crea(monkeypatch, g, cemex, robledo):
    """El pedido de $30,000.00 ya se midió contra el de $50,000.00 y se emite; el cambio a
    $20,000.00 entra después y no lo reevalúa."""
    detenida = hilos.detener(monkeypatch, umbral, "recientes")

    pedido, cambio = hilos.la_segunda_espera(
        detenida, _crear(g, cemex, robledo, "MAT-CEM"), _cambiar_el_umbral(g, "20000.00")
    )

    assert pedido.resultado().estado == EstadoDePedido.EMITIDO
    cambio.resultado()
    assert Obra.objects.get(pk=g.obra.pk).umbral_de_autorizacion == D("20000.00")
