"""La pantalla del pedido por insumo (spec #667, ticket #671, ADR 0027): a la izquierda cada
insumo del pedido con lo pedido, lo recibido y lo devuelto en total; a la derecha, lo mismo por
lote y partida (spec #745), con los folios de sus requisiciones en su encabezado. Dirección, al
autorizar, ve el comparativo una vez por insumo del pedido, en su encabezado.

Caso base (`cemento_en_tres_lotes`): R-1, la más antigua, se capturó con el E2 primero (cemento 6
bultos en Muros E2 y 4 en Muros E1); R-2 pide cemento 5 bultos en Muros E3 y arena 0.8 m3 en
Muros E1. Cemex cotiza el cemento a 195 el bulto y la arena a 380 el m3. El orden del reparto del
cemento es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5).
"""

import re
from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

import archivos
from compras import bolsa, cotizaciones, devoluciones, empresas, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, RenglonDeRecepcion, TasaDeIva
from compras.tests import test_ajuste_de_iva as base_del_ajuste
from compras.tests import test_ajuste_de_iva_en_el_pdf_y_la_pantalla as base_de_la_pantalla
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    cemento_en_tres_lotes,
    pedido_de_cemento_en_kilos,
    requisitar,
)
from compras.tests.utiles import del_cemento as _del_cemento
from compras.tests.utiles import emitido as _emitido
from compras.tests.utiles import propuesta_del_caso_base as _propuesta
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    modificado_en_opus,
    publicar_sintetico,
)
from tests.elementos import columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 4471"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def foto(archivos_en_memoria):
    def subir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    return subir


def _pantalla(client, quien, pedido) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:pedido", args=[pedido.pk])).text


def _lineas(html, clave) -> list[str]:
    """Las líneas de la lista de insumos del pedido de `clave`, en su orden."""
    lista = elemento(html, "[data-insumos]")
    return [
        linea
        for linea in elementos(lista, "[data-renglon-de-insumo]")
        if texto(elemento(linea, "[data-clave]")) == clave
    ]


def _dato(html, marca) -> str:
    return texto(elemento(html, marca))


def _partidas(detalle) -> list[tuple[str, str, str]]:
    """(lote, partida, renglón) de cada renglón de la tabla de partidas del detalle, en su orden:
    el lote es el de su banda."""
    tabla = elemento(detalle, "[data-partidas]")
    return [
        (re.search(r'data-grupo="([^"]*)"', grupo).group(1), _dato(r, "[data-su-partida]"), r)
        for grupo in elementos(tabla, "[data-del-lote]")
        for r in elementos(grupo, "[data-partida-del-insumo]")
    ]


def _muros(detalle, edificio: int, marca) -> str:
    """Lo que dice `marca` en el renglón de «Muros» del Edificio `edificio` del detalle: el
    pedido no separa por requisición, así que es el de todas las que piden ese lugar."""
    [renglon] = [
        r
        for lote, partida, r in _partidas(detalle)
        if (lote, partida) == (f"Entrega de Edificio {edificio}", "Muros")
    ]
    return _dato(renglon, marca)


def _folios(detalle) -> list[str]:
    """Las ligas a sus requisiciones del encabezado del insumo."""
    folios = elemento(elemento(detalle, "[data-encabezado-del-insumo]"), "[data-folios-del-insumo]")
    return [texto(a) for a in re.findall(r"<a [^>]*>.*?</a>", folios, re.S)]


def test_la_lista_dice_lo_pedido_y_lo_recibido_del_insumo_y_el_detalle_por_lote(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))
    e1, e2 = (_del_cemento(g, pedido, edificio) for edificio in (1, 2))
    recepciones.recibir(
        almacenista, pedido, {e1: D("4"), e2: D("3")}, ficha_de_la_foto=foto(pedido)
    )

    html = _pantalla(client, g.compras, pedido)

    [cemento] = _lineas(html, "MAT-CEM")
    assert _dato(cemento, "[data-pedido]") == "15 bulto"
    assert _dato(cemento, "[data-recibido]") == "Recibido 7 bulto"
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, e1)}]")
    assert [
        (_muros(detalle, n, "[data-pedido]"), _muros(detalle, n, "[data-recibido]"))
        for n in (1, 2, 3)
    ] == [
        ("4 bulto", "4 bulto"),
        ("6 bulto", "3 bulto"),
        ("5 bulto", "0 bulto"),
    ]
    # Por lote y partida (spec #745), en el orden del árbol; los folios, en el encabezado.
    assert [(lote, partida) for lote, partida, _ in _partidas(detalle)] == [
        ("Entrega de Edificio 1", "Muros"),
        ("Entrega de Edificio 2", "Muros"),
        ("Entrega de Edificio 3", "Muros"),
    ]
    assert _folios(detalle) == ["R-1", "R-2"]
    # La arena es otra línea, con lo suyo.
    [arena] = _lineas(html, "MAT-ARE")
    assert _dato(arena, "[data-pedido]") == "0.8 m3"
    assert _dato(arena, "[data-recibido]") == "Recibido 0 m3"


