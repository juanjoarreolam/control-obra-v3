"""Dos envíos a la vez de la devolución al almacén (spec #61, ticket #68; ADR 0032), por la
pantalla, con el arnés de hilos y dos clientes del almacenista: el primero se detiene dentro de su
operación, ya adentro de la unidad de trabajo del almacén (con la salida y el insumo bloqueados y
el token apartado), y el segundo espera el candado de la salida.

Datos: en Arboleda hay 10 bultos de «Cemento gris» y una salida de 3 a Muros de la Entrega de
Edificio 1: la existencia queda en 7 y hay 3 por devolver."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from almacen import libro, salidas
from almacen.tests.test_devolucion_al_almacen_una_vez import REGISTRADA, YA_ENVIADO
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from tests import hilos
from tests.elementos import mensajes_con_su_nivel
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "10")


@pytest.fixture
def salida(g, cemento):
    return salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")


@pytest.fixture
def clientes(g) -> list[Client]:
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(g.almacenista)
    return clientes


@pytest.fixture
def primera_detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _abierta(cliente, salida, cantidad: str) -> dict:
    envio = envio_al_abrir(cliente, reverse("almacen:salida", args=[salida.pk]))
    return {**envio, "cantidad": cantidad}


def _mensajes_al_volver(cliente, salida) -> list[tuple[str, str]]:
    pagina = cliente.get(reverse("almacen:salida", args=[salida.pk])).content.decode()
    return mensajes_con_su_nivel(pagina)


def test_el_mismo_formulario_a_la_vez_devuelve_una_sola_vez(
    primera_detenida, clientes, salida, cemento
):
    url = reverse("almacen:devolver", args=[salida.pk])
    envio = _abierta(clientes[0], salida, "3")

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(url, envio),
        lambda: clientes[1].post(url, envio),
    )

    detalle = reverse("almacen:salida", args=[salida.pk])
    assert [r["Location"] for r in (primera.resultado(), segunda.resultado())] == [detalle] * 2
    assert salida.devoluciones.count() == 1
    assert (libro.existencia(cemento), salidas.por_devolver(salida)) == (D("10"), D("0"))
    assert _mensajes_al_volver(clientes[0], salida) == [
        ("Devolución al almacén registrada.", "success")
    ]
    assert _mensajes_al_volver(clientes[1], salida) == [
        (
            "Ese formulario ya se había enviado: no se registró otra devolución. Para registrar "
            "otra, abre el formulario de nuevo.",
            "info",
        )
    ]


def test_dos_formularios_distintos_a_la_vez_se_juzgan_como_hoy(
    primera_detenida, clientes, salida, cemento
):
    url = reverse("almacen:devolver", args=[salida.pk])
    envios = [_abierta(cliente, salida, "2") for cliente in clientes]

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(url, envios[0]),
        lambda: clientes[1].post(url, envios[1]),
    )

    assert primera.resultado().status_code == segunda.resultado().status_code == 302
    assert salida.devoluciones.count() == 1
    assert (libro.existencia(cemento), salidas.por_devolver(salida)) == (D("9"), D("1"))
    assert _mensajes_al_volver(clientes[1], salida) == [
        ("No se devuelve más de lo que salió. Quedan 1 bulto por devolver.", "error")
    ]


def test_el_segundo_envio_sin_cantidad_mientras_el_primero_se_registra_ve_el_mensaje(
    monkeypatch, clientes, salida, cemento
):
    """El segundo envío llega sin cantidad y pregunta por el token cuando el primero aún no se
    registra; el primero termina antes de que el segundo ponga su rechazo: la pantalla vuelve a
    preguntar, y el mensaje le gana a «Anota cuánto regresa»."""
    url = reverse("almacen:devolver", args=[salida.pk])
    envio = _abierta(clientes[0], salida, "1")
    ya_pregunto = hilos.detener(monkeypatch, doble_envio, "preguntar")

    segunda = hilos.en_otro_hilo(lambda: clientes[1].post(url, {**envio, "cantidad": ""}))
    ya_pregunto.esperar()  # la segunda preguntó: nadie había mandado ese formulario
    try:
        primera = hilos.en_otro_hilo(lambda: clientes[0].post(url, envio)).resultado()
    finally:
        ya_pregunto.soltar()

    detalle = reverse("almacen:salida", args=[salida.pk])
    assert [primera["Location"], segunda.resultado()["Location"]] == [detalle] * 2
    assert salida.devoluciones.count() == 1
    assert (libro.existencia(cemento), salidas.por_devolver(salida)) == (D("8"), D("2"))
    assert _mensajes_al_volver(clientes[0], salida) == [REGISTRADA]
    assert _mensajes_al_volver(clientes[1], salida) == [YA_ENVIADO]
