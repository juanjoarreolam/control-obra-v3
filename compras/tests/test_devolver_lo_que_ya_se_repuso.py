"""Devolver lo malo que el proveedor ya repuso: lo que llegó de más se cuenta por insumo del pedido
(ADR 0027), no renglón por renglón, así que da igual en qué lote se acreditó la reposición ni desde
qué recepción se devuelve.

El caso: 20 bulto de cemento a $200 ($4,640.00 con IVA) en un pedido a Cemex: **A** (R-1, Muros E1)
12 y **B** (R-2, Muros E2) 8. Llegan 12, que se acreditan a A, y 2 salen malos; luego llegan 10,
los 8 que faltaban y 2 de reposición, que se acreditan a B."""

import dataclasses
from decimal import Decimal as D

import pytest

import archivos
from almacen import libro
from compras import devoluciones, pedidos, recepciones
from compras.models import EstadoDePedido, RenglonDeRequisicion
from compras.tests import test_devolver_dice_lo_que_volvio as dice
from compras.tests import test_directo_al_frente_por_insumo as directo
from compras.tests import test_excedente_al_recibir_y_regresar as base
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import cemento_en_a_y_b, cemento_en_tres_lotes
from config import pendientes
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

g, cemex, robledo, almacenista = base.g, base.cemex, base.robledo, base.almacenista

ERAN_DE_MAS = (
    "Devolución registrada: las 2 bulto de «Cemento gris» eran de más de lo pedido: el pedido no "
    "cambia y nada volvió a quedar por pedir."
)


@pytest.fixture
def pedido_de_20(g, cemex, robledo):
    """Da (pedido, A, B)."""
    a, b = cemento_en_a_y_b(g, cemex, "12", "8", precio="200", en_ton=False)
    pedido = base._pedido(g, cemex, robledo, {a: ("12", "0"), b: ("8", "0")})
    assert pedido.total == D("4640.00")
    return pedido, a, b


@pytest.fixture
def repuesto(client, pedido_de_20, almacenista, archivos_en_memoria):
    """Las dos recepciones del caso; da (la de los 12, la de los 10)."""
    pedido, a, b = pedido_de_20
    primera = base._recibir(client, almacenista, pedido, archivos_en_memoria, "12")
    segunda = base._recibir(client, almacenista, pedido, archivos_en_memoria, "10", confirma=True)
    assert base._acreditado(primera, a, b) == [(D("12"), False), None]
    assert base._acreditado(segunda, a, b) == [None, (D("10"), False)]
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    return primera, segunda


@pytest.mark.parametrize("cual", [0, 1], ids=["la-primera", "la-de-la-reposicion"])
def test_devolver_las_2_malas_no_cambia_el_pedido_desde_ninguna_recepcion(
    client, g, pedido_de_20, repuesto, almacenista, cual
):
    pedido, a, b = pedido_de_20

    mensaje = dice._devolver(client, almacenista, repuesto[cual], "2")

    assert mensaje == ERAN_DE_MAS
    assert dice._total(pedido) == D("4640.00")
    assert base._por_pedir(a, b) == [D("0"), D("0")]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("20")


def test_ya_sin_lo_de_mas_lo_devuelto_de_la_primera_si_vuelve(
    client, pedido_de_20, repuesto, almacenista
):
    pedido, a, b = pedido_de_20
    primera, _ = repuesto
    dice._devolver(client, almacenista, primera, "2")

    mensaje = dice._devolver(client, almacenista, primera, "3")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 3 bulto de «Cemento gris»."
    )
    assert dice._total(pedido) == D("3944.00")  # 17 × $200 + IVA
    assert base._por_pedir(a, b) == [D("3"), D("0")]


def test_de_5_devueltas_de_una_vez_2_eran_de_mas_y_vuelven_3(
    client, pedido_de_20, repuesto, almacenista
):
    pedido, a, b = pedido_de_20

    mensaje = dice._devolver(client, almacenista, repuesto[0], "5")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 3 bulto de «Cemento gris»; las otras "
        "2 bulto eran de más de lo pedido y no cambian el pedido."
    )
    assert dice._total(pedido) == D("3944.00")
    assert base._por_pedir(a, b) == [D("3"), D("0")]


def test_devolver_luego_entera_la_de_la_reposicion_regresa_lo_que_ya_no_hay_de_cada_lote(
    client, g, pedido_de_20, repuesto, almacenista
):
    """Las 2 de más ya se fueron con la primera: de las 10 de la segunda todas vuelven, las 8 de
    B y las 2 que le faltaban a A."""
    pedido, a, b = pedido_de_20
    primera, segunda = repuesto
    dice._devolver(client, almacenista, primera, "2")

    mensaje = dice._devolver(client, almacenista, segunda, "10")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 10 bulto de «Cemento gris»."
    )
    assert dice._total(pedido) == D("2320.00")  # 10 × $200 + IVA
    assert base._por_pedir(a, b) == [D("2"), D("8")]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("10")


