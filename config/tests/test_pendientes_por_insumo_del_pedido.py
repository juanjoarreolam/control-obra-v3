"""Pendientes cuenta y nombra los insumos del pedido, como Recibir (spec #693, ticket #695).

Caso base (`compras.tests.utiles.cemento_en_tres_lotes`): R-1 pide cemento gris 6 bultos en Muros
E2 y 4 en Muros E1; R-2, cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros E1. Cemex cotiza el
cemento a 195 el bulto y la arena a 380 el m3, al 16 %. El pedido con todo son 2 insumos del
pedido (arena y cemento) y 4 renglones; lleva $3,745.64, y solo el cemento, $3,393.00. El orden
del reparto del cemento es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5).
"""

from decimal import Decimal as D

import pytest

import archivos
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import (
    arboleda,
    cemento_en_tres_lotes,
    con_el_cemento_de_e3_en_kilos,
    requisitar,
)
from compras.tests.utiles import del_cemento as _del_cemento
from compras.tests.utiles import emitido as _emitido
from compras.tests.utiles import propuesta_del_caso_base as _propuesta
from config import pendientes
from config.tests.utiles import MOTIVO_DE_AUTORIZACION
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 1"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def g(admin):
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def recibir(almacenista, archivos_en_memoria):
    """Lo que llega, como lo recibe el almacenista: cada renglón con lo que le acredita el reparto
    en orden, con su foto de la remisión."""

    def con_foto(pedido, cantidades):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        recepciones.recibir(almacenista, pedido, cantidades, ficha_de_la_foto=subida.ficha)

    return con_foto


def _por_autorizar(g, cemex, robledo, renglones):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        renglones,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    return pedido


def _de_la_arena(pedido):
    return pedido.renglones.get(renglon_de_requisicion__insumo__clave="MAT-ARE")


def _el_pendiente(usuario, que):
    (pendiente,) = [p for p in pendientes.de(usuario) if p.que == que]
    return pendiente


def _por_recibir(almacenista):
    p = _el_pendiente(almacenista, "Pedido por recibir")
    return p.cifra, p.unidad, p.medida


def _medidor(almacenista):
    p = _el_pendiente(almacenista, "Pedido por recibir")
    return p.hecho, p.total


def _detalle(usuario, que="Pedido por recibir"):
    return _el_pendiente(usuario, que).detalle


def _con_e3_en_kilos(g, cemex):
    """Solo el cemento del caso base, con el de Muros E3 pedido en kilos (250 kilo; E1 y E2 en
    bultos, 10 bulto), al mismo precio: solo la unidad separa los dos insumos del pedido."""
    return con_el_cemento_de_e3_en_kilos(g, _propuesta(g, cemex, solo_cemento=True))


# Con unidades distintas, «Pedido por recibir» cuenta insumos del pedido.


def test_caso_base_emitido_sin_nada_recibido_son_2_insumos_por_recibir(
    g, cemex, robledo, almacenista
):
    _emitido(g, cemex, robledo, _propuesta(g, cemex))

    assert _por_recibir(almacenista) == (
        "2",
        "insumos por recibir",
        "Recibidos 0 de 2 insumos · faltan 2",
    )
    assert _medidor(almacenista) == (D(0), D(2))


def test_llegan_10_bultos_de_cemento_y_siguen_2_insumos_por_recibir(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))
    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("6")})

    assert _por_recibir(almacenista) == (
        "2",
        "insumos por recibir",
        "Recibidos 0 de 2 insumos · faltan 2",
    )
    assert _medidor(almacenista) == (D(0), D(2))


def test_llegan_tambien_la_arena_y_queda_1_insumo_por_recibir(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))
    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("6")})
    recibir(pedido, {_de_la_arena(pedido): D("0.8")})

    assert _por_recibir(almacenista) == (
        "1",
        "insumo por recibir",
        "Recibido 1 de 2 insumos · falta 1",
    )
    assert _medidor(almacenista) == (D(1), D(2))


def test_el_cemento_en_bultos_y_en_kilos_son_2_insumos_como_los_dos_campos_de_recibir(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _con_e3_en_kilos(g, cemex))
    assert pedido.renglones.count() == 3  # control: hoy serían «3 renglones por recibir»

    assert _por_recibir(almacenista) == (
        "2",
        "insumos por recibir",
        "Recibidos 0 de 2 insumos · faltan 2",
    )

    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("6")})

    assert _por_recibir(almacenista) == (
        "1",
        "insumo por recibir",
        "Recibido 1 de 2 insumos · falta 1",
    )


def test_caso_base_con_2_pares_de_guantes_de_la_bolsa_son_3_insumos_por_recibir(
    g, cemex, robledo, almacenista
):
    cemento_en_tres_lotes(g, cemex)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    propuesta = pedidos.propuesta(g.obra, cemex)
    assert len(propuesta) == 5  # control: el cemento en tres renglones, la arena y los guantes
    _emitido(g, cemex, robledo, propuesta)

    assert _por_recibir(almacenista) == (
        "3",
        "insumos por recibir",
        "Recibidos 0 de 3 insumos · faltan 3",
    )
    assert _detalle(almacenista) == "Arena y 2 más"


# Con una sola unidad, la cifra sigue en esa unidad.


