"""El pedido nuevo y Devolver al proveedor pintan el campo del registro común de formularios ya
enviados (`cuentas.doble_envio.ConToken`, spec #61, ticket #64), y desde el ticket #66 su token
queda en ese registro y no en el pedido ni en la devolución. El campo conserva su nombre y su
formato, así que un envío armado como lo armaba la pantalla de antes sirve igual. Y las
ayudas comunes de las pruebas: abrir una pantalla y leer lo que manda su formulario protegido
(`tests.envio.envio_al_abrir`), y leer los mensajes de la página con su nivel
(`tests.elementos.mensajes_con_su_nivel`).

Lo demás de estas dos pantallas ya lo vigilan sus pruebas: sin token, o con uno ilegible, caducan
sin registrar nada (`test_pedido_nuevo_token_de_otra_obra.py`,
`test_un_envio_sin_token_o_con_uno_que_no_se_entiende_caduca`; `test_devolver_una_vez.py`,
`test_un_envio_sin_token_caduca_y_abierto_otra_vez_registra`), y el pedido nuevo con los campos de
antes caduca y regresa como recién abierto (`test_pedido_nuevo_por_lote_y_partida.py`,
`test_un_envio_con_los_nombres_de_antes_caduca`).

El pedido nuevo: Arboleda tiene 10 bultos de cemento por pedir a Cemex, a $195, y Constructora
Robledo (clave CA) compra. La devolución: el caso base de la recepción, 15 bultos de «Cemento
gris» (4 en Muros E1, 6 en Muros E2 y 5 en Muros E3) y 0.8 m3 de arena, todo al almacén.
"""

import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, devoluciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda
from compras.tests.utiles import cantidad_en_el_pedido_nuevo, envio_de_devolver
from cuentas import doble_envio
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

# Un token como lo pintaba la pantalla de antes en su campo `token`: el UUID con sus guiones.
DE_LA_PANTALLA_DE_ANTES = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def por_pedir(g, cemex, robledo):
    """El renglón de los 10 bultos de cemento por pedir a Cemex, en Muros E1."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return renglon


def _url_del_pedido_nuevo(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _pide(client, g, cemex, renglon, cantidad: str) -> dict[str, list[str]]:
    """El pedido nuevo recién abierto por compras, con `cantidad` en el campo del renglón."""
    client.force_login(g.compras)
    envio = envio_al_abrir(client, _url_del_pedido_nuevo(g, cemex))
    return envio | {cantidad_en_el_pedido_nuevo(renglon): [cantidad]}


def _devuelto_del_cemento(client, recepcion) -> str:
    pantalla = solo_lo_que_queda._detalle(client, recepcion)
    return texto(elemento(pantalla, "[data-devuelto]"))


# El pedido nuevo.


def test_el_pedido_nuevo_enviado_dos_veces_crea_un_solo_ca_1_y_quedan_6(
    client, g, cemex, por_pedir
):
    envio = _pide(client, g, cemex, por_pedir, "4")
    url = _url_del_pedido_nuevo(g, cemex)

    primero = client.post(url, envio)
    segundo = client.post(url, envio)

    (pedido,) = Pedido.objects.all()
    assert pedido.folio == "CA-1"
    assert primero.url == segundo.url == reverse("compras:pedido", args=[pedido.pk])
    por_pedir.refresh_from_db()
    assert por_pedir.por_pedir == D("6")


def test_un_pedido_nuevo_armado_como_la_pantalla_de_antes_mandado_dos_veces_crea_uno(
    client, g, cemex, por_pedir
):
    envio = _pide(client, g, cemex, por_pedir, "4")
    # El campo de hoy: el mismo nombre y el mismo formato que el de antes.
    (pintado,) = envio["token"]
    assert pintado == str(uuid.UUID(pintado))
    de_antes = envio | {"token": [DE_LA_PANTALLA_DE_ANTES]}
    url = _url_del_pedido_nuevo(g, cemex)

    client.post(url, de_antes)
    client.post(url, de_antes)

    (pedido,) = Pedido.objects.all()
    ya = doble_envio.preguntar(DE_LA_PANTALLA_DE_ANTES, pedidos.formulario_nuevo(g.obra))
    assert ya.registrado == pedido.pk
    por_pedir.refresh_from_db()
    assert por_pedir.por_pedir == D("6")


def test_la_ayuda_abre_el_pedido_nuevo_dos_veces_con_tokens_distintos(client, g, cemex, por_pedir):
    primero = _pide(client, g, cemex, por_pedir, "4")
    segundo = _pide(client, g, cemex, por_pedir, "3")
    url = _url_del_pedido_nuevo(g, cemex)

    assert primero["token"] != segundo["token"]
    # Listos para mandar: cada uno crea su pedido.
    assert client.post(url, primero).status_code == 302
    assert client.post(url, segundo).status_code == 302
    assert sorted(p.folio for p in Pedido.objects.all()) == ["CA-1", "CA-2"]
    por_pedir.refresh_from_db()
    assert por_pedir.por_pedir == D("3")


# Devolver al proveedor.


def test_devolver_enviada_dos_veces_registra_una_sola_devolucion(client, almacenista, recepcion):
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    envio = envio_de_devolver(client, recepcion, {"Cemento gris": "5"}, motivo="Llegó dañado")

    client.post(url, envio)
    client.post(url, envio)

    assert recepcion.devoluciones.count() == 1
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"


def test_devolver_armada_como_la_pantalla_de_antes_mandada_dos_veces_registra_una(
    client, almacenista, recepcion
):
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    envio = envio_de_devolver(client, recepcion, {"Cemento gris": "5"}, motivo="Llegó dañado")
    assert envio["token"] == str(uuid.UUID(envio["token"]))
    de_antes = envio | {"token": DE_LA_PANTALLA_DE_ANTES}

    client.post(url, de_antes)
    client.post(url, de_antes)

    assert recepcion.devoluciones.count() == 1
    ya = doble_envio.preguntar(DE_LA_PANTALLA_DE_ANTES, devoluciones.formulario(recepcion))
    assert isinstance(ya, doble_envio.YaSeEnvio)
    assert _devuelto_del_cemento(client, recepcion) == "Devuelto: 5 bulto"


def test_los_mensajes_de_devolver_con_su_nivel(client, almacenista, recepcion):
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    envio = envio_de_devolver(client, recepcion, {"Cemento gris": "5"}, motivo="Llegó dañado")

    primero = client.post(url, envio, follow=True)
    segundo = client.post(url, envio, follow=True)

    assert mensajes_con_su_nivel(primero.content.decode()) == [
        (
            "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris».",
            "success",
        )
    ]
    ((ya_enviado, nivel),) = mensajes_con_su_nivel(segundo.content.decode())
    assert ya_enviado.startswith("Ese formulario ya se había enviado: ")
    assert nivel == "info"
