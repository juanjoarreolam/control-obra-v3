"""Recibir, cerrar, cancelar y devolver un pedido con excedente (spec #78, ticket #81). Lo recibido
se acredita en orden, contando el excedente de cada renglón como parte de lo pedido. Lo que vuelve a
quedar por pedir al cancelar, rechazar, cerrar con faltante o devolver nunca pasa de lo requisitado:
de lo que deja de contar en cada renglón de pedido, primero se consume su excedente y después lo
que apartó de su origen (`comprometido.regresar`).

El caso: el cemento en TON, con dos renglones en el pedido de 5 TON a Cemex: **A**, de R-1 (la
requisición más antigua) en Muros E1, con 3 TON por pedir, y **B**, de R-2 en Muros E2, con 1. El
excedente de 1 TON se divide en proporción: A 3.75 (0.75 de excedente) y B 1.25 (0.25). Cemex lo
cotiza a $195 la TON. Muros E1 y Muros E2 están en lotes distintos."""

import dataclasses
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, unidades
from compras import bolsa, cotizaciones, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, EstadoDeRenglon, RenglonDeRequisicion
from compras.tests import test_directo_al_frente_por_insumo as directo
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    MOTIVO_DEL_EXCEDENTE,
    arboleda,
    cemento_en_a_y_b,
    constructora_robledo,
    envio_de_devolver,
    kilo_del_cemento,
    requisitar,
)
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MOTIVO = MOTIVO_DEL_EXCEDENTE


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def caso(g, cemex) -> tuple[RenglonDeRequisicion, RenglonDeRequisicion]:
    """A (R-1, Muros E1) con 3 TON por pedir y B (R-2, Muros E2) con 1; da (A, B)."""
    return cemento_en_a_y_b(g, cemex)


def _renglon(g, edificio: int) -> RenglonDeRequisicion:
    return RenglonDeRequisicion.objects.get(partida=g.muros(edificio), insumo=g.insumo("MAT-CEM"))


def _pedido(g, cemex, robledo, pedidos_de: dict, **opciones):
    """El pedido a Cemex de lo que `pedidos_de` dice de cada origen ({origen: (cantidad,
    excedente)}), con el motivo del excedente donde lo hay; los demás orígenes no van."""
    renglones = [
        dataclasses.replace(
            renglon,
            cantidad=D(cantidad),
            excedente=D(excedente),
            motivo_del_excedente=MOTIVO if D(excedente) else "",
        )
        for renglon in pedidos.propuesta(g.obra, cemex)
        if renglon.fila in pedidos_de
        for cantidad, excedente in [pedidos_de[renglon.fila]]
    ]
    assert len(renglones) == len(pedidos_de)
    return pedidos.crear(g.compras, g.obra, cemex, robledo, renglones, **opciones)


def _de_5(g, cemex, robledo, caso, **opciones):
    """El pedido de 5 TON: A 3.75 y B 1.25, con su parte del excedente y su motivo."""
    a, b = caso
    return _pedido(g, cemex, robledo, {a: ("3.75", "0.75"), b: ("1.25", "0.25")}, **opciones)


def _emitido_de_5(g, cemex, robledo, caso):
    pedido = _de_5(g, cemex, robledo, caso)
    assert pedido.estado == EstadoDePedido.EMITIDO  # bajo el umbral de la obra
    return pedido


def _por_pedir(*origenes) -> list[D]:
    for origen in origenes:
        origen.refresh_from_db()
    return [origen.por_pedir for origen in origenes]


def _sigue_pedido(pedido, *origenes) -> list[D]:
    """Lo que sigue pedido (`comprometida`) del renglón de pedido de cada origen."""
    return [pedido.renglones.get(renglon_de_requisicion=o).comprometida for o in origenes]


def _acreditado(recepcion, *origenes) -> list[tuple[D, bool] | None]:
    """Lo acreditado en la recepción al renglón de pedido de cada origen: (cantidad, si llegó
    directo al frente); None si no recibió nada."""
    por_origen = {
        r.renglon.renglon_de_requisicion_id: (r.cantidad, r.directo_al_frente)
        for r in recepcion.renglones.select_related("renglon")
    }
    return [por_origen.get(o.pk) for o in origenes]


