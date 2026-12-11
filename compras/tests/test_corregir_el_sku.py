"""Corregir el SKU de un pedido ya creado (spec #86, ticket #89): quien edita pedidos cambia el
SKU de un insumo del pedido por autorizar, emitido o cerrado; vale para todos sus renglones, el PDF
sale con el nuevo, queda en el historial de cambios y se recuerda (salvo en la bolsa o si queda
vacío), sin tocar el estado, el folio ni los importes.

Caso base: en Bosques Arboleda, R-1 pide varilla corrugada (ACE-038) 0.8 m3 y cemento gris
(CEM-50) 4 bultos para los muros del Edificio 1, y R-2 pide 0.5 m3 de varilla para los muros del
Edificio 2. Cemex los cotiza a 380 y 195 y se le piden a nombre de Constructora Robledo: la varilla
es un insumo del pedido con dos renglones (R-1 y R-2). La varilla lleva el SKU «VAR-38» y el
cemento «CEM-50», escritos directo en sus renglones (`con_sku`): no por la captura del pedido
nuevo.
"""

from decimal import Decimal as D

import pytest

import archivos
from almacen import unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, recepciones, skus
from compras.cotizaciones import Precio
from compras.insumo_del_pedido import insumos_del_pedido
from compras.models import EstadoDePedido, SkuRecordado
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    con_sku,
    recibido_entero,
    requisitar,
    tabla_del_pdf,
    varilla_en_ton_con_pza,
    varilla_y_cemento_del_sku,
)
from cuentas.models import Cambio
from obras import avisos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 3811"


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
def insumos(g):
    """(la varilla, el cemento)."""
    return varilla_y_cemento_del_sku(g)


def _requisitar_y_cotizar(g, cemex, varilla, cemento):
    requisitar(g, (g.muros(1), "ACE-038", "0.8"), (g.muros(1), "CEM-50", "4"))
    requisitar(g, (g.muros(2), "ACE-038", "0.5"))
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(varilla, D("380")), Precio(cemento, D("195"))]
    )


def _pedido(g, cemex, robledo, insumos, *, umbral="100000"):
    """El pedido del caso base con la varilla en «VAR-38» y el cemento en «CEM-50»: emitido con
    el umbral de 100,000; por autorizar con uno menor que su total (1,477.84)."""
    varilla, cemento = insumos
    _requisitar_y_cotizar(g, cemex, varilla, cemento)
    g.obra.umbral_de_autorizacion = D(umbral)
    g.obra.save()
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    con_sku(pedido, varilla, "VAR-38")
    con_sku(pedido, cemento, "CEM-50")
    return pedido


def _clave(pedido, descripcion: str) -> str:
    """La clave del insumo del pedido cuya descripción es `descripcion`."""
    (insumo,) = [
        i for i in insumos_del_pedido(pedido.renglones.all()) if i.descripcion == descripcion
    ]
    return insumo.clave


def _skus(pedido) -> dict[str, list[str]]:
    """El SKU de cada renglón del pedido, por la descripción de su insumo, en el orden de sus pk."""
    por_descripcion: dict[str, list[str]] = {}
    for renglon in pedido.renglones.order_by("pk"):
        por_descripcion.setdefault(renglon.descripcion, []).append(renglon.sku)
    return por_descripcion


def _corregir(g, pedido, descripcion: str, sku: str, *, quien=None):
    return pedidos.corregir_sku(quien or g.compras, pedido, _clave(pedido, descripcion), sku)


# El cambio vale para todos los renglones del insumo del pedido y el PDF sale con el nuevo.


def test_corregir_la_varilla_cambia_sus_dos_renglones_y_el_pdf_y_el_cemento_sigue(
    g, cemex, robledo, insumos
):
    pedido = _pedido(g, cemex, robledo, insumos)
    assert pedido.estado == EstadoDePedido.EMITIDO

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    assert _skus(pedido) == {
        "Varilla corrugada": ["VAR-038", "VAR-038"],
        "Cemento gris": ["CEM-50"],
    }
    assert tabla_del_pdf(pedidos.pdf(pedido)) == [
        (
            "1",
            "VAR-038",
            "Varilla corrugada",
            "R-1, R-2",
            "1.3",
            "m3",
            "$380.00",
            "16 %",
            "$494.00",
        ),
        ("2", "CEM-50", "Cemento gris", "R-1", "4", "bulto", "$195.00", "16 %", "$780.00"),
    ]


