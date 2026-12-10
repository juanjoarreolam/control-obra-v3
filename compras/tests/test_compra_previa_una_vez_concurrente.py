"""Dos envíos a la vez de la compra previa nueva (spec #61, ticket #71; ADR 0032), por la pantalla,
con el arnés de hilos y dos clientes de compras: el primero se detiene dentro de su operación, con
el token ya apartado en el registro común, y el segundo espera ese token. La compra previa no
tiene documento que bloquear: lo único que los ordena es el token.

Datos: Arboleda tiene 195.60612 bultos de «Cemento gris» por requisitar; la compra previa del caso
es de 3 bultos a $215.00, del 1 de agosto de 2026."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from compras import previas, saldo
from compras.tests.utiles import arboleda
from cuentas import doble_envio
from tests import hilos
from tests.elementos import mensajes_con_su_nivel
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DEL_CASO = {"cantidad": ["3"], "unidad": [""], "precio": ["215"], "fecha": ["2026-08-01"]}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def clientes(g) -> list[Client]:
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(g.compras)
    return clientes


@pytest.fixture
def primera_detenida(monkeypatch):
    return hilos.detener(monkeypatch, doble_envio, "apartar")


def _nueva(g) -> str:
    return f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM"


def _mensajes_en_la_lista(cliente, g) -> list[tuple[str, str]]:
    pagina = cliente.get(reverse("compras:previas", args=[g.obra.pk])).content.decode()
    return mensajes_con_su_nivel(pagina)


def test_el_mismo_formulario_a_la_vez_captura_una_sola(primera_detenida, clientes, g):
    envio = {**envio_al_abrir(clientes[0], _nueva(g)), **DEL_CASO}

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: clientes[0].post(_nueva(g), envio),
        lambda: clientes[1].post(_nueva(g), envio),
    )

    lista = reverse("compras:previas", args=[g.obra.pk])
    assert [r["Location"] for r in (primera.resultado(), segunda.resultado())] == [lista] * 2
    assert [c.cantidad for c in previas.de(g.obra)] == [D("3")]
    assert saldo.de_la_obra(g.obra)[g.insumo("MAT-CEM").pk].por_requisitar == D("192.60612")
    assert _mensajes_en_la_lista(clientes[0], g) == [
        ("Compra previa de Cemento gris capturada.", "success")
    ]
    assert _mensajes_en_la_lista(clientes[1], g) == [
        (
            "Ese formulario ya se había enviado: no se capturó otra compra previa. Para capturar "
            "otra, abre el formulario de nuevo.",
            "info",
        )
    ]


def test_el_segundo_envio_que_no_valida_mientras_el_primero_se_captura_ve_el_mensaje(
    monkeypatch, clientes, g
):
    """El segundo envío llega sin cantidad y pregunta por el token cuando el primero aún no se
    captura; el primero termina antes de que el segundo pinte su rechazo: la pantalla vuelve a
    preguntar, y el mensaje le gana."""
    envio = {**envio_al_abrir(clientes[0], _nueva(g)), **DEL_CASO}
    ya_pregunto = hilos.detener(monkeypatch, doble_envio, "preguntar")

    segunda = hilos.en_otro_hilo(lambda: clientes[1].post(_nueva(g), {**envio, "cantidad": [""]}))
    ya_pregunto.esperar()  # la segunda preguntó: nadie había mandado ese formulario
    try:
        primera = hilos.en_otro_hilo(lambda: clientes[0].post(_nueva(g), envio)).resultado()
    finally:
        ya_pregunto.soltar()

    lista = reverse("compras:previas", args=[g.obra.pk])
    assert primera["Location"] == lista
    # La segunda no se queda en la captura (200) con su rechazo: va a la lista.
    assert segunda.resultado().get("Location") == lista
    assert [c.cantidad for c in previas.de(g.obra)] == [D("3")]
    assert _mensajes_en_la_lista(clientes[1], g) == [
        (
            "Ese formulario ya se había enviado: no se capturó otra compra previa. Para capturar "
            "otra, abre el formulario de nuevo.",
            "info",
        )
    ]