def test_el_detalle_dice_lote_y_partida_y_no_concepto(client, g, cemex, robledo):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))

    html = _pantalla(client, g.compras, pedido)

    primero = _del_cemento(g, pedido, 1)
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, primero)}]")
    assert columnas(elemento(detalle, "[data-lotes]")) == ["Lote", "Pedido"]
    assert columnas(elemento(detalle, "[data-partidas]")) == ["Partida", "Pedido"]
    assert "concepto" not in texto(elemento(html, "#contenido")).lower()


def _clave(html, renglon) -> str:
    """La clave del insumo del pedido de `renglon`, leída de la pantalla del pedido (`html`): la
    de la liga de la línea de su insumo en la lista. Supone que su insumo va en una sola línea
    (un solo insumo del pedido): con dos, falla."""
    [linea] = _lineas(html, renglon.insumo.clave)
    return re.search(r'href="#insumo-([^"]+)"', linea).group(1)


def test_lo_devuelto_al_proveedor_sale_en_su_lote(client, g, cemex, robledo, almacenista, foto):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))
    e1, e2 = (_del_cemento(g, pedido, edificio) for edificio in (1, 2))
    recepcion = recepciones.recibir(
        almacenista, pedido, {e1: D("4"), e2: D("3")}, ficha_de_la_foto=foto(pedido)
    )
    del_e2 = RenglonDeRecepcion.objects.get(recepcion=recepcion, renglon=e2)
    devoluciones.devolver(almacenista, recepcion, {del_e2: D("2")}, motivo="Bultos rotos")

    html = _pantalla(client, g.compras, pedido)

    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, e1)}]")
    assert (_muros(detalle, 2, "[data-recibido]"), _muros(detalle, 2, "[data-devuelto]")) == (
        "1 bulto",
        "2 bulto",
    )
    # Control: los otros lotes no devolvieron nada.
    assert (_muros(detalle, 1, "[data-recibido]"), _muros(detalle, 1, "[data-devuelto]")) == (
        "4 bulto",
        "0 bulto",
    )
    [cemento] = _lineas(html, "MAT-CEM")
    assert _dato(cemento, "[data-recibido]") == "Recibido 5 bulto"
    assert _dato(cemento, "[data-devuelto]") == "Devuelto 2 bulto"


def _por_autorizar(g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        _propuesta(g, cemex, solo_cemento=True),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    return pedido


def test_direccion_ve_el_comparativo_una_sola_vez_en_el_encabezado_del_insumo(
    client, g, cemex, robledo
):
    pedido = _por_autorizar(g, cemex, robledo)
    e1 = _del_cemento(g, pedido, 1)

    html = _pantalla(client, g.direccion, pedido)

    assert len(elementos(html, "[data-ofertas]")) == 1
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, e1)}]")
    ofertas = elemento(elemento(detalle, "[data-encabezado-del-insumo]"), "[data-ofertas]")
    assert "Cotizaciones de este insumo (1)" in ofertas
    assert "Cemex" in ofertas and "$195.00 / bulto" in ofertas
    assert len(elementos(detalle, "[data-partida-del-insumo]")) == 3


def test_compras_no_ve_comparativos_y_ve_el_mismo_pedido_por_insumo(client, g, cemex, robledo):
    pedido = _por_autorizar(g, cemex, robledo)
    e1 = _del_cemento(g, pedido, 1)

    html = _pantalla(client, g.compras, pedido)

    assert elementos(html, "[data-ofertas]") == []
    assert "Cotizaciones de este insumo" not in html
    # Control: el mismo pedido por insumo, con sus tres lotes.
    [cemento] = _lineas(html, "MAT-CEM")
    assert _dato(cemento, "[data-pedido]") == "15 bulto"
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, e1)}]")
    assert len(elementos(detalle, "[data-partida-del-insumo]")) == 3


