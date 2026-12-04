"""Unidad por omisión en compras (#361): el paso 4 de la requisición arranca cada insumo en la
última unidad con que se requisitó en la obra, y cada captura de compras (requisición, compra
previa, recepción, devolución a proveedor) anota la suya."""

import re
from decimal import Decimal as D

import pytest

import archivos
from almacen import unidades
from almacen.models import TipoDeDocumento
from compras import devoluciones, empresas, previas, proveedores, recepciones, requisiciones
from compras.tests.test_pantallas import _varios
from compras.tests.test_previas import CEMENTO, _archivo
from compras.tests.test_recepciones import FOTO
from compras.tests.utiles import arboleda, pedido_de_cemento_en_kilos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

REQUISICION = TipoDeDocumento.REQUISICION
COMPRA_PREVIA = TipoDeDocumento.COMPRA_PREVIA


def _arranca_en(html: str, insumo) -> str:
    """El texto de la unidad elegida en el selector del bloque del insumo, en el paso 4."""
    bloque = elemento(html, f"[data-insumo={insumo.pk}]")
    (elegida,) = re.findall(r'<option value="[^"]*" selected>([^<]*)</option>', bloque)
    return elegida


def test_el_paso_4_arranca_cada_insumo_en_la_ultima_unidad_con_que_se_requisito_en_la_obra(client):
    g = arboleda()
    f = arboleda(obra="Fresnos", sufijo="-f")  # comparte las claves y sus unidades
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    unidades.definir(g.compras, cemento, "saco", D("0.5"))  # la última que se dio de alta
    unidades.definir(g.compras, arena, "lata", D("0.019"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _varios(g, requisicion, [g.muros(1)], [cemento, arena])
    # Sin haberlo requisitado, en la de Opus aunque tenga unidades de compra.
    assert _arranca_en(client.get(url).text, cemento) == "bulto (de Opus)"

    respuesta = client.post(
        url,
        {
            f"cantidad-{cemento.pk}": "50",
            f"unidad-{cemento.pk}": kilo.pk,
            f"cantidad-{arena.pk}": "0.5",
            f"unidad-{arena.pk}": "",
        },
    )
    assert respuesta.status_code == 302

    paso = client.get(url).text
    assert _arranca_en(paso, cemento) == "1 kilo = 0.02 bulto"
    assert _arranca_en(paso, arena) == "m3 (de Opus)"  # tiene lata, pero se requisitó en Opus

    # Fresnos comparte la clave y la unidad, pero no la ha requisitado: arranca en la de Opus.
    cemento_fresnos = f.insumo("MAT-CEM")
    client.force_login(f.residente)
    en_fresnos = client.get(
        _varios(f, requisiciones.crear(f.residente, f.obra), [f.muros(1)], [cemento_fresnos])
    ).text
    assert _arranca_en(en_fresnos, cemento_fresnos) == "bulto (de Opus)"
    assert "1 kilo = 0.02 bulto" in elemento(en_fresnos, f"[data-insumo={cemento_fresnos.pk}]")


def test_editar_un_insumo_en_otra_unidad_anota_la_nueva():
    g = arboleda()
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    assert unidades.por_omision([cemento, arena], REQUISICION) == {}

    requisiciones.editar_cantidades(
        g.residente, requisicion, cemento, {renglon.pk: D("75")}, unidad=kilo
    )

    assert unidades.por_omision([cemento, arena], REQUISICION) == {cemento.pk: kilo}


def test_la_compra_previa_anota_la_unidad_de_la_ultima_fila_de_cada_insumo():
    g = arboleda()
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    lata = unidades.definir(g.compras, arena, "lata", D("0.019"))
    arena_en_latas = {**CEMENTO, "clave": "MAT-ARE", "unidad": "lata", "cantidad": 40}
    filas = (
        {**CEMENTO, "unidad": "bulto"},
        {**CEMENTO, "unidad": "SACO", "factor": 0.5},  # se da de alta
        arena_en_latas,
    )

    previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    (saco,) = unidades.de(cemento)
    assert unidades.por_omision([cemento, arena], COMPRA_PREVIA) == {
        cemento.pk: saco,
        arena.pk: lata,
    }
    assert unidades.por_omision([cemento, arena], REQUISICION) == {}

    # Corregida en pantalla a la de Opus, la anota.
    arena_previa = previas.de(g.obra).get(insumo=arena)
    previas.guardar(g.compras, g.obra, {**arena_en_latas, "unidad": "m3"}, arena_previa)
    assert unidades.por_omision([cemento, arena], COMPRA_PREVIA) == {cemento.pk: saco}


def test_la_recepcion_y_la_devolucion_a_proveedor_anotan_la_unidad_fija_del_pedido(
    archivos_en_memoria,
):
    g = arboleda()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    # Requisitado en bultos (la de Opus), pedido en kilos.
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo)
    cemento = g.insumo("MAT-CEM")
    (kilo,) = unidades.de(cemento)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)

    recepcion = recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("300")}, ficha_de_la_foto=subida.ficha
    )

    assert unidades.por_omision([cemento], TipoDeDocumento.RECEPCION) == {cemento.pk: kilo}
    assert unidades.por_omision([cemento], REQUISICION) == {}
    assert unidades.por_omision([cemento], TipoDeDocumento.DEVOLUCION_A_PROVEEDOR) == {}

    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("50")}, motivo="Llegaron rotos"
    )

    assert unidades.por_omision([cemento], TipoDeDocumento.DEVOLUCION_A_PROVEEDOR) == {
        cemento.pk: kilo
    }
