"""Dos envíos a la vez de enviar un traspaso (spec #61, ticket #69; ADR 0032), por la pantalla,
con el arnés de hilos y dos clientes del almacenista.

Datos: Bosques Arboleda tiene 3 bultos de «Cemento gris» y los envía a Cumbres, cuyo cemento
también va en bultos; Cumbres tiene 2 bultos en su almacén."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from almacen import libro
from almacen.models import Traspaso
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import doble_envio
from tests import hilos
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se envió otro traspaso. Para enviar otro, abre el "
    "formulario de nuevo.",
    "info",
)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cumbres():
    cumbres = obra_con_almacen("Cumbres")
    cumbres.entra("MAT-CEM", "2")
    return cumbres


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "3")


@pytest.fixture
def clientes(g) -> list[Client]:
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(g.almacenista)
    return clientes


def _url(g) -> str:
    return reverse("almacen:enviar_traspaso", args=[g.obra.pk])


def _abierto(cliente, g, cemento, cumbres, cantidad: str) -> dict:
    envio = envio_al_abrir(cliente, _url(g))
    return {**envio, "destino": str(cumbres.obra.pk), f"cantidad-{cemento.pk}": cantidad}


def _liga(traspaso, g) -> str:
    return f"{reverse('almacen:traspaso', args=[traspaso.pk])}?obra={g.obra.pk}"


def _mensajes_al_volver(cliente, traspaso, g) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(cliente.get(_liga(traspaso, g)).content.decode())


def test_el_mismo_formulario_a_la_vez_envia_un_solo_traspaso(
    monkeypatch, clientes, g, cumbres, cemento
):
    """El primero se detiene dentro de su operación, ya adentro de la unidad de trabajo del
    almacén (con el token apartado y el cemento bloqueado); el segundo espera el token."""
    primera_detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
    envio = _abierto(clientes[0], g, cemento, cumbres, "3")

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(_url(g), envio),
        lambda: clientes[1].post(_url(g), envio),
    )

    respuestas = [primera.resultado(), segunda.resultado()]
    (traspaso,) = Traspaso.objects.filter(origen=g.obra)
    assert [r["Location"] for r in respuestas] == [_liga(traspaso, g)] * 2
    assert libro.existencia(cemento) == 0
    assert _mensajes_al_volver(clientes[0], traspaso, g) == [
        (f"Traspaso {traspaso.pk} enviado a Cumbres.", "success")
    ]
    assert _mensajes_al_volver(clientes[1], traspaso, g) == [YA_ENVIADO]


def test_dos_formularios_distintos_a_la_vez_se_juzgan_como_hoy(
    monkeypatch, clientes, g, cumbres, cemento
):
    primera_detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
    envios = [_abierto(cliente, g, cemento, cumbres, "2") for cliente in clientes]

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(_url(g), envios[0]),
        lambda: clientes[1].post(_url(g), envios[1]),
    )

    assert primera.resultado().status_code == 302
    rechazo = segunda.resultado()
    assert rechazo.status_code == 200
    assert texto(elemento(rechazo.content.decode(), "[data-errores-del-envio]")) == (
        "Cemento gris: Sale más de la existencia: hay 1 bulto."
    )
    assert Traspaso.objects.filter(origen=g.obra).count() == 1
    assert libro.existencia(cemento) == D("1")


def test_un_formulario_invalido_no_le_gana_al_mensaje(monkeypatch, clientes, g, cumbres, cemento):
    """El segundo envío llega con la cantidad borrada y se detiene justo después de preguntar por
    su token, cuando el primero aún no llega; el primero se envía mientras tanto. Al soltarlo, la
    pantalla vuelve a preguntar antes de pintar el rechazo, y gana el mensaje."""
    detenida = hilos.detener(monkeypatch, doble_envio, "preguntar")
    envio = _abierto(clientes[0], g, cemento, cumbres, "1")
    borrada = hilos.en_otro_hilo(
        lambda: clientes[1].post(_url(g), {**envio, f"cantidad-{cemento.pk}": ""})
    )
    detenida.esperar()
    try:
        assert clientes[0].post(_url(g), envio).status_code == 302
    finally:
        detenida.soltar()

    respuesta = borrada.resultado()

    (traspaso,) = Traspaso.objects.filter(origen=g.obra)
    assert respuesta.status_code == 302 and respuesta["Location"] == _liga(traspaso, g)
    assert _mensajes_al_volver(clientes[1], traspaso, g) == [YA_ENVIADO]
    assert libro.existencia(cemento) == D("2")