@pytest.mark.parametrize(
    ("iva_del_e2", "lineas"),
    [
        (TasaDeIva.OCHO, [("9 bulto", "IVA 16 %"), ("6 bulto", "IVA 8 %")]),
        (TasaDeIva.DIECISEIS, [("15 bulto", "IVA 16 %")]),
    ],
)
def test_un_pedido_viejo_con_dos_iva_para_el_mismo_insumo_sale_en_dos_lineas(
    client, g, cemex, robledo, iva_del_e2, lineas
):
    renglones = [
        replace(r, tasa_de_iva=iva_del_e2) if r.fila.partida_id == g.muros(2).pk else r
        for r in _propuesta(g, cemex, solo_cemento=True)
    ]
    pedido = _emitido(g, cemex, robledo, renglones)

    html = _pantalla(client, g.compras, pedido)

    assert [
        (_dato(linea, "[data-pedido]"), _dato(linea, "[data-iva]"))
        for linea in _lineas(html, "MAT-CEM")
    ] == lineas
    assert len(elementos(html, "[data-detalle-del-insumo]")) == len(lineas)


# La cuenta de cada línea (spec #693, ticket #694): sus lotes y sus partidas, como la requisición
# por insumo (`compras.por_insumo`): un lote por lote cargado (lo sin lote de un presupuesto es
# uno) y una partida por posición, con la retirada aparte.


def _cuenta(html, clave) -> str:
    """La cuenta de la línea de `clave` en la lista de insumos del pedido (con su IVA)."""
    [linea] = _lineas(html, clave)
    return _dato(linea, "[data-cuenta]")


def _cuenta_en_la_requisicion(client, quien, requisicion, clave) -> str:
    client.force_login(quien)
    html = client.get(reverse("compras:requisicion", args=[requisicion.pk])).text
    return _cuenta(html, clave)


def _cotizar_el_cemento(g, cemex):
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])


def _pedido_de_lo_cotizado(g, cemex, robledo):
    return _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _donde(html, pedido) -> list[tuple[str, str]]:
    """(lote, partida) de cada renglón de la tabla de partidas del cemento, en su orden."""
    del_cemento = pedido.renglones.filter(renglon_de_requisicion__insumo__clave="MAT-CEM")
    claves = {_clave(html, r) for r in del_cemento}
    [detalle] = [
        d
        for d in elementos(html, "[data-detalle-del-insumo]")
        if any(f'data-detalle-del-insumo="{c}"' in d for c in claves)
    ]
    return [(lote, partida) for lote, partida, _ in _partidas(detalle)]


def test_caso_base_la_cuenta_dice_lotes_y_partidas_de_cada_insumo(client, g, cemex, robledo):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "3 lotes · 1 partida · IVA 16 %"
    assert _cuenta(html, "MAT-ARE") == "1 lote · 1 partida · IVA 16 %"


def test_dos_partidas_del_mismo_lote_son_un_lote(client, g, cemex, robledo):
    requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.cimentacion(1), "MAT-CEM", "3"))
    _cotizar_el_cemento(g, cemex)
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "1 lote · 2 partidas · IVA 16 %"
    # El detalle sigue con sus dos partidas, en el orden del árbol.
    assert _donde(html, pedido) == [
        ("Entrega de Edificio 1", "Cimentación"),
        ("Entrega de Edificio 1", "Muros"),
    ]


def test_dos_requisiciones_para_el_mismo_lugar_son_un_lote_y_una_partida(client, g, cemex, robledo):
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))
    requisitar(g, (g.muros(1), "MAT-CEM", "2"))
    _cotizar_el_cemento(g, cemex)
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "1 lote · 1 partida · IVA 16 %"
    # El pedido no separa por requisición (spec #745): un solo renglón, con lo de las dos.
    assert _donde(html, pedido) == [("Entrega de Edificio 1", "Muros")]
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, pedido.renglones.first())}]")
    assert _muros(detalle, 1, "[data-pedido]") == "6 bulto"
    assert _folios(detalle) == ["R-1", "R-2"]


def test_caso_base_muros_en_tres_edificios_es_una_partida(client, g, cemex, robledo):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex, solo_cemento=True))

    cuenta = _cuenta(_pantalla(client, g.compras, pedido), "MAT-CEM")

    assert cuenta.startswith("3 lotes · 1 partida ·")
    assert "3 partidas" not in cuenta


