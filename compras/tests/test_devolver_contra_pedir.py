"""Devolver al proveedor lo recibido de un pedido mientras se crea otro pedido con las mismas
requisiciones (#88): ninguna termina en deadlock y la requisición queda en el estado que le toca.

El pedido nuevo se detiene en cuanto aparta sus renglones de requisición (`comprometido.apartar`,
ya bloqueó todas sus requisiciones); la devolución corre en otro hilo con su propia conexión,
toma el pedido que devuelve y espera esas requisiciones. Al soltarlo, el pedido nuevo llega a la
obra al confirmar (su llave foránea): si la devolución la tuviera bloqueada, cada una esperaría a
la otra.

Con una salida del mismo insumo a la vez (detenida al entrar a la unidad de trabajo del almacén,
con el insumo ya bloqueado), la devolución espera el insumo antes de pedir las requisiciones
(insumos antes que orígenes del pedido, ADR 0010): el pedido nuevo, que llega cuando la
devolución ya espera, no la espera a ella, y los tres terminan.
"""

from decimal import Decimal as D

import pytest

import archivos
from almacen import libro, salidas
from compras import (
    comprometido,
    devoluciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.models import EstadoDeRenglon, EstadoDeRequisicion, Pedido
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 88"


@pytest.fixture
def pedido_detenido(monkeypatch) -> hilos.Detenida:
    """El pedido nuevo espera, ya apartados sus renglones de requisición (`comprometido.apartar`),
    hasta que la prueba lo suelte."""
    return hilos.detener(monkeypatch, comprometido, "apartar")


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
def recibir(almacenista, archivos_en_memoria):
    """Recibe todo lo pedido de un pedido, con la foto de la remisión."""

    def recibir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        renglones = {renglon: renglon.cantidad for renglon in pedido.renglones.all()}
        return recepciones.recibir(almacenista, pedido, renglones, ficha_de_la_foto=subida.ficha)

    return recibir


def _enviada(g, *claves) -> tuple:
    """Una requisición enviada con un renglón de 10 de cada insumo, en Muros del edificio 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave in claves:
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo(clave), D("10"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    return requisicion, list(requisicion.renglones.order_by("pk"))


def _pedir(g, proveedor, empresa, renglones):
    """Pide todo lo que falta de esos renglones de requisición."""
    return lambda: pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        [pedidos.Renglon(r, r.por_pedir, D("100")) for r in renglones],
    )


def test_devolver_mientras_se_crea_un_pedido_con_la_misma_requisicion_no_queda_en_deadlock(
    g, cemex, robledo, almacenista, recibir, pedido_detenido
):
    """Un pedido nuevo ya bloqueó A y B; se devuelve todo lo recibido de otro que pidió de B. La
    devolución espera a las requisiciones sin tener bloqueada la obra, a la que el nuevo llega al
    confirmar."""
    a, (cemento_a,) = _enviada(g, "MAT-CEM")
    b, (cemento_b, arena_b) = _enviada(g, "MAT-CEM", "MAT-ARE")
    anterior = _pedir(g, cemex, robledo, [cemento_b])()  # en el hilo de la prueba: no se detiene
    recepcion = recibir(anterior)
    (recibido,) = recepcion.renglones.all()

    # La devolución espera a las requisiciones del pedido nuevo.
    nuevo, devolucion = hilos.la_segunda_espera(
        pedido_detenido,
        _pedir(g, cemex, robledo, [cemento_a, arena_b]),
        lambda: devoluciones.devolver(
            almacenista, recepcion, {recibido: D("10")}, motivo="Llegaron rotos"
        ),
    )

    nuevo.resultado()
    devolucion.resultado()
    assert Pedido.objects.count() == 2
    cemento_b.refresh_from_db()
    assert cemento_b.estado == EstadoDeRenglon.POR_PEDIR
    assert cemento_b.por_pedir == D("10")
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.estado == EstadoDeRequisicion.ATENDIDA
    assert b.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_devolver_mientras_sale_el_insumo_y_se_crea_otro_pedido_terminan_los_tres(
    monkeypatch, g, cemex, robledo, almacenista, recibir
):
    _, (cemento_a,) = _enviada(g, "MAT-CEM")
    _, (cemento_b, arena_b) = _enviada(g, "MAT-CEM", "MAT-ARE")
    anterior = _pedir(g, cemex, robledo, [cemento_b])()
    recepcion = recibir(anterior)
    (recibido,) = recepcion.renglones.all()
    cemento = g.insumo("MAT-CEM")
    salida_detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    salida = hilos.en_otro_hilo(
        lambda: salidas.registrar(
            almacenista, cemento, g.muros(1), D("3"), recibe=crear_usuario("cabo")
        )
    )
    salida_detenida.esperar()
    try:
        devolucion = hilos.en_otro_hilo(
            lambda: devoluciones.devolver(
                almacenista, recepcion, {recibido: D("5")}, motivo="Llegaron rotos"
            )
        )
        hilos.esperan_un_candado(1)  # ya bloqueó el pedido y espera el cemento
        assert not devolucion.termina_en(0)
        nuevo = hilos.en_otro_hilo(_pedir(g, cemex, robledo, [cemento_a, arena_b]))

        # El pedido nuevo no espera a la devolución, que aún no toma B. Se pregunta antes de que
        # la salida se suelte sola (a los `hilos.PAUSA` s): después, la devolución ya podría
        # terminar.
        assert nuevo.termina_en(hilos.PAUSA / 2)
    finally:
        salida_detenida.soltar()  # aunque una afirmación falle, como `hilos.la_segunda_espera`
    salida.resultado()
    devolucion.resultado()
    nuevo.resultado()
    assert libro.existencia(cemento) == D("2")
    cemento_b.refresh_from_db()
    assert cemento_b.por_pedir == D("5")
    assert Pedido.objects.count() == 2
