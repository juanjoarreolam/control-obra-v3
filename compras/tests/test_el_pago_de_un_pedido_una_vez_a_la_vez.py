"""Dos envíos a la vez del formulario de los pagos de un pedido (spec #61, ticket #70; ADR 0010 y
0032). El primero se detiene dentro de su operación, ya con el pedido bloqueado y su token
apartado (justo después de leer su saldo por pagar); el segundo, en otro hilo con su propia
conexión y su propio cliente, espera el candado del pedido. Si son el mismo formulario, el segundo
encuentra el token del primero y ve el mensaje, no el rechazo del saldo; si son dos formularios,
cada uno se juzga como siempre.

CA-1, de Arboleda: 3 bultos de cemento a $195.00 más IVA del 16 %, $678.60. Los pagos llevan
fecha del 15 de octubre de 2026, el día en que se queda el reloj, y referencia «SPEI 123».
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from compras import pagos
from compras.tests.utiles import arboleda, constructora_robledo, pedido_de_cemento
from obras.tests.utiles import asignar, crear_usuario
from tests import hilos
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)


@pytest.fixture(autouse=True)
def _el_15_de_octubre(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 15, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def ca1():
    g = arboleda()
    pedido = pedido_de_cemento(g, constructora_robledo(), "3")
    assert (pedido.folio, pagos.saldo_por_pagar(pedido)) == ("CA-1", D("678.60"))
    return pedido


@pytest.fixture
def clientes(ca1) -> list[Client]:
    """Dos clientes de contabilidad, cada uno con su sesión."""
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", ca1.obra)
    juntos = [Client(), Client()]
    for cliente in juntos:
        cliente.force_login(contabilidad)
    return juntos


def _url(pedido) -> str:
    return reverse("compras:pagos_del_pedido", args=[pedido.pk])


def _abierto(cliente, pedido, monto: str) -> dict[str, list[str]]:
    """Lo que manda el formulario de los pagos de `pedido` recién abierto, con `monto`."""
    pago = {"fecha": ["2026-10-15"], "monto": [monto], "referencia": ["SPEI 123"]}
    return envio_al_abrir(cliente, _url(pedido)) | pago


def _errores_generales(respuesta) -> list[str]:
    registrar = elemento(respuesta.content.decode(), "[data-registrar-pago]")
    listas = re.findall(r'<ul class="errorlist nonfield">(.*?)</ul>', registrar, re.S)
    return [texto(error) for lista in listas for error in re.findall(r"<li>(.*?)</li>", lista)]


def test_el_mismo_formulario_desde_dos_clientes_a_la_vez_registra_un_solo_pago(
    monkeypatch, ca1, clientes
):
    envio = _abierto(clientes[0], ca1, "678.60")
    detenido = hilos.detener(monkeypatch, pagos, "saldo_por_pagar")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(_url(ca1), envio),
        lambda: clientes[1].post(_url(ca1), envio),
    )

    for respuesta in (primero.resultado(), segundo.resultado()):
        assert respuesta.status_code == 302
        assert respuesta["Location"] == _url(ca1)
    assert [p.monto for p in pagos.de(ca1)] == [D("678.60")]
    pantalla = clientes[1].get(_url(ca1)).content.decode()
    assert mensajes_con_su_nivel(pantalla) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "rebasa el saldo por pagar" not in pantalla


def test_dos_formularios_a_la_vez_se_juzgan_como_siempre(monkeypatch, ca1, clientes):
    envios = [_abierto(cliente, ca1, "600.00") for cliente in clientes]
    detenido = hilos.detener(monkeypatch, pagos, "saldo_por_pagar")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(_url(ca1), envios[0]),
        lambda: clientes[1].post(_url(ca1), envios[1]),
    )

    assert primero.resultado().status_code == 302
    rechazo = segundo.resultado()
    assert rechazo.status_code == 200
    assert _errores_generales(rechazo) == [
        "El pago rebasa el saldo por pagar del pedido CA-1: $78.60."
    ]
    assert [p.monto for p in pagos.de(ca1)] == [D("600.00")]