def test_lo_de_fuera_de_los_lotes_cuenta_como_la_requisicion(client, g, cemex, robledo):
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    r1 = requisitar(g, (fuera, "MAT-CEM", "3"), (g.muros(1), "MAT-CEM", "2"))
    _cotizar_el_cemento(g, cemex)
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "2 lotes · 2 partidas · IVA 16 %"
    assert _cuenta_en_la_requisicion(client, g.compras, r1, "MAT-CEM") == "2 lotes · 2 partidas"


def test_la_partida_retirada_cuenta_aparte(client, g, cemex, robledo):
    r1 = requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.muros(3), "MAT-CEM", "5"))
    _cotizar_el_cemento(g, cemex)
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "2 lotes · 2 partidas · IVA 16 %"
    assert _cuenta_en_la_requisicion(client, g.compras, r1, "MAT-CEM") == "2 lotes · 2 partidas"


def test_sin_lotes_la_cuenta_sigue_a_la_requisicion(client, robledo):
    g = arboleda(obra="Sin lotes", nivel_de_lotificacion=None)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    edificio = {p.renglon.descripcion: p for p in vigente.partidas(g.presupuesto)}
    r1 = requisitar(
        g,
        (edificio["Entrega de Edificio 1"], "MAT-CEM", "2"),
        (edificio["Entrega de Edificio 2"], "MAT-CEM", "3"),
        (edificio["Entrega de Edificio 3"], "MAT-CEM", "1"),
    )
    _cotizar_el_cemento(g, cemex)
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, "MAT-CEM") == "1 lote · 3 partidas · IVA 16 %"
    assert _cuenta_en_la_requisicion(client, g.compras, r1, "MAT-CEM") == "1 lote · 3 partidas"


def test_la_bolsa_dice_bolsa_de_la_obra_sin_cuenta_de_lotes(client, g, cemex, robledo):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cemento_en_tres_lotes(g, cemex)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    pedido = _pedido_de_lo_cotizado(g, cemex, robledo)

    html = _pantalla(client, g.compras, pedido)

    assert _cuenta(html, guantes.folio) == "bolsa de la obra · IVA 16 %"
    # Control: el cemento del mismo pedido sí trae su cuenta.
    assert _cuenta(html, "MAT-CEM") == "3 lotes · 1 partida · IVA 16 %"


def test_el_almacenista_lee_la_misma_cuenta_sin_importe(client, g, cemex, robledo, almacenista):
    pedido = _emitido(g, cemex, robledo, _propuesta(g, cemex))

    del_almacenista = _pantalla(client, almacenista, pedido)
    de_compras = _pantalla(client, g.compras, pedido)

    assert _cuenta(del_almacenista, "MAT-CEM") == "3 lotes · 1 partida · IVA 16 %"
    assert _cuenta(del_almacenista, "MAT-CEM") == _cuenta(de_compras, "MAT-CEM")
    [linea] = _lineas(del_almacenista, "MAT-CEM")
    assert elementos(linea, "[data-importe]") == []
    # Control: la de compras sí trae su importe.
    [de_compras_linea] = _lineas(de_compras, "MAT-CEM")
    assert len(elementos(de_compras_linea, "[data-importe]")) == 1


