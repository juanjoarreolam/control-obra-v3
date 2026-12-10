"""Dos envíos a la vez del mismo formulario de Recibir (spec #61, ticket #72; ADR 0032 y 0010):
registran una sola recepción, y el que pierde lleva a ella con el mensaje de que el formulario ya
se había enviado, no con un rechazo.

Cada envío corre en su hilo, con su cliente y su conexión (`tests.hilos`), y los dos mandan lo
mismo: el formulario abierto una sola vez, con su token y su foto (un doble toque, el reintento
del celular). Dos formularios distintos a la vez registran dos recepciones:
`test_recibir_por_insumo_concurrente`.

El pedido CA-1 de Arboleda trae 15 bultos de «Cemento gris», repartidos en Edificio 1 (4),
Edificio 2 (6) y Edificio 3 (5), y 0.8 m3 de arena (`cemento_en_tres_lotes`).
"""

from decimal import Decimal as D

import pytest
from django.test import Client

from almacen import libro
from compras.models import EstadoDePedido
from compras.tests import test_recibir_una_vez as una_vez
from cuentas import doble_envio
from tests import hilos
from tests.elementos import mensajes_con_su_nivel, texto

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_recibir_una_vez`: Arboleda, su almacenista y el pedido CA-1.
g, almacenista, cemex, robledo, ca_1 = (
    una_vez.g,
    una_vez.almacenista,
    una_vez.cemex,
    una_vez.robledo,
    una_vez.ca_1,
)


@pytest.fixture
def clientes(almacenista):
    """Dos clientes con la sesión del almacenista: uno por envío."""
    dos = [Client(), Client()]
    for cliente in dos:
        cliente.force_login(almacenista)
    return dos


def _mandar(cliente, url, datos):
    return lambda: cliente.post(url, datos, follow=True)


def test_dos_envios_a_la_vez_del_mismo_formulario_registran_una_recepcion(
    monkeypatch, g, ca_1, clientes, archivos_en_memoria
):
    recibir = una_vez.Recibir(clientes[0], ca_1, archivos_en_memoria)
    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto())
    # El primero se detiene dentro de su operación, con el pedido tomado y el token apartado.
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _mandar(clientes[0], recibir.url, datos),
        _mandar(clientes[1], recibir.url, datos),
    )

    gana, pierde = primero.resultado(), segundo.resultado()
    (recepcion,) = ca_1.recepciones.all()
    assert una_vez._recibido_del_cemento(g, ca_1) == D("7")
    assert una_vez._a_donde(gana) == una_vez._la_recepcion(recepcion)
    assert mensajes_con_su_nivel(gana.content.decode()) == [(una_vez.REGISTRADA, "success")]
    assert una_vez._a_donde(pierde) == una_vez._la_recepcion(recepcion)
    assert mensajes_con_su_nivel(pierde.content.decode()) == [(una_vez.YA_ENVIADO, "info")]


def test_si_el_primero_cierra_el_pedido_despues_de_la_pregunta_del_segundo_este_va_a_su_recepcion(
    monkeypatch, g, ca_1, clientes, archivos_en_memoria
):
    recibir = una_vez.Recibir(clientes[0], ca_1, archivos_en_memoria)
    llegan = {"Cemento gris": "15", "Arena": "0.8"}
    datos = recibir.llenar(recibir.abrir(), llegan, foto=recibir.foto())
    # El segundo se detiene justo después de preguntar por su formulario, que aún no se envía;
    # mientras, el primero recibe todo y cierra el pedido.
    detenida = hilos.detener(monkeypatch, doble_envio, "preguntar")
    segundo = hilos.en_otro_hilo(_mandar(clientes[1], recibir.url, datos))
    detenida.esperar()
    try:
        gana = hilos.en_otro_hilo(_mandar(clientes[0], recibir.url, datos)).resultado()
        ca_1.refresh_from_db()
        assert ca_1.estado == EstadoDePedido.CERRADO
    finally:
        detenida.soltar()

    pierde = segundo.resultado()
    (recepcion,) = ca_1.recepciones.all()
    assert mensajes_con_su_nivel(gana.content.decode()) == [(una_vez.REGISTRADA, "success")]
    assert una_vez._a_donde(pierde) == una_vez._la_recepcion(recepcion)
    assert mensajes_con_su_nivel(pierde.content.decode()) == [(una_vez.YA_ENVIADO, "info")]
    assert una_vez.CERRADO not in pierde.content.decode()


def test_el_segundo_que_espero_al_pedido_y_ya_no_valida_va_a_su_recepcion(
    monkeypatch, g, ca_1, clientes, archivos_en_memoria
):
    """Los 15 bultos directo al frente: mientras el primero los registra, el segundo espera al
    pedido; al tomarlo, al cemento ya no le queda nada por recibir y su casilla ya no valida. La
    pantalla vuelve a preguntar con el pedido tomado, y antes de pintar el rechazo: el mensaje le
    gana."""
    recibir = una_vez.Recibir(clientes[0], ca_1, archivos_en_memoria)
    datos = recibir.llenar(
        recibir.abrir(), {"Cemento gris": "15"}, foto=recibir.foto(), directo=["Cemento gris"]
    )
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _mandar(clientes[0], recibir.url, datos),
        _mandar(clientes[1], recibir.url, datos),
    )

    gana, pierde = primero.resultado(), segundo.resultado()
    (recepcion,) = ca_1.recepciones.all()
    assert una_vez._recibido_del_cemento(g, ca_1) == D("15")
    assert mensajes_con_su_nivel(gana.content.decode()) == [(una_vez.REGISTRADA, "success")]
    assert una_vez._a_donde(pierde) == una_vez._la_recepcion(recepcion)
    assert mensajes_con_su_nivel(pierde.content.decode()) == [(una_vez.YA_ENVIADO, "info")]
    assert una_vez.YA_NO_TIENE not in pierde.content.decode()
    # Control: el mismo envío con un formulario abierto de nuevo sí se rechaza por la casilla.
    otro = datos | {"token": recibir.abrir()["token"], "foto": recibir.foto()}
    rechazo = clientes[1].post(recibir.url, otro).content.decode()
    assert una_vez.YA_NO_TIENE in texto(una_vez.por_insumo._insumos(rechazo)["Cemento gris"])
    assert ca_1.recepciones.count() == 1