def _recibir(
    client,
    almacenista,
    pedido,
    archivos_en_memoria,
    llegan: str,
    *,
    al_frente=False,
    confirma=False,
):
    """El almacenista recibe `llegan` de cemento en Recibir, por insumo; con `al_frente`, marca
    «Llegó directo al frente», y con `confirma`, la casilla de lo que llegó de más."""
    client.force_login(almacenista)
    return directo._recibir(
        client,
        pedido,
        archivos_en_memoria,
        {"Cemento gris": llegan},
        directo=["Cemento gris"] if al_frente else (),
        confirma=["Cemento gris"] if confirma else (),
    )


# Al cancelar o rechazar, vuelve a quedar por pedir solo lo requisitado.


def test_cancelar_el_pedido_de_5_deja_por_pedir_a_3_y_b_1(g, cemex, robledo, caso):
    a, b = caso
    pedido = _de_5(g, cemex, robledo, caso)

    pedidos.cancelar(g.compras, pedido, "Otro proveedor")

    assert _por_pedir(a, b) == [D("3"), D("1")]  # no 3.75 y 1.25
    assert (a.estado, b.estado) == (EstadoDeRenglon.POR_PEDIR, EstadoDeRenglon.POR_PEDIR)
    assert _sigue_pedido(pedido, a, b) == [D("0"), D("0")]  # el pedido sí deja todo


def test_rechazar_el_pedido_de_5_deja_por_pedir_a_3_y_b_1(g, cemex, robledo, caso):
    a, b = caso
    g.obra.umbral_de_autorizacion = D("1000")  # 5 TON a 195 son 1,131.00 con IVA
    g.obra.save()
    pedido = _de_5(g, cemex, robledo, caso, motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION)
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    assert _por_pedir(a, b) == [D("3"), D("1")]
    assert (a.estado, b.estado) == (EstadoDeRenglon.POR_PEDIR, EstadoDeRenglon.POR_PEDIR)


def test_cancelar_un_pedido_con_excedente_no_regresa_lo_que_otro_pedido_aparto(
    g, cemex, robledo, caso
):
    """Un primer pedido apartó 1 de A; el segundo pide A 2.5 (0.5 de excedente) y B 1.25. Al
    cancelar el segundo, A vuelve a 2 por pedir: el 1 sigue en el primero. Si se regresara todo lo
    del renglón (2.5), A quedaría con 2.5 por pedir."""
    a, b = caso
    _pedido(g, cemex, robledo, {a: ("1", "0")})
    segundo = _pedido(g, cemex, robledo, {a: ("2.5", "0.5"), b: ("1.25", "0.25")})

    pedidos.cancelar(g.compras, segundo, "Otro proveedor")

    assert _por_pedir(a, b) == [D("2"), D("1")]
    assert a.cantidad_pedida == D("1")


# Lo recibido se acredita en orden con el excedente incluido.


def test_llegan_4_2_y_se_acreditan_a_3_75_y_b_0_45(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)

    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "4.2")

    assert _acreditado(recepcion, a, b) == [(D("3.75"), False), (D("0.45"), False)]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("4.2")


def test_llegan_las_5_justo_lo_pedido_y_se_reciben_directo_al_frente(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)

    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "5", al_frente=True)

    assert _acreditado(recepcion, a, b) == [(D("3.75"), True), (D("1.25"), True)]
    assert libro.existencia(g.insumo("MAT-CEM")) == 0
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO


def test_llegan_4_lo_requisitado_con_dos_lotes_por_recibir_y_no_van_directo_al_frente(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    """El control del de arriba: lo que falta es 5, con el excedente, no lo requisitado."""
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    client.force_login(almacenista)

    respuesta = directo._enviar(
        client, pedido, archivos_en_memoria, {"Cemento gris": "4"}, directo=["Cemento gris"]
    )

    assert respuesta.status_code == 200
    cemento = por_insumo._insumos(respuesta.content.decode())["Cemento gris"]
    assert directo.SIN_DUDA_DEL_LOTE in texto(cemento)
    assert not pedido.recepciones.exists()


def test_a_ya_completo_le_queda_solo_b_y_llega_1_directo_al_frente(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    """Llegan 3.75 al almacén (A completo, con su excedente) y luego 1 directo al frente: al
    cemento le queda un solo lote por recibir, B, aunque no llega justo lo que le falta (1.25)."""
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    _recibir(client, almacenista, pedido, archivos_en_memoria, "3.75")

    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "1", al_frente=True)

    assert _acreditado(recepcion, a, b) == [None, (D("1"), True)]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("3.75")


@pytest.mark.parametrize(("llegan", "con_aviso"), [("5", False), ("5.1", True)])
def test_llegan_las_5_sin_aviso_de_mas_de_lo_pedido(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria, llegan, con_aviso
):
    pedido = _emitido_de_5(g, cemex, robledo, caso)

    # Las 5, con su excedente, son lo que falta: solo lo que pasa de ahí se confirma.
    _recibir(client, almacenista, pedido, archivos_en_memoria, llegan, confirma=con_aviso)

    assert bool(por_insumo._avisos_de_mas(g)) is con_aviso


# Al cerrar con faltante, primero se consume el excedente.


@pytest.mark.parametrize(
    ("llegaron", "por_pedir_de_b", "sigue_pedido_de_b"),
    [("4.2", D("0.55"), D("0.45")), ("4.9", D("0"), D("1.15"))],
)
def test_al_cerrar_con_faltante_solo_vuelve_lo_que_no_llega_a_lo_requisitado(
    client,
    g,
    cemex,
    robledo,
    caso,
    almacenista,
    archivos_en_memoria,
    llegaron,
    por_pedir_de_b,
    sigue_pedido_de_b,
):
    """Con 4.2, a B le faltan 0.8: 0.25 eran su excedente y vuelven 0.55 (no 0.8). Con 4.9 le
    faltan 0.1, menos que su excedente: no vuelve nada."""
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    _recibir(client, almacenista, pedido, archivos_en_memoria, llegaron)

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    assert _por_pedir(a, b) == [D("0"), por_pedir_de_b]
    assert _sigue_pedido(pedido, a, b) == [D("3.75"), sigue_pedido_de_b]  # el pedido sí baja


# Al devolver, primero se consume el excedente, en orden inverso.


def _devolver(client, almacenista, recepcion, cantidad: str):
    client.force_login(almacenista)
    respuesta = client.post(
        reverse("compras:devolver", args=[recepcion.pk]),
        envio_de_devolver(client, recepcion, {"Cemento gris": cantidad}, motivo="Sobró"),
    )
    assert respuesta.status_code == 302, respuesta.content.decode()


@pytest.mark.parametrize(
    ("devueltas", "por_pedir_de_a_y_b", "sigue_pedido_de_a_y_b"),
    [
        ("0.5", [D("0"), D("0.25")], [D("3.75"), D("0.75")]),
        ("0.2", [D("0"), D("0")], [D("3.75"), D("1.05")]),
        # B regresa 1 (sus 1.25 menos su excedente) y A, de sus 0.25, nada: aún lleva 3.5 de 3
        # requisitadas. El caso del ticket dice que A regresa 0.25; la spec, que lo que vuelve al
        # origen se topa en lo que el renglón apartó, primero consumiendo su excedente.
        ("1.5", [D("0"), D("1")], [D("3.5"), D("0")]),
    ],
)
def test_al_devolver_solo_vuelve_lo_que_no_llega_a_lo_requisitado(
    client,
    g,
    cemex,
    robledo,
    caso,
    almacenista,
    archivos_en_memoria,
    devueltas,
    por_pedir_de_a_y_b,
    sigue_pedido_de_a_y_b,
):
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "5")

    _devolver(client, almacenista, recepcion, devueltas)

    assert _por_pedir(a, b) == por_pedir_de_a_y_b
    assert _sigue_pedido(pedido, a, b) == sigue_pedido_de_a_y_b