def test_la_cuenta_no_vuelve_a_leer_el_arbol_por_cada_insumo(client, g, cemex, robledo):
    """Sin consultas nuevas: la cuenta sale del lugar en el árbol que la pantalla ya lee para el
    reparto. Dos pedidos de tres renglones de una requisición en los mismos tres lotes, uno de un
    insumo y otro de tres, hacen las mismas consultas."""
    requisitar(
        g, (g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-CEM", "6"), (g.muros(3), "MAT-CEM", "5")
    )
    _cotizar_el_cemento(g, cemex)
    de_un_insumo = _pedido_de_lo_cotizado(g, cemex, robledo)
    requisitar(
        g, (g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-ARE", "0.8"), (g.muros(3), "EQ-REV", "2")
    )
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [
            Precio(g.insumo("MAT-CEM"), D("195")),
            Precio(g.insumo("MAT-ARE"), D("380")),
            Precio(g.insumo("EQ-REV"), D("150")),
        ],
    )
    de_tres_insumos = _pedido_de_lo_cotizado(g, cemex, robledo)

    def consultas(pedido) -> tuple[int, str]:
        _pantalla(client, g.compras, pedido)
        with CaptureQueriesContext(connection) as hechas:
            html = _pantalla(client, g.compras, pedido)
        return len(hechas), html

    de_uno, html_de_uno = consultas(de_un_insumo)
    de_tres, html_de_tres = consultas(de_tres_insumos)

    # Control: cada pantalla trae la cuenta de cada uno de sus insumos.
    assert _cuenta(html_de_uno, "MAT-CEM") == "3 lotes · 1 partida · IVA 16 %"
    assert [_cuenta(html_de_tres, clave) for clave in ("MAT-ARE", "MAT-CEM", "EQ-REV")] == [
        "1 lote · 1 partida · IVA 16 %"
    ] * 3
    assert de_tres == de_uno


# Lo que sigue pedido (spec #722, ticket #724): la lista, el encabezado de cada insumo y cada
# renglón dicen lo que sigue pedido; si algo volvió a quedar por pedir, el encabezado dice al lado
# lo emitido. El caso base es el del ajuste de IVA (`compras.tests.test_ajuste_de_iva`): R-1 pide
# cemento 4 bultos en Muros E1 y 6 en Muros E2; R-2, arena 0.8 m3 en Muros E1; Cemex, a 195 al
# 16 % y a 380 al 0 %: subtotal 2,254.00, IVA 312.00, total 2,566.00.


def _pedido_del_caso_base(g, cemex, robledo, umbral="100000"):
    g.obra.umbral_de_autorizacion = D(umbral)
    g.obra.save()
    return base_de_la_pantalla._pedir(g, cemex, robledo)


def _renglon(g, pedido, clave, edificio):
    return base_del_ajuste._renglon(g, pedido, clave, edificio)


def _linea_del_pedido(html, renglon) -> str:
    """La línea «Pedido …» del encabezado del insumo del pedido de `renglon`."""
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, renglon)}]")
    return _dato(elemento(detalle, "[data-encabezado-del-insumo]"), "[data-linea-del-pedido]")


def _del_detalle(html, renglon, edificio, marca) -> str:
    """Lo que dice `marca` en «Muros» del Edificio `edificio`, en el detalle del insumo del
    pedido de `renglon`."""
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, renglon)}]")
    return _muros(detalle, edificio, marca)


def _marca(html, renglon, edificio) -> str:
    """«corto» o «completo»: la marca de lo recibido de «Muros» del Edificio `edificio`, en el
    detalle del insumo del pedido de `renglon`."""
    detalle = elemento(html, f"[data-detalle-del-insumo={_clave(html, renglon)}]")
    [fila] = [
        r
        for lote, partida, r in _partidas(detalle)
        if (lote, partida) == (f"Entrega de Edificio {edificio}", "Muros")
    ]
    celda = elemento(fila, "[data-recibido]")
    cortos, completos = "renglon__corto" in celda, "renglon__completo" in celda
    assert cortos != completos, celda
    return "corto" if cortos else "completo"


def test_tras_el_faltante_el_encabezado_dice_lo_que_sigue_pedido_y_lo_emitido_al_lado(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1, arena = _renglon(g, pedido, "MAT-CEM", 1), _renglon(g, pedido, "MAT-ARE", 1)
    base_de_la_pantalla._cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, e1) == (
        "Pedido 4 bulto (se emitieron 10; 6 volvieron a quedar por pedir) · recibido 4"
        " · IVA 16 % · $195.00 / bulto · importe $780.00"
    )
    [cemento] = _lineas(html, "MAT-CEM")
    assert (_dato(cemento, "[data-pedido]"), _dato(cemento, "[data-importe]")) == (
        "4 bulto",
        "$780.00",
    )
    # Control: la arena llegó entera; sin paréntesis.
    assert _linea_del_pedido(html, arena) == (
        "Pedido 0.8 m3 · recibido 0.8 · IVA 0 % · $380.00 / m3 · importe $304.00"
    )
    [de_arena] = _lineas(html, "MAT-ARE")
    assert _dato(de_arena, "[data-pedido]") == "0.8 m3"
    # Las líneas suman el subtotal del pedido.
    importes = texto(elemento(html, "[data-importes]"))
    for esperado in ("Subtotal $1,084.00", "IVA $124.80", "Total $1,208.80"):
        assert esperado in importes, esperado


