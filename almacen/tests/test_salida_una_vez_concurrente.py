"""Dos envíos a la vez del mismo formulario de la salida registran una sola vez (spec #61, ticket
#67; ADR 0032), por la pantalla, con el arnés de hilos y dos clientes del almacenista: el primero
se detiene dentro de su operación, ya adentro de la unidad de trabajo del almacén (con el token
apartado y el insumo bloqueado), y el segundo espera el token. Al soltarlo, el que pierde lleva a
donde llevó el primero, con el mensaje. Datos y ayudas: `almacen.tests.salida_una_vez`."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from almacen import libro, salidas
from almacen.tests.salida_una_vez import (
    REGISTRADA,
    TRES_REGISTRADAS,
    YA_ENVIADA,
    YA_ENVIADAS,
    a_la_partida,
    a_varios_conceptos,
    abierta,
    cantidades,
    con_requisiciones,
    registradas,
)
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from tests import hilos
from tests.elementos import mensajes_con_su_nivel

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    g = obra_con_almacen()
    with con_requisiciones(g):
        yield g


@pytest.fixture
def clientes(g) -> list[Client]:
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(g.almacenista)
    return clientes


@pytest.fixture
def primera_detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _mensajes_al_llegar(cliente, direccion: str) -> list[tuple[str, str]]:
    """Los mensajes que ve `cliente` al seguir la redirección a `direccion`."""
    return mensajes_con_su_nivel(cliente.get(direccion).content.decode())


def test_a_una_partida_el_mismo_formulario_a_la_vez_registra_una_sola_salida(
    primera_detenida, clientes, g
):
    cemento = g.entra("MAT-CEM", "3")
    url = a_la_partida(g, cemento, g.muros(1))
    envio = abierta(clientes[0], url, {"cantidad": "3"})

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(url, envio),
        lambda: clientes[1].post(url, envio),
    )

    respuestas = [primera.resultado(), segunda.resultado()]
    (salida,) = salidas.de_la_obra(g.obra)
    detalle = reverse("almacen:salida", args=[salida.pk])
    assert [r["Location"] for r in respuestas] == [detalle] * 2
    assert libro.existencia(cemento) == 0
    assert _mensajes_al_llegar(clientes[0], detalle) == [REGISTRADA]
    # El que pierde ve el mensaje, no el rechazo por existencia.
    assert _mensajes_al_llegar(clientes[1], detalle) == [YA_ENVIADA]


def test_a_varios_conceptos_el_mismo_formulario_a_la_vez_registra_tres_salidas_y_no_seis(
    primera_detenida, clientes, g
):
    cemento = g.entra("MAT-CEM", "12")
    url = a_varios_conceptos(g, cemento)
    envio = abierta(clientes[0], url, cantidades(g, {1: "3", 2: "2", 3: "1"}))

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(url, envio),
        lambda: clientes[1].post(url, envio),
    )

    lista = reverse("almacen:salidas", args=[g.obra.pk])
    assert [r["Location"] for r in (primera.resultado(), segunda.resultado())] == [lista] * 2
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]
    assert libro.existencia(cemento) == D("6")
    assert _mensajes_al_llegar(clientes[0], lista) == [TRES_REGISTRADAS]
    assert _mensajes_al_llegar(clientes[1], lista) == [YA_ENVIADAS]


# Un rechazo nunca le gana al mensaje: el primero termina entre la pregunta del segundo y el
# formulario que el segundo vuelve a pintar.


@pytest.mark.parametrize("cual", ["a una partida", "a varios conceptos"])
def test_el_segundo_envio_que_no_valida_mientras_el_primero_se_registra_ve_el_mensaje(
    monkeypatch, clientes, g, cual
):
    """El segundo envío llega sin cantidad (en 0, o con todas vacías) y pregunta por el token
    cuando el primero aún no se registra; el primero termina antes de que el segundo pinte su error:
    la pantalla vuelve a preguntar y lleva a donde llevó el primero, con el mensaje."""
    cemento = g.entra("MAT-CEM", "12")
    if cual == "a una partida":
        url = a_la_partida(g, cemento, g.muros(1))
        envio, sin_cantidad = abierta(clientes[0], url, {"cantidad": "3"}), {"cantidad": "0"}
    else:
        url = a_varios_conceptos(g, cemento)
        envio = abierta(clientes[0], url, cantidades(g, {1: "3", 2: "2", 3: "1"}))
        sin_cantidad = cantidades(g, {1: "", 2: "", 3: ""})
    ya_pregunto = hilos.detener(monkeypatch, doble_envio, "preguntar")

    segunda = hilos.en_otro_hilo(lambda: clientes[1].post(url, {**envio, **sin_cantidad}))
    ya_pregunto.esperar()  # la segunda preguntó: nadie había mandado ese formulario
    try:
        primera = hilos.en_otro_hilo(lambda: clientes[0].post(url, envio)).resultado()
    finally:
        ya_pregunto.soltar()

    destino = primera["Location"]
    assert segunda.resultado()["Location"] == destino
    ya_enviado = YA_ENVIADA if cual == "a una partida" else YA_ENVIADAS
    assert _mensajes_al_llegar(clientes[1], destino) == [ya_enviado]
    assert len(registradas(g)) == (1 if cual == "a una partida" else 3)
