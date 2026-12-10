"""Dos devoluciones a la vez del mismo insumo de una recepción (spec #667, ticket #675; ADR 0010):
Devolver reparte lo escrito en orden inverso sobre lo que queda por devolver de cada renglón, así
que bloquea el pedido antes de leerlo. La segunda espera a la primera y reparte sobre lo que esta
deja. Si las dos son el mismo formulario (spec #765, ticket #772; spec #61, ticket #66), la
segunda espera y, con el pedido bloqueado, encuentra su token en el registro común de formularios
ya enviados: no registra otra y ve el mensaje informativo.

La primera se detiene ya adentro de la unidad de trabajo del almacén (con sus candados tomados y
sin haber escrito nada) mientras la segunda corre en otro hilo con su propia conexión.

Caso base: llegan al almacén los 15 bultos de cemento, R-1 E1 (4), R-1 E2 (6) y R-2 E3 (5).
"""

import pytest
from django.test import Client
from django.urls import reverse

from almacen import libro
from compras.tests import test_recepcion_y_devolucion_por_insumo as por_insumo
from compras.tests.utiles import envio_de_devolver
from tests import hilos
from tests.elementos import mensajes_con_su_nivel

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_recepcion_y_devolucion_por_insumo`: Arboleda, su almacenista y la
# recepción del caso base (el cemento al almacén y la arena directo al frente).
g, almacenista, recepcion = por_insumo.g, por_insumo.almacenista, por_insumo.recepcion


def _clientes(almacenista) -> list[Client]:
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(almacenista)
    return clientes


def _abierto(cliente, recepcion) -> dict[str, str]:
    """Lo que manda un Devolver recién abierto con 5 bultos de cemento, con su token."""
    return envio_de_devolver(cliente, recepcion, {"Cemento gris": "5"}, motivo="Bultos rotos")


def test_la_segunda_devolucion_a_la_vez_reparte_sobre_lo_que_deja_la_primera(
    monkeypatch, g, almacenista, recepcion
):
    clientes = _clientes(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    # Dos formularios abiertos, uno en cada cliente.
    envios = [_abierto(cliente, recepcion) for cliente in clientes]
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(
        detenida,
        lambda: clientes[0].post(url, envios[0]),
        lambda: clientes[1].post(url, envios[1]),
    )

    assert primera.resultado().status_code == 302
    assert segunda.resultado().status_code == 302
    # La primera devuelve los 5 del E3; la segunda, 5 del E2.
    assert por_insumo._por_pedir_del_cemento(g) == {"E1": 0, "E2": 5, "E3": 5}
    assert recepcion.devoluciones.count() == 2


def test_el_mismo_formulario_desde_dos_clientes_a_la_vez_registra_una_sola_devolucion(
    monkeypatch, g, almacenista, recepcion
):
    clientes = _clientes(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    envio = _abierto(clientes[0], recepcion)
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(
        detenida,
        lambda: clientes[0].post(url, envio),
        lambda: clientes[1].post(url, envio),
    )

    detalle = reverse("compras:recepcion", args=[recepcion.pk])
    for envio_a_la_vez in (primera.resultado(), segunda.resultado()):
        assert envio_a_la_vez.status_code == 302
        assert envio_a_la_vez["Location"] == detalle
    assert recepcion.devoluciones.count() == 1
    assert por_insumo._por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 5}
    # El que perdió ve el mensaje informativo; el que registró, su mensaje de éxito.
    assert mensajes_con_su_nivel(clientes[1].get(detalle).content.decode()) == [
        (
            "Ese formulario ya se había enviado: no se registró otra devolución. Para registrar "
            "otra, abre el formulario de nuevo.",
            "info",
        )
    ]
    assert mensajes_con_su_nivel(clientes[0].get(detalle).content.decode()) == [
        ("Devolución registrada: lo devuelto volvió a quedar por pedir.", "success")
    ]