def test_tras_una_devolucion_el_pedido_y_recibir_dicen_lo_mismo_que_sigue_pedido(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1, e2 = _renglon(g, pedido, "MAT-CEM", 1), _renglon(g, pedido, "MAT-CEM", 2)
    recepcion = recepciones.recibir(
        almacenista, pedido, {e1: D("4"), e2: D("3")}, ficha_de_la_foto=foto(pedido)
    )
    del_e2 = RenglonDeRecepcion.objects.get(recepcion=recepcion, renglon=e2)
    devoluciones.devolver(almacenista, recepcion, {del_e2: D("2")}, motivo="Bultos rotos")

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, e1) == (
        "Pedido 8 bulto (se emitieron 10; 2 volvieron a quedar por pedir) · recibido 5"
        " · devuelto 2 · IVA 16 % · $195.00 / bulto · importe $1,560.00"
    )
    [cemento] = _lineas(html, "MAT-CEM")
    assert _dato(cemento, "[data-pedido]") == "8 bulto"
    # El renglón de Muros E2 dice lo que sigue pedido, y le falta.
    assert [
        _del_detalle(html, e1, 2, marca)
        for marca in ("[data-pedido]", "[data-recibido]", "[data-devuelto]")
    ] == ["4 bulto", "1 bulto", "2 bulto"]
    assert "2 bulto volvieron a quedar por pedir." in _del_detalle(html, e1, 2, "[data-donde]")
    assert _marca(html, e1, 2) == "corto"
    # Control: el de Muros E1 llegó entero.
    assert [_del_detalle(html, e1, 1, m) for m in ("[data-pedido]", "[data-recibido]")] == [
        "4 bulto",
        "4 bulto",
    ]
    assert _marca(html, e1, 1) == "completo"
    # Recibir dice lo mismo bajo «Pedido».
    client.force_login(almacenista)
    recibir = client.get(reverse("compras:recibir", args=[pedido.pk])).text
    del_cemento = elemento(recibir, f"[data-insumo-del-pedido={_clave(html, e1)}]")
    assert f"{_dato(del_cemento, '[data-total-pedido]')} bulto" == "8 bulto"
    [_, de_e2] = elementos(del_cemento, "[data-renglon-del-insumo]")
    assert "Pedido 4 · recibido 1 · faltan 3 bulto" in texto(de_e2)


def test_sin_nada_que_volviera_el_encabezado_va_sin_parentesis(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1 = _renglon(g, pedido, "MAT-CEM", 1)
    recepciones.recibir(almacenista, pedido, {e1: D("4")}, ficha_de_la_foto=foto(pedido))

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, e1) == (
        "Pedido 10 bulto · recibido 4 · IVA 16 % · $195.00 / bulto · importe $1,950.00"
    )


def test_cancelado_el_pedido_emitido_no_sigue_pedido_nada(client, g, cemex, robledo):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1, arena = _renglon(g, pedido, "MAT-CEM", 1), _renglon(g, pedido, "MAT-ARE", 1)
    pedidos.cancelar(g.compras, pedido, "Ya no")

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, e1) == (
        "Pedido 0 bulto (se emitieron 10; 10 volvieron a quedar por pedir)"
        " · IVA 16 % · $195.00 / bulto · importe $0.00"
    )
    assert _linea_del_pedido(html, arena) == (
        "Pedido 0 m3 (se emitieron 0.8; 0.8 volvieron a quedar por pedir)"
        " · IVA 0 % · $380.00 / m3 · importe $0.00"
    )
    assert [_dato(_lineas(html, c)[0], "[data-pedido]") for c in ("MAT-CEM", "MAT-ARE")] == [
        "0 bulto",
        "0 m3",
    ]


def test_el_pedido_rechazado_dice_que_se_pidio_y_nunca_se_emitio(client, g, cemex, robledo):
    pedido = _pedido_del_caso_base(g, cemex, robledo, umbral="2000")
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    e1 = _renglon(g, pedido, "MAT-CEM", 1)

    # Control: por autorizar, nada volvió; sin paréntesis.
    assert _linea_del_pedido(_pantalla(client, g.compras, pedido), e1) == (
        "Pedido 10 bulto · IVA 16 % · $195.00 / bulto · importe $1,950.00"
    )

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    assert _linea_del_pedido(_pantalla(client, g.compras, pedido), e1) == (
        "Pedido 0 bulto (se pidieron 10; 10 volvieron a quedar por pedir)"
        " · IVA 16 % · $195.00 / bulto · importe $0.00"
    )


