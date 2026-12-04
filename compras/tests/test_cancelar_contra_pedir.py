"""Cancelar una requisición mientras otro la pide en un pedido, y dos pedidos que la piden a la
vez (#57): ninguna termina en deadlock ni en error 500, y la requisición queda en el estado que
le toca. Igual rechazar o cancelar lo por pedir de un insumo (#647) mientras un pedido lo pide.

La primera operación se detiene dentro de su transacción (el pedido en cuanto bloquea de entrada
sus requisiciones o en cuanto aparta sus renglones de requisición; la cancelación en cuanto
cancela el suyo), mientras la otra corre en otro hilo con su propia conexión. Para cruzar los
candados de dos pedidos, la prueba tiene tomada una de las requisiciones mientras llegan.
"""

from decimal import Decimal as D

import pytest
from django.db import transaction

from compras import comprometido, empresas, pedidos, proveedores, requisiciones
from compras.models import (
    EstadoDePedido,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    Pedido,
    Requisicion,
)
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

RECHAZOS = (pedidos.PedidoRechazado, requisiciones.RequisicionRechazada)


@pytest.fixture
def pedido_detenido(monkeypatch) -> hilos.Detenida:
    """El primer pedido espera, ya apartados sus renglones de requisición
    (`comprometido.apartar`), hasta que la prueba lo suelte."""
    return hilos.detener(monkeypatch, comprometido, "apartar")


@pytest.fixture
def pedido_detenido_tras_bloquear_las_requisiciones(monkeypatch) -> hilos.Detenida:
    """El primer pedido espera en cuanto bloquea de entrada sus requisiciones
    (`requisiciones.bloquear_requisiciones`), antes de tocar sus renglones, hasta que la prueba
    lo suelte."""
    return hilos.detener(monkeypatch, requisiciones, "bloquear_requisiciones")


@pytest.fixture
def cancelacion_detenida(monkeypatch) -> hilos.Detenida:
    """La primera cancelación espera, ya cancelado su primer renglón, hasta que la prueba la
    suelte."""
    return hilos.detener(monkeypatch, requisiciones, "recalcular_estado")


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


