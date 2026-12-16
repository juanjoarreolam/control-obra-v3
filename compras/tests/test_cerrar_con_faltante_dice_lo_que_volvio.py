"""Cerrar con faltante dice cuánto volvió a quedar por pedir y cuánto del faltante era excedente
del pedido (spec #92, ticket #97), con el escritor común (`compras.lo_que_volvio`). Lo que el
mensaje dice que volvió es justo lo que sube en la pantalla del pedido con esta operación.

Con los datos de `test_excedente_al_recibir_y_regresar`: el cemento en TON, A (R-1, Muros E1)
con 3 por pedir y B (R-2, Muros E2) con 1, cotizado por Cemex a $195 la TON."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa, cotizaciones, lo_que_volvio, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests import test_directo_al_frente_por_insumo as directo
from compras.tests import test_excedente_al_recibir_y_regresar as base
from compras.tests.utiles import cemento_en_a_y_b, kilo_del_cemento, requisitar
from tests.elementos import elemento, mensajes_con_su_nivel, texto

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso, almacenista = base.g, base.cemex, base.robledo, base.caso, base.almacenista


def _cerrar(client, g, pedido) -> str:
    """Compras abre el pedido y lo cierra con faltante desde su emergente; da la página a la que
    llega. Al abrirlo lee los mensajes de antes (el de la recepción): el que queda es el suyo."""
    client.force_login(g.compras)
    assert client.get(reverse("compras:pedido", args=[pedido.pk])).status_code == 200
    respuesta = client.post(
        reverse("compras:cerrar_pedido", args=[pedido.pk]), {"motivo": "Ya no llegó"}, follow=True
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    return respuesta.text


def _mensaje(html: str) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(html)


# Por insumo: lo que volvió y lo que del faltante era excedente del pedido.


def test_llegan_4_2_de_5_vuelven_0_55_y_las_otras_0_25_eran_excedente(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "4.2")
    antes = base._regresados(base._detalle(client, g, pedido, a))

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.55 TON de «Cemento gris»; las otras "
            "0.25 TON del faltante eran excedente del pedido y no vuelven.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("0"), D("0.55")]
    # Lo que dice que volvió es lo que subió en la pantalla del pedido: de nada a 0.55.
    assert antes == []
    assert base._regresados(base._detalle(client, g, pedido, a)) == [
        "0.55 TON volvieron a quedar por pedir."
    ]


def test_llegan_4_9_de_5_lo_que_no_llego_era_excedente_y_nada_volvio(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "4.9")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: lo que no llegó (0.1 TON de «Cemento gris») era excedente del "
            "pedido: dejó de contar en el pedido y nada volvió a quedar por pedir.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("0"), D("0")]
    assert base._regresados(base._detalle(client, g, pedido, a)) == []


def test_sin_excedente_llegan_3_2_de_4_y_vuelven_0_8(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    a, b = caso
    pedido = base._pedido(g, cemex, robledo, {a: ("3", "0"), b: ("1", "0")})
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "3.2")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        ("Pedido cerrado: volvieron a quedar por pedir 0.8 TON de «Cemento gris».", "success")
    ]
    assert base._por_pedir(a, b) == [D("0"), D("0.8")]


def test_el_ejemplo_de_la_spec_78_lo_que_no_llego_era_excedente_y_nada_volvio(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """2.5 TON requisitadas, 2.703 pedidas (0.203 de excedente), 2.6 recibidas: dejan de contar
    0.103 y no vuelve nada. Antes decía que lo que no llegó volvió a quedar por pedir."""
    a, _ = cemento_en_a_y_b(g, cemex, "2.5", None)
    pedido = base._pedido(g, cemex, robledo, {a: ("2.703", "0.203")})
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "2.6")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: lo que no llegó (0.103 TON de «Cemento gris») era excedente del "
            "pedido: dejó de contar en el pedido y nada volvió a quedar por pedir.",
            "success",
        )
    ]
    assert base._por_pedir(a) == [D("0")]


def test_en_kilos_vuelven_5_kilo_y_las_otras_10_eran_excedente(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """10 bultos requisitados, pedidos 510 kilos de 0.02 bulto (10 de excedente); llegan 495. El
    mensaje va en la unidad del pedido: 5 kilo, no 0.1 bulto."""
    kilo = kilo_del_cemento(g)
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("4.10"), kilo)])
    cemento = base._renglon(g, 1)
    pedido = base._pedido(g, cemex, robledo, {cemento: ("510", "10")})
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "495")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 5 kilo de «Cemento gris»; las otras 10 "
            "kilo del faltante eran excedente del pedido y no vuelven.",
            "success",
        )
    ]
    assert base._por_pedir(cemento) == [D("0.1")]


def test_guantes_de_la_bolsa_vuelven_0_5_y_la_otra_1_par_era_excedente(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """2 par por pedir, pedidos 3 (1 de excedente), llegan 1.5: la parte de exactamente 1 va en
    singular."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    pedido = base._pedido(g, cemex, robledo, {guantes: ("3", "1")})
    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {"Guantes de carnaza": "1.5"})

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.5 par de «Guantes de carnaza»; la "
            "otra 1 par del faltante era excedente del pedido y no vuelve.",
            "success",
        )
    ]
    assert base._por_pedir(guantes) == [D("0.5")]


