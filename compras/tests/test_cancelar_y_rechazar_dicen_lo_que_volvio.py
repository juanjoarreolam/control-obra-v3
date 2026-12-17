"""Cancelar y Rechazar dicen cuánto volvió a quedar por pedir y cuánto era excedente del pedido
(spec #92, ticket #96), con el escritor común (`compras.lo_que_volvio`). Lo que el mensaje dice
que volvió es lo que sube en la pantalla del pedido.

Con los datos de `test_excedente_al_recibir_y_regresar`: el cemento en TON, A (R-1, Muros E1)
con 3 por pedir y B (R-2, Muros E2) con 1, cotizado por Cemex a $195 la TON."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras.models import EstadoDePedido
from compras.tests import test_excedente_al_recibir_y_regresar as base
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, cemento_en_a_y_b
from tests.elementos import mensajes_con_su_nivel

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso = base.g, base.cemex, base.robledo, base.caso


def _cancelar(client, g, pedido) -> str:
    """Compras lo cancela desde su pantalla; da la página a la que llega."""
    client.force_login(g.compras)
    respuesta = client.post(
        reverse("compras:cancelar_pedido", args=[pedido.pk]),
        {"motivo": "Otro proveedor"},
        follow=True,
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CANCELADO
    return respuesta.text


def _rechazar(client, g, pedido) -> str:
    """Dirección lo rechaza desde su pantalla; da la página a la que llega."""
    client.force_login(g.direccion)
    respuesta = client.post(
        reverse("compras:rechazar_pedido", args=[pedido.pk]), {"motivo": "Muy caro"}, follow=True
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.RECHAZADO
    return respuesta.text


def _por_autorizar(pedido):
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    return pedido


def test_cancelar_el_pedido_de_5_dice_que_volvieron_4_y_la_1_restante_era_excedente(
    client, g, cemex, robledo, caso
):
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    antes = base._regresados(base._detalle(client, g, pedido, a))

    html = _cancelar(client, g, pedido)

    assert mensajes_con_su_nivel(html) == [
        (
            "Pedido cancelado: volvieron a quedar por pedir 4 TON de «Cemento gris»; la 1 TON "
            "restante era excedente del pedido y no vuelve.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("3"), D("1")]
    # Lo que dice que volvió es lo que subió en la pantalla del pedido: 3 + 1 = 4.
    detalle = base._detalle(client, g, pedido, a)
    assert antes == []
    assert base._regresados(detalle) == [
        "3 TON volvieron a quedar por pedir.",
        "1 TON volvieron a quedar por pedir.",
    ]
    assert base._linea(detalle).startswith(
        "Pedido 0 TON (se emitieron 5; 4 volvieron a quedar por pedir) · "
    )


def test_rechazar_el_pedido_de_5_dice_que_volvieron_4_y_la_1_restante_era_excedente(
    client, g, cemex, robledo, caso
):
    """El umbral de Arboleda en $1,000: 5 TON a $195 son $1,131.00 con IVA."""
    a, b = caso
    g.obra.umbral_de_autorizacion = D("1000")
    g.obra.save()
    pedido = _por_autorizar(
        base._de_5(g, cemex, robledo, caso, motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION)
    )

    html = _rechazar(client, g, pedido)

    assert mensajes_con_su_nivel(html) == [
        (
            "Pedido rechazado: volvieron a quedar por pedir 4 TON de «Cemento gris»; la 1 TON "
            "restante era excedente del pedido y no vuelve.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("3"), D("1")]


def test_cancelar_el_segundo_pedido_dice_solo_lo_suyo_y_las_0_75_restantes(
    client, g, cemex, robledo, caso
):
    """Un primer pedido apartó 1 de A; el segundo pide A 2.5 (0.5 de excedente) y B 1.25 (0.25).
    Al cancelar el segundo vuelven 2 a A y 1 a B; nada del primero se regresa."""
    a, b = caso
    primero = base._pedido(g, cemex, robledo, {a: ("1", "0")})
    segundo = base._pedido(g, cemex, robledo, {a: ("2.5", "0.5"), b: ("1.25", "0.25")})

    html = _cancelar(client, g, segundo)

    assert mensajes_con_su_nivel(html) == [
        (
            "Pedido cancelado: volvieron a quedar por pedir 3 TON de «Cemento gris»; las 0.75 TON "
            "restantes eran excedente del pedido y no vuelven.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("2"), D("1")]
    assert base._sigue_pedido(primero, a) == [D("1")]


def test_control_rechazar_sin_excedente_dice_solo_lo_que_volvio(client, g, cemex, robledo):
    """4 TON (A 3, B 1) a $250: $1,160.00 con IVA, sobre el umbral de $1,000."""
    g.obra.umbral_de_autorizacion = D("1000")
    g.obra.save()
    a, b = cemento_en_a_y_b(g, cemex, precio="250")
    pedido = _por_autorizar(
        base._pedido(
            g,
            cemex,
            robledo,
            {a: ("3", "0"), b: ("1", "0")},
            motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
        )
    )

    html = _rechazar(client, g, pedido)

    assert mensajes_con_su_nivel(html) == [
        ("Pedido rechazado: volvieron a quedar por pedir 4 TON de «Cemento gris».", "success")
    ]
    assert base._por_pedir(a, b) == [D("3"), D("1")]