def test_se_guarda_sin_los_espacios_de_los_lados(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)

    _corregir(g, pedido, "Varilla corrugada", "  VAR-038 ")

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]


def test_un_sku_de_mas_de_60_caracteres_se_rechaza_sin_cambiar_nada(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)

    with pytest.raises(pedidos.PedidoRechazado, match="60"):
        _corregir(g, pedido, "Varilla corrugada", "V" * 61)

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-38", "VAR-38"]
    # Control: 60 sí cabe.
    _corregir(g, pedido, "Varilla corrugada", "V" * 60)
    assert _skus(pedido)["Varilla corrugada"] == ["V" * 60, "V" * 60]


def test_un_insumo_que_no_es_del_pedido_se_rechaza(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)

    with pytest.raises(pedidos.PedidoRechazado, match="no es de este pedido"):
        pedidos.corregir_sku(g.compras, pedido, "r999999", "VAR-038")

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-38", "VAR-38"]


# Por autorizar, autorizado, emitido (aunque esté recibido en parte) o cerrado (recibido todo o
# cerrado con faltante); no cancelado ni rechazado.


def test_por_autorizar_se_corrige_sigue_por_autorizar_sin_folio_y_sin_otro_aviso(
    g, cemex, robledo, insumos
):
    pedido = _pedido(g, cemex, robledo, insumos, umbral="1000")
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    avisos_antes = avisos.bandeja(g.direccion).count()
    assert avisos_antes == 1  # el de que rebasa el umbral

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    pedido.refresh_from_db()
    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    assert pedido.numero is None
    assert pedido.autorizado_por is None
    assert avisos.bandeja(g.direccion).count() == avisos_antes


def test_autorizado_se_corrige_y_sigue_emitido_con_su_folio(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos, umbral="1000")
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    folio = pedido.folio

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    pedido.refresh_from_db()
    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]
    assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, folio)
    assert pedido.autorizado_por == g.direccion


def test_emitido_y_recibido_en_parte_se_corrige_y_el_folio_y_el_total_no_cambian(
    g, cemex, robledo, insumos, archivos_en_memoria
):
    pedido = _pedido(g, cemex, robledo, insumos)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    cemento = pedido.renglones.get(descripcion="Cemento gris")
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(almacenista, pedido, {cemento: D("1")}, ficha_de_la_foto=subida.ficha)
    pedido.refresh_from_db()
    folio, total = pedido.folio, pedido.total
    assert (folio, total) == ("CA-1", D("1477.84"))

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    pedido.refresh_from_db()
    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]
    assert (pedido.estado, pedido.folio, pedido.total) == (EstadoDePedido.EMITIDO, folio, total)


def _almacenista(g):
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    return almacenista


def test_recibido_todo_se_corrige_sigue_cerrado_y_el_siguiente_pedido_trae_el_nuevo(
    g, cemex, robledo, insumos, archivos_en_memoria
):
    varilla, _ = insumos
    pedido = _pedido(g, cemex, robledo, insumos)
    recibido_entero(_almacenista(g), pedido, archivos_en_memoria, FOTO)
    pedido.refresh_from_db()
    folio, total = pedido.folio, pedido.total
    assert (pedido.estado, folio, total) == (EstadoDePedido.CERRADO, "CA-1", D("1477.84"))
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    pedido.refresh_from_db()
    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]
    assert (pedido.estado, pedido.folio, pedido.total) == (EstadoDePedido.CERRADO, folio, total)
    (cambio,) = _nuevos(antes)
    assert cambio.descripcion == (
        "Cambió el SKU de «Varilla corrugada» (ACE-038) en el pedido CA-1 de Bosques Arboleda: "
        "VAR-38 → VAR-038."
    )
    # El siguiente pedido nuevo a Cemex trae el nuevo.
    requisitar(g, (g.muros(1), "ACE-038", "0.3"))
    (siguiente,) = pedidos.propuesta(g.obra, cemex)
    assert (siguiente.descripcion, siguiente.sku) == ("Varilla corrugada", "VAR-038")
    assert skus.recordado(cemex, varilla, "m3") == "VAR-038"


def test_cerrado_con_faltante_se_corrige_y_sigue_cerrado(
    g, cemex, robledo, insumos, archivos_en_memoria
):
    varilla, _ = insumos
    pedido = _pedido(g, cemex, robledo, insumos)
    cemento = pedido.renglones.get(descripcion="Cemento gris")
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(_almacenista(g), pedido, {cemento: D("1")}, ficha_de_la_foto=subida.ficha)
    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no llegó lo demás")
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    pedido.refresh_from_db()
    assert _skus(pedido) == {
        "Varilla corrugada": ["VAR-038", "VAR-038"],
        "Cemento gris": ["CEM-50"],
    }
    assert pedido.estado == EstadoDePedido.CERRADO
    assert len(_nuevos(antes)) == 1
    assert skus.recordado(cemex, varilla, "m3") == "VAR-038"


