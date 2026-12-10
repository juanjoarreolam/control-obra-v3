"""Dos envíos a la vez del mismo pedido nuevo, por la pantalla (spec #61, ticket #66; ADR 0032):
uno crea el pedido y ve su mensaje de éxito; el otro espera al primero en el token del registro
común de formularios ya enviados y ve el mensaje de que el formulario ya se había enviado. Los dos
terminan en el mismo pedido.

Cada envío corre en su hilo, con su cliente y su conexión (`tests.hilos`). Para que el segundo
espere, el primero se detiene dentro de su operación, en cuanto aparta lo pedido de la requisición
(`comprometido.apartar`). Para que el primero termine entre la pregunta del segundo y lo que la
pantalla lee después (lo que hay por pedir), el segundo se detiene en cuanto pregunta por su token
(`doble_envio.preguntar`).

Arboleda tiene 10 bultos de cemento por pedir a «Materiales CIMA», a $195.00, y Constructora
Robledo (clave CA) compra; su umbral de autorización es de $100,000.00.
"""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from compras import comprometido
from compras.models import Pedido
from compras.tests import test_el_pedido_nuevo_una_vez as una_vez
from compras.tests.utiles import cantidad_en_el_pedido_nuevo
from cuentas import doble_envio
from tests import hilos
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_el_pedido_nuevo_una_vez`: Materiales CIMA, Constructora Robledo y
# Arboleda con sus 10 bultos por pedir.
cima, robledo, a = una_vez.cima, una_vez.robledo, una_vez.a

YA_ENVIADO = una_vez.YA_ENVIADO
NADA_POR_PEDIR = "No hay nada listo para pedir a Materiales CIMA."


def _clientes(g) -> list[Client]:
    """Dos clientes de compras, cada uno con su sesión: como dos pestañas o dos reintentos."""
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(g.compras)
    return clientes


def _abierto(cliente, g, proveedor, cantidad: str) -> dict[str, list[str]]:
    envio = envio_al_abrir(cliente, una_vez._url(g, proveedor))
    return envio | {cantidad_en_el_pedido_nuevo(g.renglon): [cantidad]}


def _mensajes(cliente, pedido) -> list[tuple[str, str]]:
    """Los mensajes que el cliente ve al abrir `pedido`."""
    detalle = cliente.get(reverse("compras:pedido", args=[pedido.pk]))
    return mensajes_con_su_nivel(detalle.content.decode())


def _el_primero_termina_tras_la_pregunta_del_segundo(monkeypatch, clientes, url, envio):
    """El segundo envío pregunta por su token y se detiene; el primero, el mismo formulario, corre
    entero; luego el segundo sigue. Devuelve las respuestas del primero y del segundo."""
    detenida = hilos.detener(monkeypatch, doble_envio, "preguntar")
    segundo = hilos.en_otro_hilo(lambda: clientes[1].post(url, envio))
    detenida.esperar()
    try:
        primero = hilos.en_otro_hilo(lambda: clientes[0].post(url, envio)).resultado()
    finally:
        detenida.soltar()
    return primero, segundo.resultado()


def test_dos_clientes_a_la_vez_con_el_mismo_formulario_crean_solo_ca_1(monkeypatch, a, cima):
    clientes = _clientes(a)
    url = una_vez._url(a, cima)
    envio = _abierto(clientes[0], a, cima, "4")
    detenido = hilos.detener(monkeypatch, comprometido, "apartar")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(url, envio),
        lambda: clientes[1].post(url, envio),
    )

    respuestas = [primero.resultado(), segundo.resultado()]

    ca_1 = Pedido.objects.get()
    assert ca_1.folio == "CA-1"
    detalle = reverse("compras:pedido", args=[ca_1.pk])
    for respuesta in respuestas:
        assert (respuesta.status_code, respuesta["Location"]) == (302, detalle)
    assert _mensajes(clientes[0], ca_1) == [("Pedido CA-1 emitido.", "success")]
    assert _mensajes(clientes[1], ca_1) == [(YA_ENVIADO, "info")]
    assert una_vez._por_pedir(a) == D("6")


def test_si_el_primero_pide_los_10_tras_la_pregunta_del_segundo_este_ve_el_mensaje(
    monkeypatch, a, cima
):
    clientes = _clientes(a)
    url = una_vez._url(a, cima)
    envio = _abierto(clientes[0], a, cima, "10")

    primero, segundo = _el_primero_termina_tras_la_pregunta_del_segundo(
        monkeypatch, clientes, url, envio
    )

    ca_1 = Pedido.objects.get()
    detalle = reverse("compras:pedido", args=[ca_1.pk])
    assert (primero.status_code, primero["Location"]) == (302, detalle)
    assert (segundo.status_code, segundo["Location"]) == (302, detalle)
    assert _mensajes(clientes[1], ca_1) == [(YA_ENVIADO, "info")]
    assert una_vez._por_pedir(a) == D("0")


def test_si_el_primero_pide_8_tras_la_pregunta_del_segundo_este_ve_el_mensaje_y_no_el_rechazo(
    monkeypatch, a, cima
):
    """Al segundo, con 8 en el formulario y ya solo 2 por pedir, el formulario lo rechazaría
    («Rebasa lo por pedir: 2 bulto.»): antes de mostrarlo, la pantalla vuelve a preguntar."""
    clientes = _clientes(a)
    url = una_vez._url(a, cima)
    envio = _abierto(clientes[0], a, cima, "8")

    primero, segundo = _el_primero_termina_tras_la_pregunta_del_segundo(
        monkeypatch, clientes, url, envio
    )

    ca_1 = Pedido.objects.get()
    detalle = reverse("compras:pedido", args=[ca_1.pk])
    assert (primero.status_code, primero["Location"]) == (302, detalle)
    assert (segundo.status_code, segundo["Location"]) == (302, detalle)
    assert _mensajes(clientes[1], ca_1) == [(YA_ENVIADO, "info")]
    assert una_vez._por_pedir(a) == D("2")
    # Control: otro formulario con 8, sí se rechaza.
    otro = _abierto(clientes[0], a, cima, "8")
    rechazado = clientes[0].post(url, otro)
    assert rechazado.status_code == 200
    error = texto(elemento(rechazado.content.decode(), "[data-error-del-campo]"))
    assert error == "Rebasa lo por pedir: 2 bulto."


def test_otro_formulario_enviado_cuando_ya_no_queda_nada_dice_que_no_hay_nada(a, cima):
    """El control de los anteriores: dos formularios abiertos a la vez; el primero pide los 10 y
    el otro, enviado después, ya no encuentra nada por pedir."""
    cliente = Client()
    cliente.force_login(a.compras)
    url = una_vez._url(a, cima)
    primero = _abierto(cliente, a, cima, "10")
    otro = _abierto(cliente, a, cima, "10")
    cliente.post(url, primero, follow=True)

    respuesta = cliente.post(url, otro, follow=True)

    assert respuesta.redirect_chain == [(reverse("compras:pedidos", args=[a.obra.pk]), 302)]
    assert mensajes_con_su_nivel(respuesta.content.decode()) == [(NADA_POR_PEDIR, "info")]
    assert Pedido.objects.count() == 1