# Con un regreso antes, el mensaje dice solo lo de esta operación.


def test_tras_devolver_0_2_de_b_vuelven_0_75_y_solo_0_05_eran_excedente(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    """Llegan 4.2 (A 3.75, B 0.45) y el almacenista devuelve 0.2, todo de B y dentro de su
    excedente: no vuelve nada y del excedente de B quedan 0.05. Al cerrar a B le faltan 0.8:
    vuelven 0.75. Quien leyera lo acumulado del renglón, o el excedente entero, diría otra
    cifra (0.25 de excedente)."""
    a, b = caso
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    recepcion = base._recibir(client, almacenista, pedido, archivos_en_memoria, "4.2")
    base._devolver(client, almacenista, recepcion, "0.2")
    antes = base._regresados(base._detalle(client, g, pedido, a))

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.75 TON de «Cemento gris»; las otras "
            "0.05 TON del faltante eran excedente del pedido y no vuelven.",
            "success",
        )
    ]
    assert base._por_pedir(a, b) == [D("0"), D("0.75")]
    assert antes == []
    assert base._regresados(base._detalle(client, g, pedido, a)) == [
        "0.75 TON volvieron a quedar por pedir."
    ]


# Una parte que con las cifras de la pantalla del pedido se escribiría «0» no se menciona.


@pytest.fixture
def de_4_sobre_2_5_y_1_2(g, cemex, robledo):
    """El pedido de 4 TON sobre 2.5 y 1.2 requisitadas: A 2.7027027027 (excedente 0.2027027027)
    y B 1.2972972973 (excedente 0.0972972973). Da (pedido, A, B)."""
    a, b = cemento_en_a_y_b(g, cemex, "2.5", "1.2")
    pedido = base._pedido(
        g,
        cemex,
        robledo,
        {a: ("2.7027027027", "0.2027027027"), b: ("1.2972972973", "0.0972972973")},
    )
    return pedido, a, b


def test_llegan_3_9027_lo_que_vuelve_se_escribiria_0_y_nada_volvio(
    client, g, almacenista, archivos_en_memoria, de_4_sobre_2_5_y_1_2
):
    """A B le faltan 0.0973 y vuelven 0.0000027027, que se escribiría 0."""
    pedido, _, _ = de_4_sobre_2_5_y_1_2
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "3.9027")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: lo que no llegó (0.0973 TON de «Cemento gris») era excedente del "
            "pedido: dejó de contar en el pedido y nada volvió a quedar por pedir.",
            "success",
        )
    ]


def test_llegan_3_9026_vuelven_0_0001_y_las_otras_0_0973_eran_excedente(
    client, g, almacenista, archivos_en_memoria, de_4_sobre_2_5_y_1_2
):
    """El de al lado: a B le faltan 0.0974 y vuelven 0.0001027027."""
    pedido, _, _ = de_4_sobre_2_5_y_1_2
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "3.9026")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.0001 TON de «Cemento gris»; las otras "
            "0.0973 TON del faltante eran excedente del pedido y no vuelven.",
            "success",
        )
    ]