def test_el_pedido_por_autorizar_cancelado_dice_que_se_pidio(client, g, cemex, robledo):
    pedido = _pedido_del_caso_base(g, cemex, robledo, umbral="2000")
    e1 = _renglon(g, pedido, "MAT-CEM", 1)
    pedidos.cancelar(g.compras, pedido, "Ya no")

    linea = _linea_del_pedido(_pantalla(client, g.compras, pedido), e1)

    assert "(se pidieron 10; 10 volvieron a quedar por pedir)" in linea
    assert "se emitieron" not in linea


def test_tras_el_faltante_cada_renglon_dice_lo_que_sigue_pedido_y_se_marca_contra_eso(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1 = _renglon(g, pedido, "MAT-CEM", 1)
    base_de_la_pantalla._cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    html = _pantalla(client, g.compras, pedido)

    assert [
        (
            _del_detalle(html, e1, n, "[data-pedido]"),
            _del_detalle(html, e1, n, "[data-recibido]"),
        )
        for n in (1, 2)
    ] == [("4 bulto", "4 bulto"), ("0 bulto", "0 bulto")]
    assert "6 bulto volvieron a quedar por pedir." in _del_detalle(html, e1, 2, "[data-donde]")
    # A ninguno le falta nada de lo que sigue pedido.
    assert [_marca(html, e1, n) for n in (1, 2)] == ["completo", "completo"]
    # Sus dos renglones siguen en el detalle y en la cuenta.
    assert _cuenta(html, "MAT-CEM") == "2 lotes · 1 partida · IVA 16 %"


def _en_kilos(g, cemex, robledo, almacenista, foto, *, cerrar):
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    [renglon] = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {renglon: D("200")}, ficha_de_la_foto=foto(pedido))
    if cerrar:
        recepciones.cerrar_con_faltante(g.compras, pedido)
    return pedido, renglon


def test_en_una_unidad_de_compra_la_equivalencia_es_de_lo_que_sigue_pedido(
    client, g, cemex, robledo, almacenista, foto
):
    pedido, renglon = _en_kilos(g, cemex, robledo, almacenista, foto, cerrar=True)

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, renglon) == (
        "Pedido 200 kilo (= 4 bulto; se emitieron 500; 300 volvieron a quedar por pedir)"
        " · recibido 200 · IVA 16 % · $4.10 / kilo · importe $820.00"
    )
    assert _del_detalle(html, renglon, 1, "[data-pedido]") == "200 kilo = 4 bulto"


def test_en_una_unidad_de_compra_sin_cerrar_la_equivalencia_va_sola(
    client, g, cemex, robledo, almacenista, foto
):
    pedido, renglon = _en_kilos(g, cemex, robledo, almacenista, foto, cerrar=False)

    html = _pantalla(client, g.compras, pedido)

    assert _linea_del_pedido(html, renglon) == (
        "Pedido 500 kilo (= 10 bulto) · recibido 200 · IVA 16 % · $4.10 / kilo · importe $2,050.00"
    )


def test_el_almacenista_lee_lo_que_sigue_pedido_sin_precio_ni_importe(
    client, g, cemex, robledo, almacenista, foto
):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    e1 = _renglon(g, pedido, "MAT-CEM", 1)
    base_de_la_pantalla._cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    html = _pantalla(client, almacenista, pedido)

    assert _linea_del_pedido(html, e1) == (
        "Pedido 4 bulto (se emitieron 10; 6 volvieron a quedar por pedir) · recibido 4 · IVA 16 %"
    )
    [cemento] = _lineas(html, "MAT-CEM")
    assert _dato(cemento, "[data-pedido]") == "4 bulto"


def test_tras_el_faltante_el_pdf_sigue_con_lo_emitido(client, g, cemex, robledo, almacenista, foto):
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    base_de_la_pantalla._cerrar_con_faltante_el_cemento_de_e2(g, pedido, almacenista, foto)

    pedido.refresh_from_db()
    pdf = base_de_la_pantalla._texto_del_pdf(pedido)

    for esperado in ("10 bulto", "Subtotal $2,254.00", "Total $2,566.00"):
        assert esperado in pdf, esperado
    assert "1,084.00" not in pdf