@pytest.mark.parametrize("estado", ["cancelado", "rechazado"])
def test_cancelado_o_rechazado_se_rechaza_con_un_mensaje(g, cemex, robledo, insumos, estado):
    pedido = _pedido(g, cemex, robledo, insumos, umbral="1000")
    if estado == "cancelado":
        pedidos.cancelar(g.compras, pedido, "Otro precio")
    else:
        pedidos.rechazar(g.direccion, pedido, "Muy caro")
    cambios = Cambio.objects.count()

    with pytest.raises(pedidos.PedidoRechazado, match=f"ya está {estado}"):
        _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-38", "VAR-38"]
    assert Cambio.objects.count() == cambios
    assert skus.recordado(cemex, insumos[0], "m3") == ""


def test_control_un_pedido_emitido_si_se_corrige(g, cemex, robledo, insumos):
    # El control positivo de la anterior, con los mismos datos.
    pedido = _pedido(g, cemex, robledo, insumos)

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]


def test_control_un_pedido_cerrado_si_se_corrige(g, cemex, robledo, insumos, archivos_en_memoria):
    # El otro control de la de cancelado o rechazado: el mismo pedido, autorizado y recibido todo,
    # ya no se le manda al proveedor pero se le sigue facturando, y su SKU sí se corrige.
    pedido = _pedido(g, cemex, robledo, insumos, umbral="1000")
    pedidos.autorizar(g.direccion, pedido)
    recibido_entero(_almacenista(g), pedido, archivos_en_memoria, FOTO)
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]


# El historial de cambios.


def _nuevos(antes: int) -> list[Cambio]:
    return list(Cambio.objects.order_by("pk")[antes:])


def test_el_historial_registra_el_pedido_el_insumo_el_anterior_el_nuevo_y_quien(
    g, cemex, robledo, insumos
):
    pedido = _pedido(g, cemex, robledo, insumos)
    # Lo corrige otra persona de compras, no quien creó el pedido.
    otra = crear_usuario("otra-de-compras")
    asignar(otra, "compras", g.obra)
    assert pedido.creado_por == g.compras
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "VAR-038", quien=otra)

    (cambio,) = _nuevos(antes)
    assert cambio.quien == otra
    assert cambio.descripcion == (
        "Cambió el SKU de «Varilla corrugada» (ACE-038) en el pedido CA-1 de Bosques Arboleda: "
        "VAR-38 → VAR-038."
    )
    assert cambio.detalle == {
        "pedido": pedido.pk,
        "obra": g.obra.pk,
        "insumo": "ACE-038",
        "anterior": "VAR-38",
        "nuevo": "VAR-038",
    }


def test_el_mismo_sku_no_deja_ningun_renglon_nuevo(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "VAR-38")

    assert _nuevos(antes) == []
    # Control: otro sí lo deja.
    _corregir(g, pedido, "Varilla corrugada", "VAR-038")
    assert len(_nuevos(antes)) == 1


def test_de_sin_sku_a_uno_queda_sin_sku_en_el_historial(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)
    con_sku(pedido, insumos[0], "")
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "VAR-38")

    (cambio,) = _nuevos(antes)
    assert cambio.descripcion.endswith(": (sin SKU) → VAR-38.")
    assert (cambio.detalle["anterior"], cambio.detalle["nuevo"]) == ("", "VAR-38")


def test_de_un_sku_a_ninguno_queda_sin_sku_en_el_historial(g, cemex, robledo, insumos):
    pedido = _pedido(g, cemex, robledo, insumos)
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Varilla corrugada", "")

    (cambio,) = _nuevos(antes)
    assert cambio.descripcion.endswith(": VAR-38 → (sin SKU).")
    assert (cambio.detalle["anterior"], cambio.detalle["nuevo"]) == ("VAR-38", "")