def test_lo_que_quedaba_del_excedente_se_escribiria_0_y_no_se_menciona(
    client, g, almacenista, archivos_en_memoria, de_4_sobre_2_5_y_1_2
):
    """Llegan 3.5 (A 2.7027027027, B 0.7972972973) y el almacenista devuelve 0.09728, todo de B
    y dentro de su excedente. Al cerrar a B le faltan 0.5: vuelven 0.4999827027 (0.5) y del
    excedente quedaban 0.0000172973, que se escribiría 0."""
    pedido, a, b = de_4_sobre_2_5_y_1_2
    recepcion = base._recibir(client, almacenista, pedido, archivos_en_memoria, "3.5")
    base._devolver(client, almacenista, recepcion, "0.09728")
    antes = base._regresados(base._detalle(client, g, pedido, a))

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        ("Pedido cerrado: volvieron a quedar por pedir 0.5 TON de «Cemento gris».", "success")
    ]
    assert base._por_pedir(a, b) == [D("0"), D("0.4999827027")]
    assert antes == []
    assert base._regresados(base._detalle(client, g, pedido, a)) == [
        "0.5 TON volvieron a quedar por pedir."
    ]


# Con varios insumos: en el orden de la pantalla del pedido, separados por punto y coma.


@pytest.fixture
def cemento_y_arena(g, cemex, robledo):
    """El pedido de 5 TON de cemento (A 3.75, B 1.25) y 2 m3 de arena en R-1 (Muros E1), sin
    excedente, a $380 el m3. Da (pedido, A, B, arena)."""
    a, b = cemento_en_a_y_b(
        g, cemex, con_a=((g.muros(1), "MAT-ARE", "2"),), precios={"MAT-ARE": "380"}
    )
    arena = base.RenglonDeRequisicion.objects.get(partida=g.muros(1), insumo=g.insumo("MAT-ARE"))
    pedido = base._pedido(
        g, cemex, robledo, {a: ("3.75", "0.75"), b: ("1.25", "0.25"), arena: ("2", "0")}
    )
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido, a, b, arena


def _recibir_cemento_y_arena(client, almacenista, pedido, archivos_en_memoria, cemento, arena):
    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {"Cemento gris": cemento, "Arena": arena})


def test_con_cemento_y_arena_la_arena_va_primero_y_cada_uno_con_sus_partes(
    client, g, almacenista, archivos_en_memoria, cemento_y_arena
):
    pedido, a, b, arena = cemento_y_arena
    _recibir_cemento_y_arena(client, almacenista, pedido, archivos_en_memoria, "4.2", "1.5")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.5 m3 de «Arena»; volvieron a quedar "
            "por pedir 0.55 TON de «Cemento gris»; las otras 0.25 TON del faltante eran "
            "excedente del pedido y no vuelven.",
            "success",
        )
    ]
    assert base._por_pedir(a, b, arena) == [D("0"), D("0.55"), D("0.5")]


def test_cruce_la_arena_vuelve_y_el_cemento_solo_excedente_no_vuelve_sin_nada_volvio(
    client, g, almacenista, archivos_en_memoria, cemento_y_arena
):
    pedido, a, b, arena = cemento_y_arena
    _recibir_cemento_y_arena(client, almacenista, pedido, archivos_en_memoria, "4.9", "1.5")

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [
        (
            "Pedido cerrado: volvieron a quedar por pedir 0.5 m3 de «Arena»; lo que no llegó "
            "(0.1 TON de «Cemento gris») era excedente del pedido: dejó de contar en el pedido y "
            "no vuelve.",
            "success",
        )
    ]
    assert base._por_pedir(a, b, arena) == [D("0"), D("0"), D("0.5")]


@pytest.fixture
def cima(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "CIMA")


def _tres_de_muros_e1(g, cima, *, con_guantes: bool = False):
    """R-1 con 4 bulto de cemento, 0.8 m3 de arena y 2 hora de revolvedora en Muros E1, cotizados
    por CIMA; con `con_guantes`, además 2 par de guantes de carnaza de la bolsa. Da los guantes
    (None sin ellos)."""
    requisitar(
        g,
        (g.muros(1), "MAT-CEM", "4"),
        (g.muros(1), "MAT-ARE", "0.8"),
        (g.muros(1), "EQ-REV", "2"),
    )
    precios = [
        Precio(g.insumo("MAT-CEM"), D("195")),
        Precio(g.insumo("MAT-ARE"), D("380")),
        Precio(g.insumo("EQ-REV"), D("150")),
    ]
    guantes = None
    if con_guantes:
        guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
        precios.append(Precio(guantes, D("85")))
    cotizaciones.capturar(g.compras, g.obra, cima, precios)
    return guantes


