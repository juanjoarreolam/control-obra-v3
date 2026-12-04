"""Cerrar con faltante un pedido mientras se crea otro pedido con las mismas requisiciones (#94):
ninguna termina en deadlock, se forman en fila sobre las requisiciones, y lo que no llegó vuelve
a quedar por pedir en su requisición.

Para abrir la ventana, la prueba detiene una de las dos justo después de tomar los candados de
las requisiciones: el pedido nuevo al apartar (`comprometido.apartar`) o el cierre al regresar
(`comprometido.regresar`). La otra corre en otro hilo con su propia conexión y espera.
"""

from decimal import Decimal as D

import pytest

import archivos
from compras import comprometido, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.models import EstadoDePedido, EstadoDeRenglon, EstadoDeRequisicion, Pedido
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 94"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def recibir_parte(almacenista, archivos_en_memoria):
    """Recibe `cantidad` de cada renglón del pedido, con la foto de la remisión."""

    def recibir(pedido, cantidad):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        renglones = {renglon: cantidad for renglon in pedido.renglones.all()}
        return recepciones.recibir(almacenista, pedido, renglones, ficha_de_la_foto=subida.ficha)

    return recibir


def _enviada(g, *claves) -> tuple:
    """Una requisición enviada con un renglón de 10 de cada insumo, en Muros del edificio 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave in claves:
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo(clave), D("10"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    return requisicion, list(requisicion.renglones.order_by("pk"))


def _pedir(g, proveedor, empresa, renglones, cantidad=None):
    """Pide de esos renglones de requisición `cantidad` (o todo lo que falta)."""
    return lambda: pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        [pedidos.Renglon(r, cantidad or r.por_pedir, D("100")) for r in renglones],
    )


def _cerrar(g, pedido):
    return lambda: recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")


def test_cerrar_con_faltante_mientras_se_crea_un_pedido_con_la_misma_requisicion_espera_y_regresa(
    g, cemex, robledo, recibir_parte, monkeypatch
):
    """Un pedido nuevo ya bloqueó A y B; se cierra con faltante otro que pidió de B y del que
    llegaron 4 de 10. El cierre espera a las requisiciones sin tener la obra, a la que el nuevo
    llega al confirmar, y después regresa los 6 que faltaron."""
    a, (cemento_a,) = _enviada(g, "MAT-CEM")
    b, (cemento_b, arena_b) = _enviada(g, "MAT-CEM", "MAT-ARE")
    anterior = _pedir(g, cemex, robledo, [cemento_b])()  # en el hilo de la prueba
    recibir_parte(anterior, D("4"))
    pedido_detenido = hilos.detener(monkeypatch, comprometido, "apartar")

    # El cierre espera a las requisiciones del pedido nuevo.
    nuevo, cierre = hilos.la_segunda_espera(
        pedido_detenido, _pedir(g, cemex, robledo, [cemento_a, arena_b]), _cerrar(g, anterior)
    )

    nuevo.resultado()
    cierre.resultado()
    assert Pedido.objects.count() == 2
    anterior.refresh_from_db()
    assert anterior.estado == EstadoDePedido.CERRADO
    cemento_b.refresh_from_db()
    assert cemento_b.estado == EstadoDeRenglon.POR_PEDIR
    assert cemento_b.por_pedir == D("6")
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.estado == EstadoDeRequisicion.ATENDIDA
    assert b.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_el_pedido_nuevo_espera_al_cierre_y_pide_lo_que_este_regreso(
    g, cemex, robledo, recibir_parte, monkeypatch
):
    """El cierre ya regresó a por pedir los 6 de cemento que no llegaron y tiene la requisición;
    el pedido nuevo de esos 6 espera y, cuando el cierre confirma, los aparta."""
    b, (cemento_b,) = _enviada(g, "MAT-CEM")
    anterior = _pedir(g, cemex, robledo, [cemento_b])()
    recibir_parte(anterior, D("4"))
    cierre_detenido = hilos.detener(monkeypatch, comprometido, "regresar")

    # El pedido nuevo espera a la requisición que tiene el cierre.
    cierre, nuevo = hilos.la_segunda_espera(
        cierre_detenido, _cerrar(g, anterior), _pedir(g, cemex, robledo, [cemento_b], D("6"))
    )

    cierre.resultado()
    nuevo.resultado()
    cemento_b.refresh_from_db()
    assert cemento_b.estado == EstadoDeRenglon.PEDIDO
    assert cemento_b.por_pedir == 0
    b.refresh_from_db()
    assert b.estado == EstadoDeRequisicion.ATENDIDA
