"""La tabla de recibir un pedido y la de devolver al proveedor, en Chromium (fixture `navegador`):
es tabla densa donde cabe y se apila, como en el celular, donde su caja mide menos de 40rem
(spec #403, historias 41 y 42; `DESIGN.md`, «Tabla de captura»). Recibir lleva el lado de la hoja
a la derecha desde 64rem: a 1440 y a 1280 px es tabla, con el «Máx» junto a su campo y la
casilla «Llegó directo al frente» enteros; a 1024 px no cabe, y se apila.

El pedido a Cemex lleva dos renglones requisitados para los muros del edificio 1: 10 bultos de
cemento (MAT-CEM, pedidos en «kilogramo», una unidad de nombre largo que ensancha la columna de
lo pedido) y 0.8 m3 de arena (MAT-ARE)."""

import pytest
from django.urls import reverse

import archivos
from compras import empresas, proveedores, recepciones
from compras.tests.utiles import arboleda, pedido_de_cemento_en_kilos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.navegador import (
    CELULAR,
    ESCRITORIO,
    ESCRITORIO_CHICO,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    en_un_renglon,
    se_desborda,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

FOTO = b"\xff\xd8\xff remision 9"
# La ventana más angosta en que la tabla es densa: su caja mide por dentro 40rem (640 px), su
# corte, más su borde de 1 px y el relleno del panel, 1rem a cada lado entre 40 y 48rem.
CAJA_DE_40REM = 674


@pytest.fixture
def pedido():
    """El pedido de dos renglones y el almacenista de su obra."""
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, unidad="kilogramo", m3_de_arena="0.8")
    return pedido, almacenista


@pytest.fixture
def recibir(pedido):
    """El almacenista, la ruta de recibir el pedido y lo que trae cada renglón."""
    pedido, almacenista = pedido
    esperados = sorted(
        (r.descripcion, f"Llegó directo al frente · {r.renglon_de_requisicion.cargado_a}")
        for r in pedido.renglones.all()
    )
    return almacenista, reverse("compras:recibir", args=[pedido.pk]), esperados


@pytest.fixture
def devolver(pedido, archivos_en_memoria):
    """El almacenista y la ruta de devolver lo recibido del pedido, completo."""
    pedido, almacenista = pedido
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {r: r.comprometida for r in pedido.renglones.all()},
        ficha_de_la_foto=subida.ficha,
    )
    return almacenista, reverse("compras:devolver", args=[recepcion.pk])


def _renglones_de_recibir(navegador, recibir, ancho):
    """La tabla de recibir abierta a `ancho` y sus renglones, tras revisar (control) que trae los
    dos del pedido, cada uno con su casilla «Llegó directo al frente · partida · lote»."""
    almacenista, ruta, esperados = recibir
    pagina = abrir(navegador, almacenista, ruta, ancho)
    tabla = pagina.locator("[data-insumos-por-recibir]")
    renglones = tabla.locator("[data-captura]")
    insumos = renglones.locator("[data-insumo]").all_text_contents()
    casillas = renglones.locator("[data-directo-al-frente]").all_text_contents()
    assert len(esperados) == 2
    casillas = [" ".join(c.split()) for c in casillas]
    assert sorted(zip(insumos, casillas, strict=True)) == esperados
    return tabla, renglones.all()


def _campo_y_maximo(renglon):
    return renglon.locator("input[type=number], [data-maximo]")


def _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon) -> None:
    maximo = renglon.locator("[data-maximo]")
    assert maximo.is_visible()
    assert en_un_renglon(_campo_y_maximo(renglon))
    assert dentro_de(maximo, tabla)
    assert dentro_de(renglon.locator("input[type=number]"), tabla)


def _la_casilla_va_debajo_del_maximo_y_cabe(tabla, renglon) -> None:
    casilla = renglon.locator("[data-directo-al-frente]")
    assert dentro_de(casilla, tabla)
    maximo = renglon.locator("[data-maximo]").bounding_box()
    assert casilla.bounding_box()["y"] >= maximo["y"] + maximo["height"]