TRES = (
    "Pedido cerrado: volvieron a quedar por pedir 2 hora de «Revolvedora»; volvieron a quedar por "
    "pedir 0.8 m3 de «Arena»; volvieron a quedar por pedir 3 bulto de «Cemento gris»"
)


def _pedido_a_cima(g, cima, robledo, client, almacenista, archivos_en_memoria):
    """Todo lo cotizado, pedido a CIMA sin excedente; llega 1 bulto de cemento."""
    pedido = pedidos.crear(g.compras, g.obra, cima, robledo, pedidos.propuesta(g.obra, cima))
    assert pedido.estado == EstadoDePedido.EMITIDO
    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "1"})
    return pedido


def test_con_tres_insumos_los_dice_todos_en_el_orden_de_la_pantalla_del_pedido(
    client, g, cima, robledo, almacenista, archivos_en_memoria
):
    _tres_de_muros_e1(g, cima)
    pedido = _pedido_a_cima(g, cima, robledo, client, almacenista, archivos_en_memoria)

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [(f"{TRES}.", "success")]


def test_con_cuatro_insumos_dice_los_tres_primeros_y_1_insumo_mas(
    client, g, cima, robledo, almacenista, archivos_en_memoria
):
    guantes = _tres_de_muros_e1(g, cima, con_guantes=True)
    pedido = _pedido_a_cima(g, cima, robledo, client, almacenista, archivos_en_memoria)

    html = _cerrar(client, g, pedido)

    assert _mensaje(html) == [(f"{TRES}… y 1 insumo más: el detalle está en el pedido.", "success")]
    # El que no dice, la pantalla del pedido sí: los guantes volvieron.
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    detalle = elemento(pantalla, f"[data-detalle-del-insumo=a{guantes.pk}]")
    assert base._regresados(detalle) == ["2 par volvieron a quedar por pedir."]


def test_el_mensaje_de_cuatro_insumos_lee_sus_origenes_juntos_y_no_uno_por_renglon(
    client, g, cima, robledo, almacenista, archivos_en_memoria, django_assert_num_queries
):
    """La operación relee sus renglones de pedido, que llegan al escritor sin su origen ni su
    insumo: los lee en una consulta por tabla (los renglones de requisición, sus insumos y los
    artículos de la bolsa), no en dos por renglón."""
    _tres_de_muros_e1(g, cima, con_guantes=True)
    pedido = _pedido_a_cima(g, cima, robledo, client, almacenista, archivos_en_memoria)
    regresos = recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")
    assert len(regresos) == 4

    with django_assert_num_queries(3):
        mensaje = lo_que_volvio.mensaje(lo_que_volvio.CERRAR, regresos)

    assert mensaje == f"{TRES}… y 1 insumo más: el detalle está en el pedido."


# El pie del emergente «Cerrar con faltante» avisa del excedente antes de cerrar.

PIE = (
    "Lo que no ha llegado deja de contar en el importe del pedido y vuelve a quedar por pedir, "
    "salvo lo que sea excedente del pedido: ese no vuelve."
)


def test_el_pie_del_emergente_dice_que_lo_que_sea_excedente_no_vuelve(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    pedido = base._emitido_de_5(g, cemex, robledo, caso)
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "4.2")
    client.force_login(g.compras)

    html = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    emergente = elemento(html, "#cerrar-pedido")
    assert texto(elemento(emergente, "[data-pie-de-cerrar-con-faltante]")) == PIE
    assert "Lo que no ha llegado vuelve a quedar por pedir" not in html
    # Control: el botón sigue en la pantalla y abre el emergente con su título.
    cabecera = elemento(html, "[data-cabecera-del-pedido]")
    assert 'popovertarget="cerrar-pedido">Cerrar con faltante</button>' in cabecera
    assert texto(elemento(emergente, "#cerrar-pedido-titulo")) == "Cerrar con faltante"