def _enviada(g, *claves) -> tuple[Requisicion, list]:
    """Una requisición enviada con un renglón de 1 de cada insumo, en Muros del edificio 1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave in claves:
        requisiciones.agregar(requisicion, [g.muros(1)], g.insumo(clave), D("1"), motivo="P")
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


def _a_la_vez(detenida: hilos.Detenida, primera, segunda) -> list:
    """Corre `primera` hasta que se detiene, luego `segunda`, que la espera, y suelta a la
    primera. Devuelve lo que dio cada una o su rechazo (con mensaje); cualquier otro error falla
    la prueba."""
    hilo_1, hilo_2 = hilos.la_segunda_espera(detenida, primera, segunda)
    return [_resultado(hilo_1), _resultado(hilo_2)]


def _resultado(hilo: hilos.Hilo):
    try:
        return hilo.resultado()
    except RECHAZOS as rechazo:
        return rechazo


def _rechazos(resultados) -> list:
    return [r for r in resultados if isinstance(r, RECHAZOS)]


def test_cancelar_mientras_el_pedido_la_pide_espera_al_pedido_sin_deadlock(
    g, cemex, robledo, pedido_detenido_tras_bloquear_las_requisiciones
):
    """El pedido trae primero otra requisición; la cancelación llega cuando ya bloqueó de entrada
    las dos y aún no toca sus renglones. La cancelación espera a que el pedido termine y ya no
    tiene nada que cancelar. Si el pedido no las bloqueara de entrada, la cancelación pasaría sin
    esperarlo; en producción, uno bloquearía el renglón antes que la requisición y el otro al
    revés (deadlock)."""
    otra, (arena,) = _enviada(g, "MAT-ARE")
    requisicion, (cemento,) = _enviada(g, "MAT-CEM")

    resultados = _a_la_vez(
        pedido_detenido_tras_bloquear_las_requisiciones,
        _pedir(g, cemex, robledo, [arena, cemento]),
        lambda: requisiciones.cancelar(g.residente, requisicion, "Cambió el proyecto"),
    )

    (rechazo,) = _rechazos(resultados)
    assert isinstance(rechazo, requisiciones.RequisicionRechazada)
    assert "nada por pedir" in str(rechazo)
    assert Pedido.objects.count() == 1
    requisicion.refresh_from_db()
    otra.refresh_from_db()
    assert requisicion.estado == otra.estado == EstadoDeRequisicion.ATENDIDA


@pytest.mark.parametrize(
    ("quien", "operacion", "estado"),
    [
        ("compras", requisiciones.rechazar_insumo, EstadoDeRenglon.RECHAZADO),
        ("residente", requisiciones.cancelar_insumo, EstadoDeRenglon.CANCELADO),
    ],
)
def test_lo_por_pedir_de_un_insumo_mientras_el_pedido_lo_pide_espera_y_toma_lo_que_queda(
    g, cemex, robledo, pedido_detenido_tras_bloquear_las_requisiciones, quien, operacion, estado
):
    """El pedido trae el cemento de los muros del Edificio 1 y ya bloqueó de entrada la
    requisición; rechazar o cancelar lo por pedir del cemento llega antes de que toque sus
    renglones. Espera al pedido, porque toma la requisición antes de leer qué renglones toma, y
    toma solo el del Edificio 2. Si leyera antes de esperar, tomaría también el que el pedido
    acaba de pedir, y al llegarle su turno no rechazaría ni cancelaría nada."""
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"))
    (muros_2,) = requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("2"))
    requisiciones.enviar(g.residente, requisicion)
    muros_1.refresh_from_db()

    resultados = _a_la_vez(
        pedido_detenido_tras_bloquear_las_requisiciones,
        _pedir(g, cemex, robledo, [muros_1]),
        lambda: operacion(getattr(g, quien), requisicion, cemento, "Hay en almacén"),
    )

    assert not _rechazos(resultados)
    assert resultados[1] == 1
    for renglon in (muros_1, muros_2):
        renglon.refresh_from_db()
    assert (muros_1.estado, muros_2.estado) == (EstadoDeRenglon.PEDIDO, estado)
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_pedir_mientras_se_cancela_espera_y_rechaza_el_pedido_sin_apartar_nada(
    g, cemex, robledo, cancelacion_detenida
):
    """El pedido trae primero otra requisición y llega cuando la cancelación ya canceló la
    suya: espera a que termine y se rechaza sin apartar nada. (El orden de candados entre los
    dos lo vigila la prueba de cancelar mientras el pedido la pide.)"""
    otra, (arena,) = _enviada(g, "MAT-ARE")
    requisicion, (cemento,) = _enviada(g, "MAT-CEM")

    resultados = _a_la_vez(
        cancelacion_detenida,
        lambda: requisiciones.cancelar(g.residente, requisicion, "Cambió el proyecto"),
        _pedir(g, cemex, robledo, [arena, cemento]),
    )

    (rechazo,) = _rechazos(resultados)
    assert isinstance(rechazo, pedidos.PedidoRechazado)
    assert "no está por pedir" in str(rechazo)
    assert not Pedido.objects.exists()
    requisicion.refresh_from_db()
    otra.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.CANCELADA
    assert otra.estado == EstadoDeRequisicion.ENVIADA


def test_cancelar_lo_que_otro_ya_pidio_se_rechaza_con_mensaje(g, cemex, robledo, pedido_detenido):
    """El pedido aparta todo lo que falta; la cancelación llega antes de que termine."""
    requisicion, (cemento,) = _enviada(g, "MAT-CEM")

    resultados = _a_la_vez(
        pedido_detenido,
        _pedir(g, cemex, robledo, [cemento]),
        lambda: requisiciones.cancelar(g.residente, requisicion, "Cambió el proyecto"),
    )

    (rechazo,) = _rechazos(resultados)
    assert isinstance(rechazo, requisiciones.RequisicionRechazada)
    assert "nada por pedir" in str(rechazo)
    assert Pedido.objects.count() == 1
    cemento.refresh_from_db()
    requisicion.refresh_from_db()
    assert cemento.estado == EstadoDeRenglon.PEDIDO
    assert requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_dos_pedidos_que_piden_a_la_vez_lo_que_falta_la_dejan_atendida(
    g, cemex, robledo, pedido_detenido
):
    """Cada pedido pide un renglón; el segundo llega cuando el primero ya apartó el suyo."""
    requisicion, (cemento, arena) = _enviada(g, "MAT-CEM", "MAT-ARE")

    resultados = _a_la_vez(
        pedido_detenido,
        _pedir(g, cemex, robledo, [cemento]),
        _pedir(g, cemex, robledo, [arena]),
    )

    assert not _rechazos(resultados)
    assert sorted(p.folio for p in Pedido.objects.all()) == ["CA-1", "CA-2"]
    requisicion.refresh_from_db()
    assert requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_dos_pedidos_que_piden_de_dos_requisiciones_en_orden_cruzado_no_quedan_en_deadlock(
    g, cemex, robledo
):
    """El primer pedido trae A y luego B; el segundo, B y luego A. La prueba tiene tomada A: el
    primero llega y la espera sin tener nada, y el segundo llega detrás. Al soltarla, el primero
    toma A. Si cada uno bloqueara las requisiciones en el orden de sus renglones, el segundo ya
    tendría B y esperaría A, y el primero esperaría B: deadlock. Por pk, el segundo espera A sin
    tener B."""
    a, (cemento_a, arena_a) = _enviada(g, "MAT-CEM", "MAT-ARE")
    b, (cemento_b, arena_b) = _enviada(g, "MAT-CEM", "MAT-ARE")

    with transaction.atomic():
        requisiciones.bloquear_requisiciones([a.pk])
        primero = hilos.en_otro_hilo(_pedir(g, cemex, robledo, [cemento_a, cemento_b]))
        hilos.esperan_un_candado(1)  # el primero espera A
        segundo = hilos.en_otro_hilo(_pedir(g, cemex, robledo, [arena_b, arena_a]))
        hilos.esperan_un_candado(2)  # el segundo también, detrás del primero

    resultados = [_resultado(primero), _resultado(segundo)]
    assert not _rechazos(resultados)
    assert Pedido.objects.count() == 2
    for requisicion in (a, b):
        requisicion.refresh_from_db()
        assert requisicion.estado == EstadoDeRequisicion.ATENDIDA


def test_cancelar_un_pedido_mientras_otro_se_crea_con_la_misma_requisicion_no_queda_en_deadlock(
    g, cemex, robledo, pedido_detenido
):
    """Un pedido nuevo ya bloqueó A y B; se cancela otro que pidió de B. La cancelación espera
    a las requisiciones sin tener bloqueada la obra, a la que el nuevo llega al confirmar."""
    _, (cemento_a,) = _enviada(g, "MAT-CEM")
    _, (cemento_b, arena_b) = _enviada(g, "MAT-CEM", "MAT-ARE")
    anterior = _pedir(g, cemex, robledo, [arena_b])()  # en el hilo de la prueba: no se detiene

    resultados = _a_la_vez(
        pedido_detenido,
        _pedir(g, cemex, robledo, [cemento_a, cemento_b]),
        lambda: pedidos.cancelar(g.compras, anterior, "Otro proveedor"),
    )

    assert not _rechazos(resultados)
    anterior.refresh_from_db()
    assert anterior.estado == EstadoDePedido.CANCELADO
    arena_b.refresh_from_db()
    assert arena_b.estado == EstadoDeRenglon.POR_PEDIR
    assert Pedido.objects.count() == 2