def test_con_lo_de_mas_en_otro_lote_lo_devuelto_vuelve_primero_del_ultimo(
    client, g, cemex, robledo, almacenista, archivos_en_memoria
):
    """Tres lotes: Muros E1 4, E2 6 y E3 5, a $195. Llegan 10 (E1 y E2) y luego 7: los 5 de E3 y 2
    de más. De las 10 de la primera se devuelven 7: 2 eran de más y vuelven 5, que se descuentan en
    el orden inverso (ADR 0027): las 5 de E2 y ninguna de E1."""
    cemento_en_tres_lotes(g, cemex)
    lotes = [base._renglon(g, edificio) for edificio in (1, 2, 3)]
    pedidas = zip(lotes, ("4", "6", "5"), strict=True)
    pedido = base._pedido(g, cemex, robledo, {o: (cantidad, "0") for o, cantidad in pedidas})
    primera = base._recibir(client, almacenista, pedido, archivos_en_memoria, "10")
    segunda = base._recibir(client, almacenista, pedido, archivos_en_memoria, "7", confirma=True)
    assert base._acreditado(primera, *lotes) == [(D("4"), False), (D("6"), False), None]
    assert base._acreditado(segunda, *lotes) == [None, None, (D("7"), False)]

    mensaje = dice._devolver(client, almacenista, primera, "7")

    assert mensaje == (
        "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris»; las otras "
        "2 bulto eran de más de lo pedido y no cambian el pedido."
    )
    assert base._por_pedir(*lotes) == [D("0"), D("5"), D("0")]
    assert base._sigue_pedido(pedido, *lotes) == [D("4"), D("1"), D("5")]


def test_a_otro_precio_es_otro_insumo_del_pedido_y_lo_de_mas_no_se_junta(
    g, cemex, robledo, almacenista, archivos_en_memoria
):
    """B a $190: son dos insumos del pedido, cada uno con su campo en Recibir y en Devolver."""
    a, b = cemento_en_a_y_b(g, cemex, "12", "8", precio="200", en_ton=False)
    renglones = [
        dataclasses.replace(r, precio=D("190")) if r.fila == b else r
        for r in pedidos.propuesta(g.obra, cemex)
    ]
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, renglones)
    de_a, de_b = (pedido.renglones.get(renglon_de_requisicion=o) for o in (a, b))

    def llegan(cantidades):
        foto = b"\xff\xd8\xff remision"
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(foto))
        archivos_en_memoria.subir(subida.url, foto, subida.cabeceras)
        return recepciones.recibir(almacenista, pedido, cantidades, ficha_de_la_foto=subida.ficha)

    primera = llegan({de_a: D("12")})
    llegan({de_b: D("10")})

    devolucion = devoluciones.devolver(
        almacenista, primera, {primera.renglones.get(): D("2")}, motivo="Rotos"
    )

    assert devolucion.de_mas == []
    assert base._por_pedir(a, b) == [D("2"), D("0")]


# Con el pedido todavía emitido: el insumo completo no queda por recibir.


@pytest.fixture
def con_arena_pendiente(client, g, cemex, robledo, almacenista, archivos_en_memoria):
    """El caso con 3 m3 de arena que no han llegado: el pedido sigue emitido. Ya se devolvieron
    las 2 malas desde la primera recepción. Da (pedido, A, B)."""
    a, b = cemento_en_a_y_b(
        g,
        cemex,
        "12",
        "8",
        precio="200",
        en_ton=False,
        con_a=((g.muros(1), "MAT-ARE", "3"),),
        precios={"MAT-ARE": "380"},
    )
    arena = RenglonDeRequisicion.objects.get(insumo=g.insumo("MAT-ARE"))
    pedido = base._pedido(g, cemex, robledo, {a: ("12", "0"), b: ("8", "0"), arena: ("3", "0")})
    primera = base._recibir(client, almacenista, pedido, archivos_en_memoria, "12")
    base._recibir(client, almacenista, pedido, archivos_en_memoria, "10", confirma=True)
    assert dice._devolver(client, almacenista, primera, "2") == ERAN_DE_MAS
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido, a, b


def test_recibir_y_pendientes_solo_esperan_la_arena(client, g, con_arena_pendiente, almacenista):
    pedido, _, _ = con_arena_pendiente
    client.force_login(almacenista)

    insumos = por_insumo._insumos(por_insumo._pantalla(client, pedido))

    assert {
        descripcion: (
            texto(elemento(insumo, "[data-total-recibido]")),
            texto(elemento(insumo, "[data-total-falta]")),
        )
        for descripcion, insumo in insumos.items()
    } == {"Cemento gris": ("20", "0"), "Arena": ("0", "3")}
    assert recepciones.sin_recibir(g.obra) == {g.insumo("MAT-ARE").pk: D("3")}
    (pendiente,) = [p for p in pendientes.de(almacenista) if p.que == "Pedido por recibir"]
    assert pendiente.detalle == "Arena"


def test_al_llegar_la_arena_el_pedido_se_cierra(
    client, con_arena_pendiente, almacenista, archivos_en_memoria
):
    pedido, a, b = con_arena_pendiente
    client.force_login(almacenista)

    directo._recibir(client, pedido, archivos_en_memoria, {"Arena": "3"})

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert base._por_pedir(a, b) == [D("0"), D("0")]


def test_cerrar_con_faltante_regresa_solo_la_arena(g, con_arena_pendiente):
    pedido, a, b = con_arena_pendiente

    regresos = recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no surte")

    assert [(r.renglon.descripcion, r.dejo_de_contar) for r in regresos] == [("Arena", D("3"))]
    assert base._por_pedir(a, b) == [D("0"), D("0")]
    assert dice._total(pedido) == D("4640.00")
