"""Recibir un pedido mientras sale material de los mismos insumos: la recepción bloquea el pedido
y luego abre la unidad de trabajo del almacén con lo que llegó; la salida, solo el insumo. Se
forman en fila y terminan las dos, con la existencia que dejan juntas.

Con el arnés de hilos, la primera se detiene al entrar a la unidad de trabajo (con el insumo ya
bloqueado) y la otra espera.
"""

from decimal import Decimal as D

import pytest

import archivos
from almacen import libro, salidas
from compras import cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 167"


@pytest.fixture
def detenida(monkeypatch) -> hilos.Detenida:
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def pedido(g):
    """20 bultos de cemento y 10 m3 de arena pedidos a Cemex."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave, cantidad in (("MAT-CEM", "20"), ("MAT-ARE", "10")):
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("180")), Precio(g.insumo("MAT-ARE"), D("300"))],
    )
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


@pytest.fixture
def recibir(almacenista, archivos_en_memoria):
    """`recibir(pedido, {clave: cantidad})`: una entrega con la foto de la remisión."""

    def recibir(pedido, cantidades):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        renglones = {
            renglon: D(cantidades[renglon.insumo.clave]) for renglon in pedido.renglones.all()
        }
        return recepciones.recibir(almacenista, pedido, renglones, ficha_de_la_foto=subida.ficha)

    return recibir


def _sale(g, almacenista, clave, cantidad):
    return lambda: salidas.registrar(
        almacenista, g.insumo(clave), g.muros(1), D(cantidad), recibe=crear_usuario("cabo")
    )


def test_recibir_mientras_sale_el_mismo_insumo_terminan_las_dos(
    g, almacenista, pedido, recibir, detenida
):
    recibir(pedido, {"MAT-CEM": "10", "MAT-ARE": "4"})  # en el hilo de la prueba: no se detiene

    # La recepción espera el cemento, que tiene la salida.
    salida, recepcion = hilos.la_segunda_espera(
        detenida,
        _sale(g, almacenista, "MAT-CEM", "6"),
        lambda: recibir(pedido, {"MAT-CEM": "10", "MAT-ARE": "6"}),
    )

    salida.resultado()
    recepcion.resultado()
    assert libro.existencia(g.insumo("MAT-CEM")) == D("14")
    assert libro.existencia(g.insumo("MAT-ARE")) == D("10")


def test_salir_mientras_se_recibe_el_mismo_insumo_espera_y_ve_lo_recibido(
    g, almacenista, pedido, recibir, detenida
):
    """La recepción detenida ya tiene sus insumos: la salida espera y sale de lo que llegó."""
    recepcion, salida = hilos.la_segunda_espera(
        detenida,
        lambda: recibir(pedido, {"MAT-CEM": "20", "MAT-ARE": "10"}),
        _sale(g, almacenista, "MAT-ARE", "8"),
    )

    recepcion.resultado()
    salida.resultado()
    assert libro.existencia(g.insumo("MAT-ARE")) == D("2")