def test_devolver_0_2_y_luego_0_3_deja_lo_mismo_que_0_5_de_una_vez(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria
):
    """La segunda devolución sigue donde quedó la primera: los 0.2 ya consumieron parte del
    excedente de B, así que de los 0.3 vuelven 0.25. Si cada devolución consumiera el excedente
    entero, no volvería nada."""
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "5")
    _devolver(client, almacenista, recepcion, "0.2")

    _devolver(client, almacenista, recepcion, "0.3")

    assert _por_pedir(a, b) == [D("0"), D("0.25")]


def test_el_ejemplo_de_la_spec_2_5_requisitadas_2_703_pedidas_y_2_6_recibidas_no_vuelve_nada(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """Spec #78, «Comprometido»: al cerrar deja de contar 0.103, menos que el excedente de 0.203."""
    a, _ = cemento_en_a_y_b(g, cemex, "2.5", None)
    pedido = _pedido(g, cemex, robledo, {a: ("2.703", "0.203")})
    _recibir(client, almacenista, pedido, archivos_en_memoria, "2.6")

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    assert _sigue_pedido(pedido, a) == [D("2.6")]  # el pedido sí baja
    assert _por_pedir(a) == [D("0")]
    assert a.estado == EstadoDeRenglon.PEDIDO


# En otra unidad de compra y en la bolsa, la misma regla.


def test_en_kilos_al_cerrar_con_faltante_vuelve_lo_que_pasa_del_excedente_en_bultos(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """10 bultos requisitados en Muros E1, pedidos en kilos de 0.02 bulto: 510 kilos, 10 de
    excedente. Llegan 495 y se cierra: faltan 15 kilos, 10 eran el excedente y vuelven 5 kilos,
    0.1 bulto (no 0.3)."""
    kilo = kilo_del_cemento(g)
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("4.10"), kilo)])
    cemento = _renglon(g, 1)
    pedido = _pedido(g, cemex, robledo, {cemento: ("510", "10")})
    assert _por_pedir(cemento) == [D("0")]
    _recibir(client, almacenista, pedido, archivos_en_memoria, "495")

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    assert _por_pedir(cemento) == [D("0.1")]
    assert cemento.estado == EstadoDeRenglon.POR_PEDIR


def test_dos_devoluciones_en_otra_unidad_vuelven_por_acumulados_sobre_lo_ya_vuelto(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """10 bultos requisitados en Muros E1, pedidos en tercios de 0.3333333333 bulto: 30.5 tercios,
    0.5 de excedente. Se devuelve 1 tercio (medio era el excedente: vuelve medio tercio,
    0.1666666667 bulto) y luego otro medio: vuelve por acumulados, lo que va de medio tercio a uno
    entero, 0.3333333333 - 0.1666666667 = 0.1666666666 bulto. Convertido solo, o acumulado sobre
    lo que dejó de contar en el pedido (1 tercio, con el excedente), serían 0.1666666667 y quedaría
    por pedir 0.3333333334."""
    tercio = unidades.definir(g.compras, g.insumo("MAT-CEM"), "tercio", D("0.3333333333"))
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("65"), tercio)])
    cemento = _renglon(g, 1)
    pedido = _pedido(g, cemex, robledo, {cemento: ("30.5", "0.5")})
    assert _por_pedir(cemento) == [D("0")]
    recepcion = _recibir(client, almacenista, pedido, archivos_en_memoria, "30.5")
    _devolver(client, almacenista, recepcion, "1")
    assert _por_pedir(cemento) == [D("0.1666666667")]

    _devolver(client, almacenista, recepcion, "0.5")

    assert _por_pedir(cemento) == [D("0.3333333333")]
    assert _sigue_pedido(pedido, cemento) == [D("29")]


