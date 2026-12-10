"""Dos recepciones a la vez del mismo pedido (spec #667, ticket #673; ADR 0010): Recibir reparte
la cantidad de cada insumo sobre lo que le falta, así que bloquea el pedido antes de leerlo. La
segunda espera a la primera y reparte sobre lo que esta deja.

Son dos formularios distintos: cada envío sale de su propia apertura de Recibir, con su token y su
foto. Con un solo token, el segundo sería el doble envío del primero
(`test_recibir_una_vez_a_la_vez`).

La primera se detiene ya adentro de la unidad de trabajo del almacén (con sus candados tomados y
sin haber escrito nada) mientras la segunda corre en otro hilo con su propia conexión.

Caso base (`cemento_en_tres_lotes`): el orden del reparto del cemento es R-1 E1 (4), R-1 E2 (6),
R-2 E3 (5).
"""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from almacen import libro
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests import test_recibir_por_insumo as por_insumo
from tests import hilos
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_recibir_por_insumo`: Arboleda, su almacenista y el pedido a Cemex del caso
# base (15 bultos de cemento y 0.8 m3 de arena).
g, almacenista, pedido = por_insumo.g, por_insumo.almacenista, por_insumo.pedido


def test_la_segunda_recepcion_a_la_vez_reparte_sobre_lo_que_deja_la_primera(
    monkeypatch, g, almacenista, pedido, archivos_en_memoria
):
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(almacenista)
    insumos = por_insumo._insumos(por_insumo._pantalla(clientes[0], pedido))
    campo = por_insumo._campo(insumos["Cemento gris"])
    url = reverse("compras:recibir", args=[pedido.pk])
    envios = [
        envio_al_abrir(cliente, url)
        | {campo: "7", "foto": base._subir_foto(cliente, pedido, archivos_en_memoria)}
        for cliente in clientes
    ]
    assert envios[0]["token"] != envios[1]["token"]
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(
        detenida,
        lambda: clientes[0].post(url, envios[0]),
        lambda: clientes[1].post(url, envios[1]),
    )

    assert primera.resultado().status_code == 302
    assert segunda.resultado().status_code == 302
    assert pedido.recepciones.count() == 2
    assert por_insumo._recibido_del_cemento(g, pedido) == {1: D("4"), 2: D("6"), 3: D("4")}