@pytest.mark.parametrize("ancho", [ESCRITORIO, LAPTOP])
def test_junto_al_lado_de_la_hoja_la_tabla_de_recibir_es_tabla_donde_cabe_con_max_y_casilla(
    navegador, recibir, ancho
):
    tabla, renglones = _renglones_de_recibir(navegador, recibir, ancho)

    assert not se_desborda(tabla)
    for renglon in renglones:
        # Tabla densa: el insumo, lo pedido, lo recibido y el campo, en un renglón.
        assert en_un_renglon(renglon.locator("td"))
        _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon)
        _la_casilla_va_debajo_del_maximo_y_cabe(tabla, renglon)


def test_junto_al_lado_de_la_hoja_donde_no_cabe_la_tabla_de_recibir_se_apila(navegador, recibir):
    tabla, renglones = _renglones_de_recibir(navegador, recibir, ESCRITORIO_CHICO)

    assert not se_desborda(tabla)
    for renglon in renglones:
        # Apilada: arriba el insumo con lo pedido; debajo lo recibido, y debajo el campo.
        insumo, pedido, recibido, captura = (c.bounding_box() for c in renglon.locator("td").all())
        assert insumo["y"] <= pedido["y"] < insumo["y"] + insumo["height"]
        assert recibido["y"] >= insumo["y"] + insumo["height"]
        assert captura["y"] >= recibido["y"] + recibido["height"]
        # De orilla a orilla del renglón, sin el relleno de las orillas de la tabla densa.
        nombre = renglon.locator("[data-insumo]").bounding_box()
        campo = renglon.locator("input[type=number]").bounding_box()
        casilla = renglon.locator("[data-directo-al-frente]").bounding_box()
        assert nombre["x"] == campo["x"] == casilla["x"]
        assert casilla["x"] + casilla["width"] == pedido["x"] + pedido["width"]
        _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon)
        _la_casilla_va_debajo_del_maximo_y_cabe(tabla, renglon)


def test_la_tabla_de_recibir_mas_angosta_cabe_con_max_y_casilla(navegador, recibir):
    """Sin el lado de la hoja a la derecha (va arriba), en la ventana donde la caja de la tabla
    mide justo 40rem: la tabla densa más angosta. Sus anchos mínimos y el del campo caben."""
    tabla, renglones = _renglones_de_recibir(navegador, recibir, CAJA_DE_40REM)

    assert tabla.evaluate("e => e.clientWidth") == 640
    assert not se_desborda(tabla)
    for renglon in renglones:
        assert en_un_renglon(renglon.locator("td"))
        _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon)
        _la_casilla_va_debajo_del_maximo_y_cabe(tabla, renglon)


def _renglones_de_devolver(navegador, devolver, ancho):
    """La página y la tabla de devolver abiertas a `ancho` y sus renglones, tras revisar
    (control) que trae los dos de la recepción."""
    almacenista, ruta = devolver
    pagina = abrir(navegador, almacenista, ruta, ancho)
    tabla = pagina.locator("[data-insumos-por-devolver]")
    renglones = tabla.locator("[data-captura]")
    assert sorted(renglones.locator("[data-insumo]").all_text_contents()) == [
        "Arena",
        "Cemento gris",
    ]
    return pagina, tabla, renglones.all()


def test_la_tabla_de_devolver_es_tabla_en_el_escritorio_con_el_max_junto_a_su_campo(
    navegador, devolver
):
    _, tabla, renglones = _renglones_de_devolver(navegador, devolver, ESCRITORIO_CHICO)

    assert not se_desborda(tabla)
    for renglon in renglones:
        assert en_un_renglon(renglon.locator("td"))
        _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon)


def test_en_el_celular_la_tabla_de_devolver_se_apila_y_no_ensancha_la_pagina(navegador, devolver):
    pagina, tabla, renglones = _renglones_de_devolver(navegador, devolver, CELULAR)

    assert ancho_de_la_pagina(pagina) <= CELULAR
    for renglon in renglones:
        insumo, _, captura = (c.bounding_box() for c in renglon.locator("td").all())
        assert captura["y"] >= insumo["y"] + insumo["height"]
        _el_maximo_va_junto_a_su_campo_y_cabe(tabla, renglon)
        assert captura["width"] > CELULAR * 0.8  # la celda del campo, a todo el ancho