def test_un_articulo_de_la_bolsa_al_cerrar_con_faltante_vuelve_lo_que_pasa_del_excedente(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """Guantes: 2 par por pedir, se piden 3 (1 de excedente). Llegan 1.5 y se cierra: faltan 1.5,
    1 era el excedente y vuelve 0.5 (no 1.5)."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    pedido = _pedido(g, cemex, robledo, {guantes: ("3", "1")})
    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {"Guantes de carnaza": "1.5"})

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    assert _por_pedir(guantes) == [D("0.5")]
    assert guantes.estado == EstadoDeRenglon.POR_PEDIR


# El detalle del pedido dice «volvieron a quedar por pedir» solo de lo que volvió al origen: lo que
# consumió el excedente dejó de contar en el pedido, pero no volvió.


def _detalle(client, g, pedido, origen) -> str:
    """La sección del insumo del pedido en su detalle, por el renglón de requisición `origen`, el
    de menor pk entre los suyos."""
    client.force_login(g.compras)
    html = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    return elemento(html, f"[data-detalle-del-insumo=r{origen.pk}]")


def _linea(detalle: str) -> str:
    return texto(elemento(detalle, "[data-linea-del-pedido]"))


def _regresados(detalle: str) -> list[str]:
    return [texto(e) for e in elementos(detalle, "[data-regresado]")]


def test_cancelado_el_detalle_dice_que_volvieron_4_de_las_5(client, g, cemex, robledo, caso):
    """De las 5 emitidas vuelven 3 a A y 1 a B: lo requisitado. Con `regresada` diría 5, y 3.75
    y 1.25 por lote."""
    a, b = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)

    pedidos.cancelar(g.compras, pedido, "Otro proveedor")

    detalle = _detalle(client, g, pedido, a)
    assert _linea(detalle).startswith(
        "Pedido 0 TON (se emitieron 5; 4 volvieron a quedar por pedir) · "
    )
    assert _regresados(detalle) == [
        "3 TON volvieron a quedar por pedir.",
        "1 TON volvieron a quedar por pedir.",
    ]
    assert _por_pedir(a, b) == [D("3"), D("1")]  # lo que dice la pantalla es lo que volvió


@pytest.mark.parametrize(
    ("llegaron", "linea", "por_lote"),
    [
        # A B le faltan 0.1, menos que su excedente: deja de contar en el pedido y no vuelve nada.
        ("4.9", "Pedido 4.9 TON (se emitieron 5) · recibido 4.9 · ", []),
        # A B le faltan 0.8: 0.25 eran su excedente y vuelven 0.55.
        (
            "4.2",
            "Pedido 4.2 TON (se emitieron 5; 0.55 volvieron a quedar por pedir) · recibido 4.2 · ",
            ["0.55 TON volvieron a quedar por pedir."],
        ),
    ],
)
def test_cerrado_con_faltante_el_detalle_dice_solo_lo_que_volvio(
    client, g, cemex, robledo, caso, almacenista, archivos_en_memoria, llegaron, linea, por_lote
):
    a, _ = caso
    pedido = _emitido_de_5(g, cemex, robledo, caso)
    _recibir(client, almacenista, pedido, archivos_en_memoria, llegaron)

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    detalle = _detalle(client, g, pedido, a)
    assert _linea(detalle).startswith(linea)
    assert _regresados(detalle) == por_lote


def test_un_articulo_de_la_bolsa_cerrado_con_faltante_dice_solo_lo_que_volvio(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """Guantes: 3 par pedidos de 2, llegan 1.5 y se cierra: dejan de contar 1.5 y vuelve 0.5."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    pedido = _pedido(g, cemex, robledo, {guantes: ("3", "1")})
    client.force_login(almacenista)
    directo._recibir(client, pedido, archivos_en_memoria, {"Guantes de carnaza": "1.5"})

    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó")

    client.force_login(g.compras)
    html = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    detalle = elemento(html, f"[data-detalle-del-insumo=a{guantes.pk}]")
    assert _linea(detalle).startswith(
        "Pedido 1.5 par (se emitieron 3; 0.5 volvieron a quedar por pedir) · recibido 1.5 · "
    )
    assert _regresados(detalle) == ["0.5 par volvieron a quedar por pedir."]