def test_en_la_bolsa_el_historial_dice_el_articulo_por_su_folio(g, cemex, robledo, insumos):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    pedido = _pedido(g, cemex, robledo, insumos)
    pedido.renglones.filter(articulo=guantes).update(sku="GU-10")
    antes = Cambio.objects.count()

    _corregir(g, pedido, "Guantes de carnaza", "GU-11")

    (cambio,) = _nuevos(antes)
    assert cambio.quien == g.compras
    assert cambio.descripcion == (
        "Cambió el SKU de «Guantes de carnaza» (B-1) en el pedido CA-1 de Bosques Arboleda: "
        "GU-10 → GU-11."
    )
    assert cambio.detalle == {
        "pedido": pedido.pk,
        "obra": g.obra.pk,
        "insumo": "B-1",
        "anterior": "GU-10",
        "nuevo": "GU-11",
    }


# La corrección se recuerda, salvo en la bolsa o si queda vacía; los demás pedidos no cambian.


def test_corregida_en_una_unidad_de_compra_el_siguiente_pedido_nuevo_la_trae(g, cemex, robledo):
    """La varilla es de Opus en TON y se pide en PZA («1 PZA = 0.00672 TON»): la corrección se
    recuerda en PZA, la unidad en que se pide, y la trae lo siguiente que se le pide en PZA."""
    varilla, _, pza = varilla_en_ton_con_pza(g)
    requisitar(g, (g.muros(1), "ACE-038", "10", pza))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(varilla, D("95"), pza)])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    con_sku(pedido, varilla, "VAR-38")

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    requisitar(g, (g.muros(2), "ACE-038", "10", pza))
    (siguiente,) = pedidos.propuesta(g.obra, cemex)
    assert (siguiente.descripcion, siguiente.unidad) == ("Varilla corrugada", "PZA")
    assert siguiente.sku == "VAR-038"


def test_se_recuerda_para_el_siguiente_pedido_y_otro_pedido_conserva_el_suyo(
    g, cemex, robledo, insumos
):
    varilla, _ = insumos
    otro = _pedido(g, cemex, robledo, insumos)  # emitido antes, con la varilla en «VAR-38»
    pedido = _pedido(g, cemex, robledo, insumos)
    skus.recordar(cemex, varilla, "m3", "VAR-38")

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    assert skus.recordado(cemex, varilla, "m3") == "VAR-038"
    assert _skus(otro)["Varilla corrugada"] == ["VAR-38", "VAR-38"]
    assert _skus(pedido)["Varilla corrugada"] == ["VAR-038", "VAR-038"]


def test_con_su_unidad_renombrada_en_el_catalogo_se_recuerda_con_el_nombre_de_hoy(
    g, cemex, robledo
):
    """El pedido pidió la varilla en PZA y después el catálogo renombró PZA a PIEZA: la corrección
    se recuerda en PIEZA, con que la lee el siguiente pedido nuevo, y no en el nombre que el pedido
    copió al crearse."""
    varilla, _, pza = varilla_en_ton_con_pza(g)
    requisitar(g, (g.muros(1), "ACE-038", "10", pza))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(varilla, D("95"), pza)])
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    con_sku(pedido, varilla, "VAR-38")
    unidades.renombrar(pza.del_catalogo, "PIEZA")

    _corregir(g, pedido, "Varilla corrugada", "VAR-038")

    requisitar(g, (g.muros(2), "ACE-038", "10", pza))
    (siguiente,) = pedidos.propuesta(g.obra, cemex)
    assert (siguiente.unidad, siguiente.sku) == ("PIEZA", "VAR-038")


def test_corregir_a_vacio_no_borra_lo_recordado(g, cemex, robledo, insumos):
    varilla, _ = insumos
    pedido = _pedido(g, cemex, robledo, insumos)
    skus.recordar(cemex, varilla, "m3", "VAR-38")

    _corregir(g, pedido, "Varilla corrugada", "")

    assert _skus(pedido)["Varilla corrugada"] == ["", ""]
    assert skus.recordado(cemex, varilla, "m3") == "VAR-38"


def test_en_la_bolsa_no_se_recuerda_nada(g, cemex, robledo, insumos):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    pedido = _pedido(g, cemex, robledo, insumos)
    pedido.renglones.filter(articulo=guantes).update(sku="GU-10")

    _corregir(g, pedido, "Guantes de carnaza", "GU-11")

    assert _skus(pedido)["Guantes de carnaza"] == ["GU-11"]
    assert not SkuRecordado.objects.exists()
    # Control: la varilla del mismo pedido sí se recuerda.
    _corregir(g, pedido, "Varilla corrugada", "VAR-038")
    assert list(SkuRecordado.objects.values_list("sku", flat=True)) == ["VAR-038"]
