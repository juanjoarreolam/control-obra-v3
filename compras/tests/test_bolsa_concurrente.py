"""Los artículos de la bolsa se bloquean sin arrastrar la obra (ADR 0010): mientras una operación
tiene bloqueado un artículo, otro pedido de la misma obra se crea y confirma sin esperarla.

Antes, el candado del artículo arrastraba la obra (por el `ordering` del artículo): no había
deadlock, pero los pedidos de la obra hacían fila, porque el pedido nuevo toma la obra al
confirmar (su FK es diferido). La operación se detiene con el artículo ya bloqueado mientras el
otro pedido corre en otro hilo con su propia conexión.
"""

from decimal import Decimal as D

import pytest

from compras import bolsa, comprometido, empresas, pedidos, proveedores
from compras.models import EstadoDePedido, EstadoDeRenglon, Pedido
from compras.tests.utiles import arboleda
from obras import avisos
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pedir(g):
    """`pedir(articulo, precio)` es la operación que pide todo el artículo a Cemex."""
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    def pedir(articulo, precio):
        a_pedir = [pedidos.Renglon(articulo, articulo.cantidad, D(precio))]
        return lambda: pedidos.crear(g.compras, g.obra, cemex, robledo, a_pedir)

    return pedir


def test_dos_pedidos_con_articulos_de_la_bolsa_de_la_misma_obra_terminan_los_dos(
    g, pedir, monkeypatch
):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("1"))
    primero_detenido = hilos.detener(monkeypatch, comprometido, "apartar")

    primero = hilos.en_otro_hilo(pedir(guantes, "30"))
    primero_detenido.esperar()  # ya apartó los guantes
    segundo = hilos.en_otro_hilo(pedir(casco, "80"))
    assert segundo.termina_en(5)  # no espera al primero
    primero_detenido.soltar()

    creados = {primero.resultado(), segundo.resultado()}
    # El segundo se emitió primero: no se asume el orden de los folios.
    assert {(p.estado, p.folio) for p in Pedido.objects.all()} == {
        (EstadoDePedido.EMITIDO, "CA-1"),
        (EstadoDePedido.EMITIDO, "CA-2"),
    }
    assert creados == set(Pedido.objects.all())
    guantes.refresh_from_db()
    casco.refresh_from_db()
    assert (guantes.estado, casco.estado) == (EstadoDeRenglon.PEDIDO, EstadoDeRenglon.PEDIDO)


def test_un_articulo_que_se_rechaza_no_detiene_un_pedido_de_otro_articulo(g, pedir, monkeypatch):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("1"))
    rechazo_detenido = hilos.detener(monkeypatch, avisos, "avisar")

    rechazo = hilos.en_otro_hilo(lambda: bolsa.rechazar(g.compras, guantes, "No hay presupuesto"))
    rechazo_detenido.esperar()  # ya rechazó los guantes y avisa a quien los pidió
    pedido = hilos.en_otro_hilo(pedir(casco, "80"))
    assert pedido.termina_en(5)  # no espera al rechazo
    rechazo_detenido.soltar()

    rechazo.resultado()
    assert pedido.resultado().estado == EstadoDePedido.EMITIDO
    guantes.refresh_from_db()
    casco.refresh_from_db()
    assert (guantes.estado, casco.estado) == (EstadoDeRenglon.RECHAZADO, EstadoDeRenglon.PEDIDO)
