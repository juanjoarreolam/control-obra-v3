"""Devolver dice, por insumo, lo que volvió a quedar por pedir, lo que cubría el excedente del
pedido y lo que era de más de lo pedido (spec #92, ticket #98), con el escritor común
(`compras.lo_que_volvio`). El mensaje dice solo lo de esta devolución, y lo que dice que volvió
es lo que sube en la pantalla del pedido. El pie de Devolver dice las dos excepciones.

Con los datos de `test_excedente_al_recibir_y_regresar`: el cemento en TON, A (R-1, Muros E1)
con 3 por pedir y B (R-2, Muros E2) con 1, cotizado por Cemex a $195 la TON; el pedido de 5 TON
lleva A 3.75 (0.75 de excedente) y B 1.25 (0.25). Devolver descuenta en orden inverso: primero
de B. Sin TON, el cemento va en bulto, como en el sintético."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import cotizaciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests import test_directo_al_frente_por_insumo as directo
from compras.tests import test_excedente_al_recibir_y_regresar as base
from compras.tests.utiles import (
    cemento_en_a_y_b,
    envio_de_devolver,
    formulario_de_devolver,
    requisitar,
)
from tests.elementos import elementos, mensajes_con_su_nivel, texto

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso, almacenista = base.g, base.cemex, base.robledo, base.caso, base.almacenista

PIE = (
    "Lo devuelto vuelve a quedar por pedir en su requisición y baja el importe del pedido, salvo "
    "dos casos: lo que llegó de más de lo pedido no cambia el pedido, y lo que cubre el excedente "
    "del pedido baja el importe, pero no vuelve a quedar por pedir. Si el pedido ya está "
    "facturado, su saldo por pagar baja cuando llega el egreso del proveedor (su nota de crédito)."
)
PIE_DE_ANTES = "y deja de contar en el pedido: baja su importe y su saldo por pagar."


def _devolver(client, almacenista, recepcion, cantidad: str | dict[str, str]) -> str:
    """El almacenista devuelve `cantidad` de cemento desde Devolver (o, por insumo, lo de
    {descripción: cantidad}); da el mensaje de la recepción a la que llega."""
    cantidades = {"Cemento gris": cantidad} if isinstance(cantidad, str) else cantidad
    client.force_login(almacenista)
    respuesta = client.post(
        reverse("compras:devolver", args=[recepcion.pk]),
        envio_de_devolver(client, recepcion, cantidades, motivo="Sobró"),
        follow=True,
    )
    assert respuesta.redirect_chain == [(reverse("compras:recepcion", args=[recepcion.pk]), 302)], (
        respuesta.text
    )
    ((mensaje, nivel),) = mensajes_con_su_nivel(respuesta.text)
    assert nivel == "success"
    return mensaje


def _total(pedido) -> D:
    pedido.refresh_from_db()
    return pedido.total


# 100 bulto de cemento a $200, sin excedente: $23,200.00 con IVA.


@pytest.fixture
def de_100(g, cemex, robledo):
    """El pedido emitido de 100 bulto de cemento a $200 (A, R-1, Muros E1); da (pedido, A)."""
    a, _ = cemento_en_a_y_b(g, cemex, "100", None, precio="200", en_ton=False)
    pedido = base._pedido(g, cemex, robledo, {a: ("100", "0")})
    assert pedido.estado == EstadoDePedido.EMITIDO
    assert pedido.total == D("23200.00")
    return pedido, a


def test_sin_excedente_llegan_50_y_se_devuelven_10_dice_que_volvieron_10(
    client, de_100, almacenista, archivos_en_memoria
):
    pedido, a = de_100
    recepcion = base._recibir(client, almacenista, pedido, archivos_en_memoria, "50")

    mensaje = _devolver(client, almacenista, recepcion, "10")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 10 bulto de «Cemento gris»."
    )
    assert base._por_pedir(a) == [D("10")]


def test_llegan_110_y_se_devuelven_10_de_mas_no_cambia_el_pedido_y_luego_5_si_vuelven(
    client, de_100, almacenista, archivos_en_memoria
):
    pedido, a = de_100
    recepcion = base._recibir(
        client, almacenista, pedido, archivos_en_memoria, "110", confirma=True
    )

    mensaje = _devolver(client, almacenista, recepcion, "10")

    assert mensaje == (
        "Devolución registrada: las 10 bulto de «Cemento gris» eran de más de lo pedido: el "
        "pedido no cambia y nada volvió a quedar por pedir."
    )
    assert _total(pedido) == D("23200.00")
    assert base._por_pedir(a) == [D("0")]

    # Control: ya sin lo de más, lo devuelto sí vuelve y baja el total (95 × $200 + IVA).
    mensaje = _devolver(client, almacenista, recepcion, "5")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris»."
    )
    assert _total(pedido) == D("22040.00")
    assert base._por_pedir(a) == [D("5")]


def test_llegan_110_y_se_devuelven_15_de_una_vez_vuelven_5_y_las_otras_10_eran_de_mas(
    client, de_100, almacenista, archivos_en_memoria
):
    pedido, a = de_100
    recepcion = base._recibir(
        client, almacenista, pedido, archivos_en_memoria, "110", confirma=True
    )

    mensaje = _devolver(client, almacenista, recepcion, "15")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris»; las otras "
        "10 bulto eran de más de lo pedido y no cambian el pedido."
    )
    assert _total(pedido) == D("22040.00")
    assert base._por_pedir(a) == [D("5")]


def test_llegan_110_y_se_devuelven_4_solo_esas_4_eran_de_mas_y_luego_8_con_las_6_que_quedaban(
    client, de_100, almacenista, archivos_en_memoria
):
    """Lo de más no pasa de lo devuelto: de las 10 que llegaron de más salen 4 y quedan 6."""
    pedido, a = de_100
    recepcion = base._recibir(
        client, almacenista, pedido, archivos_en_memoria, "110", confirma=True
    )

    mensaje = _devolver(client, almacenista, recepcion, "4")

    assert mensaje == (
        "Devolución registrada: las 4 bulto de «Cemento gris» eran de más de lo pedido: el "
        "pedido no cambia y nada volvió a quedar por pedir."
    )
    assert _total(pedido) == D("23200.00")
    assert base._por_pedir(a) == [D("0")]

    # Las 6 de más que quedaban y 2 de lo pedido (98 × $200 + IVA).
    mensaje = _devolver(client, almacenista, recepcion, "8")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 2 bulto de «Cemento gris»; las otras "
        "6 bulto eran de más de lo pedido y no cambian el pedido."
    )
    assert _total(pedido) == D("22736.00")
    assert base._por_pedir(a) == [D("2")]


# El pedido de 5 TON con excedente: A 3.75 (0.75) y B 1.25 (0.25).


@pytest.fixture
def llegan_5(client, g, cemex, robledo, caso, almacenista, archivos_en_memoria):
    """El pedido de 5 TON, recibido entero al almacén; da (pedido, recepción)."""
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    return pedido, base._recibir(client, almacenista, pedido, archivos_en_memoria, "5")


def test_se_devuelven_0_2_que_cubrian_el_excedente_y_nada_vuelve(
    client, caso, almacenista, llegan_5
):
    a, b = caso
    pedido, recepcion = llegan_5

    mensaje = _devolver(client, almacenista, recepcion, "0.2")

    assert mensaje == (
        "Devolución registrada: las 0.2 TON de «Cemento gris» cubrían el excedente del pedido: "
        "dejaron de contar en el pedido y nada volvió a quedar por pedir."
    )
    assert base._por_pedir(a, b) == [D("0"), D("0")]
    assert base._sigue_pedido(pedido, b) == [D("1.05")]


def test_se_devuelven_0_5_vuelven_0_25_y_las_otras_0_25_cubrian_el_excedente(
    client, caso, almacenista, llegan_5
):
    _, b = caso
    _, recepcion = llegan_5

    mensaje = _devolver(client, almacenista, recepcion, "0.5")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 0.25 TON de «Cemento gris»; las otras "
        "0.25 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no vuelven."
    )
    assert base._por_pedir(b) == [D("0.25")]


def test_se_devuelven_1_5_de_los_dos_renglones_y_se_dicen_juntos_en_un_insumo(
    client, caso, almacenista, llegan_5
):
    """B devuelve 1.25 y A 0.25: B regresa 1 y su 0.25 de excedente; A, su 0.25 de excedente."""
    a, b = caso
    _, recepcion = llegan_5

    mensaje = _devolver(client, almacenista, recepcion, "1.5")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 1 TON de «Cemento gris»; las otras "
        "0.5 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no vuelven."
    )
    assert base._por_pedir(a, b) == [D("0"), D("1")]


@pytest.fixture
def llegan_5_2(client, g, cemex, robledo, caso, almacenista, archivos_en_memoria):
    """El pedido de 5 TON con 5.2 recibidas: B con 1.45, 0.2 de más; da (pedido, recepción)."""
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    recepcion = base._recibir(
        client, almacenista, pedido, archivos_en_memoria, "5.2", confirma=True
    )
    assert base._acreditado(recepcion, *caso) == [(D("3.75"), False), (D("1.45"), False)]
    return pedido, recepcion


def test_se_devuelven_0_4_con_0_2_de_mas_cubren_el_excedente_y_lo_de_mas_y_nada_vuelve(
    client, caso, almacenista, llegan_5_2
):
    _, b = caso
    pedido, recepcion = llegan_5_2

    mensaje = _devolver(client, almacenista, recepcion, "0.4")

    assert mensaje == (
        "Devolución registrada: las 0.2 TON de «Cemento gris» cubrían el excedente del pedido: "
        "dejaron de contar en el pedido; las otras 0.2 TON eran de más de lo pedido y no cambian "
        "el pedido. Nada volvió a quedar por pedir."
    )
    assert base._por_pedir(b) == [D("0")]
    assert base._sigue_pedido(pedido, b) == [D("1.05")]


def test_se_devuelven_0_7_con_0_2_de_mas_y_dice_las_tres_partes(
    client, caso, almacenista, llegan_5_2
):
    _, b = caso
    pedido, recepcion = llegan_5_2

    mensaje = _devolver(client, almacenista, recepcion, "0.7")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 0.25 TON de «Cemento gris»; las otras "
        "0.25 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no vuelven; "
        "las otras 0.2 TON eran de más de lo pedido y no cambian el pedido."
    )
    assert base._por_pedir(b) == [D("0.25")]
    assert base._sigue_pedido(pedido, b) == [D("0.75")]


def test_en_tercios_se_devuelve_1_y_luego_0_5_y_cada_mensaje_dice_lo_suyo(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """10 bulto requisitados en Muros E1, pedidos en tercios de 0.3333333333 bulto: 30.5 tercio,
    0.5 de excedente."""
    tercio = unidades.definir(g.compras, g.insumo("MAT-CEM"), "tercio", D("0.3333333333"))
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("65"), tercio)])
    cemento = base._renglon(g, 1)
    pedido = base._pedido(g, cemex, robledo, {cemento: ("30.5", "0.5")})
    recepcion = base._recibir(client, almacenista, pedido, archivos_en_memoria, "30.5")

    primero = _devolver(client, almacenista, recepcion, "1")
    segundo = _devolver(client, almacenista, recepcion, "0.5")

    assert primero == (
        "Devolución registrada: volvieron a quedar por pedir 0.5 tercio de «Cemento gris»; las "
        "otras 0.5 tercio cubrían el excedente del pedido: dejaron de contar en el pedido y no "
        "vuelven."
    )
    assert segundo == (
        "Devolución registrada: volvieron a quedar por pedir 0.5 tercio de «Cemento gris»."
    )
    assert base._por_pedir(cemento) == [D("0.3333333333")]


# El mensaje dice solo lo de esta devolución, y lo que dice que volvió es lo que sube en la
# pantalla del pedido.


def test_se_devuelven_0_2_y_luego_0_3_y_el_segundo_dice_solo_su_excedente_de_0_05(
    client, g, caso, almacenista, llegan_5
):
    a, _ = caso
    pedido, recepcion = llegan_5

    primero = _devolver(client, almacenista, recepcion, "0.2")
    antes = base._regresados(base._detalle(client, g, pedido, a))
    segundo = _devolver(client, almacenista, recepcion, "0.3")

    assert primero == (
        "Devolución registrada: las 0.2 TON de «Cemento gris» cubrían el excedente del pedido: "
        "dejaron de contar en el pedido y nada volvió a quedar por pedir."
    )
    # No 0.25 de excedente: eso es lo acumulado de las dos devoluciones.
    assert segundo == (
        "Devolución registrada: volvieron a quedar por pedir 0.25 TON de «Cemento gris»; las otras "
        "0.05 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no vuelven."
    )
    assert antes == []
    assert base._regresados(base._detalle(client, g, pedido, a)) == [
        "0.25 TON volvieron a quedar por pedir."
    ]


# El pie de Devolver, con la tabla y en «nada por devolver».


# Dos insumos: el que no tiene lo que vuelve, al lado de otro.


@pytest.fixture
def cemento_y_arena(g, cemex, robledo):
    """El pedido de 5 TON de cemento (A 3.75 con 0.75 de excedente, B 1.25 con 0.25) y 2 m3 de
    arena en R-1 (Muros E1), sin excedente, a $380 el m3. Da (pedido, A, B, arena)."""
    a, b = cemento_en_a_y_b(
        g, cemex, con_a=((g.muros(1), "MAT-ARE", "2"),), precios={"MAT-ARE": "380"}
    )
    arena = base.RenglonDeRequisicion.objects.get(partida=g.muros(1), insumo=g.insumo("MAT-ARE"))
    pedido = base._pedido(
        g, cemex, robledo, {a: ("3.75", "0.75"), b: ("1.25", "0.25"), arena: ("2", "0")}
    )
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido, a, b, arena


def _recibidos(client, almacenista, pedido, archivos_en_memoria, cemento, arena, *, confirma=()):
    """Recibe ese `cemento` y esa `arena`; de los insumos de `confirma`, más de lo que falta."""
    client.force_login(almacenista)
    llegan = {"Cemento gris": cemento, "Arena": arena}
    return directo._recibir(client, pedido, archivos_en_memoria, llegan, confirma=confirma)


def test_la_arena_vuelve_y_el_cemento_que_solo_cubria_el_excedente_dice_que_no_vuelve(
    client, almacenista, archivos_en_memoria, cemento_y_arena
):
    pedido, a, b, arena = cemento_y_arena
    recepcion = _recibidos(client, almacenista, pedido, archivos_en_memoria, "5", "2")

    mensaje = _devolver(client, almacenista, recepcion, {"Cemento gris": "0.2", "Arena": "0.5"})

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 0.5 m3 de «Arena»; las 0.2 TON de "
        "«Cemento gris» cubrían el excedente del pedido: dejaron de contar en el pedido y no "
        "vuelven."
    )
    assert base._por_pedir(a, b, arena) == [D("0"), D("0"), D("0.5")]


def test_la_arena_vuelve_y_el_cemento_que_solo_era_de_mas_dice_que_no_cambia_el_pedido(
    client, almacenista, archivos_en_memoria, cemento_y_arena
):
    """Llegan 5.2 TON de cemento: B con 1.45, 0.2 de más."""
    pedido, a, b, arena = cemento_y_arena
    recepcion = _recibidos(
        client, almacenista, pedido, archivos_en_memoria, "5.2", "2", confirma=["Cemento gris"]
    )

    mensaje = _devolver(client, almacenista, recepcion, {"Cemento gris": "0.2", "Arena": "0.5"})

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 0.5 m3 de «Arena»; las 0.2 TON de "
        "«Cemento gris» eran de más de lo pedido y no cambian el pedido."
    )
    assert base._por_pedir(a, b, arena) == [D("0"), D("0"), D("0.5")]
    assert base._sigue_pedido(pedido, b) == [D("1.25")]


def test_la_arena_y_el_cemento_que_solo_eran_de_mas_dicen_una_vez_aparte_que_nada_volvio(
    client, almacenista, archivos_en_memoria, cemento_y_arena
):
    """Llegan 5.2 TON de cemento (0.2 de más) y 3 m3 de arena (1 de más)."""
    pedido, a, b, arena = cemento_y_arena
    total = _total(pedido)
    recepcion = _recibidos(
        client,
        almacenista,
        pedido,
        archivos_en_memoria,
        "5.2",
        "3",
        confirma=["Cemento gris", "Arena"],
    )

    mensaje = _devolver(client, almacenista, recepcion, {"Cemento gris": "0.2", "Arena": "1"})

    assert mensaje == (
        "Devolución registrada: la 1 m3 de «Arena» era de más de lo pedido y no cambia el pedido; "
        "las 0.2 TON de «Cemento gris» eran de más de lo pedido y no cambian el pedido. Nada "
        "volvió a quedar por pedir."
    )
    assert base._por_pedir(a, b, arena) == [D("0"), D("0"), D("0")]
    assert _total(pedido) == total


def _pies(html: str) -> list[str]:
    return [texto(pie) for pie in elementos(html, "[data-pie-de-devolver]")]


def test_el_pie_de_devolver_con_algo_por_devolver_dice_las_dos_excepciones(
    client, almacenista, llegan_5
):
    _, recepcion = llegan_5
    client.force_login(almacenista)

    pantalla, _ = formulario_de_devolver(client, recepcion)

    assert _pies(pantalla) == [PIE]
    assert PIE_DE_ANTES not in pantalla
    # Control: es la pantalla con la tabla, con su botón.
    assert "Registrar devolución" in texto(elementos(pantalla, "[data-enviar-una-vez]")[0])


def test_el_pie_de_devolver_sin_nada_por_devolver_dice_las_dos_excepciones(
    client, almacenista, llegan_5
):
    _, recepcion = llegan_5
    _devolver(client, almacenista, recepcion, "5")
    client.force_login(almacenista)

    pantalla = client.get(reverse("compras:devolver", args=[recepcion.pk])).text

    assert elementos(pantalla, "[data-nada-por-devolver]")
    assert _pies(pantalla) == [PIE]
    assert PIE_DE_ANTES not in pantalla