def test_solo_el_cemento_en_tres_lotes_sigue_en_bultos(g, cemex, robledo, almacenista):
    _emitido(g, cemex, robledo, _propuesta(g, cemex, solo_cemento=True))

    assert _por_recibir(almacenista) == (
        "15",
        "bulto por recibir",
        "Recibido 0 de 15 bulto · falta 15",
    )
    assert _medidor(almacenista) == (D(0), D(15))


def test_llegan_7_bultos_y_faltan_8(g, cemex, robledo, almacenista, recibir):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex, solo_cemento=True))
    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("3")})

    assert _por_recibir(almacenista) == (
        "8",
        "bulto por recibir",
        "Recibido 7 de 15 bulto · falta 8",
    )
    assert _medidor(almacenista) == (D(7), D(15))


def test_dos_insumos_en_la_misma_unidad_siguen_en_esa_unidad(g, cemex, robledo, almacenista):
    """El cemento del caso base (15 bulto) y 2 bulto de yeso de la bolsa: dos insumos del pedido,
    una sola unidad. Contar insumos daría «2 insumos por recibir»."""
    cemento_en_tres_lotes(g, cemex)
    yeso = bolsa.pedir(g.residente, g.obra, "Yeso", "bulto", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(yeso, D("90"))])
    propuesta = [r for r in pedidos.propuesta(g.obra, cemex) if r.descripcion != "Arena"]
    assert len(propuesta) == 4  # control: el cemento en tres renglones y el yeso
    _emitido(g, cemex, robledo, propuesta)

    assert _por_recibir(almacenista) == (
        "17",
        "bulto por recibir",
        "Recibido 0 de 17 bulto · falta 17",
    )
    assert _medidor(almacenista) == (D(0), D(17))
    assert _detalle(almacenista) == "Cemento gris y 1 más"


# El detalle nombra cada insumo una vez, en el orden de Recibir.


def test_el_detalle_del_cemento_en_tres_lotes_lo_nombra_una_vez(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex, solo_cemento=True))

    assert _detalle(almacenista) == "Cemento gris"

    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("3")})

    assert _detalle(almacenista) == "Cemento gris"


def test_el_cemento_en_muros_y_cimentacion_del_mismo_lote_se_nombra_una_vez(
    g, cemex, robledo, almacenista
):
    requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.cimentacion(1), "MAT-CEM", "3"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    pedido = _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.renglones.count() == 2  # control: dos renglones del mismo insumo

    assert _detalle(almacenista) == "Cemento gris"


def test_caso_base_nombra_la_arena_primero_y_al_llegar_queda_el_cemento(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))

    assert _detalle(almacenista) == "Arena y 1 más"

    recibir(pedido, {_de_la_arena(pedido): D("0.8")})

    assert _detalle(almacenista) == "Cemento gris"


def test_el_detalle_va_por_clave_aunque_el_pedido_se_capture_al_reves(
    g, cemex, robledo, almacenista
):
    pedido = _emitido(g, cemex, robledo, list(reversed(_propuesta(g, cemex))))
    # Control: los renglones llegan con el cemento primero, al revés de la clave.
    assert pedido.renglones.order_by("pk").first().descripcion == "Cemento gris"

    assert _detalle(almacenista) == "Arena y 1 más"


def test_el_cemento_en_bultos_y_en_kilos_se_nombra_dos_veces_como_en_recibir(
    g, cemex, robledo, almacenista, recibir
):
    pedido = _emitido(g, cemex, robledo, _con_e3_en_kilos(g, cemex))

    assert _detalle(almacenista) == "Cemento gris y 1 más"

    recibir(pedido, {_del_cemento(g, pedido, 1): D("4"), _del_cemento(g, pedido, 2): D("6")})

    assert _detalle(almacenista) == "Cemento gris"


# «Pedido por autorizar» nombra y cuenta insumos del pedido.


def _autoriza_sin_ver_costos(admin, g):
    return con_rol(admin, crear_usuario("autoriza"), g.obra, "pedidos.autorizar")


def _por_autorizar_lee(usuario):
    p = _el_pendiente(usuario, "Pedido por autorizar")
    return p.cifra, p.unidad, p.detalle


def test_caso_base_por_autorizar_direccion_lee_el_total_y_los_insumos(g, cemex, robledo):
    _por_autorizar(g, cemex, robledo, _propuesta(g, cemex))

    assert _por_autorizar_lee(g.direccion) == ("$3,745.64", "", "Arena y 1 más")


def test_caso_base_por_autorizar_sin_ver_costos_son_2_insumos(g, cemex, robledo, admin):
    autoriza = _autoriza_sin_ver_costos(admin, g)
    _por_autorizar(g, cemex, robledo, _propuesta(g, cemex))

    cifra, unidad, detalle = _por_autorizar_lee(autoriza)
    assert (cifra, unidad, detalle) == ("2", "insumos", "Arena y 1 más")
    assert "$" not in cifra
    # Control: dirección sí lee el importe del mismo pedido.
    assert _por_autorizar_lee(g.direccion)[0] == "$3,745.64"


def test_solo_el_cemento_por_autorizar_es_1_insumo(g, cemex, robledo, admin):
    autoriza = _autoriza_sin_ver_costos(admin, g)
    _por_autorizar(g, cemex, robledo, _propuesta(g, cemex, solo_cemento=True))

    cifra, unidad, detalle = _por_autorizar_lee(autoriza)
    assert (cifra, unidad, detalle) == ("1", "insumo", "Cemento gris")
    assert "$" not in cifra
    assert _por_autorizar_lee(g.direccion) == ("$3,393.00", "", "Cemento gris")
