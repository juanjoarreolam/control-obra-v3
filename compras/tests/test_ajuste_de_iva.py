"""El ajuste de IVA de todo el pedido (spec #681, ticket #682): se guarda al crearlo, entra en su
IVA y su total, se rechaza si deja el IVA bajo cero o si el pedido no lleva IVA, y baja en
proporción al IVA calculado de lo que sigue pedido.

El caso base: R-1 pide cemento gris 4 bultos en Muros E1 y 6 en Muros E2; R-2 pide arena 0.8 m3 en
Muros E1. Cemex cotiza el cemento a 195 el bulto al 16 % y la arena a 380 el m3 al 0 %. El pedido
con todo: importes 780.00, 1,170.00 y 304.00 (suma 2,254.00); IVA calculado 124.80, 187.20 y 0.00
(suma 312.00). Con tasas mezcladas, medir el ajuste contra el importe sin IVA da otra cifra que
medirlo contra el IVA calculado.
"""

import dataclasses
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

import archivos
from compras import cotizaciones, devoluciones, empresas, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido, RenglonDeRequisicion
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision del ajuste"
SIN_IVA = "Un pedido sin IVA no lleva ajuste."
EN_NEGATIVO = "El ajuste deja el IVA del pedido en negativo."


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def foto(archivos_en_memoria):
    """Sube una foto de la remisión del pedido y devuelve su ficha."""

    def subir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    return subir


def _caso_base(g, cemex, *, e1="4", e2="6", arena=True):
    """R-1 (cemento en Muros E1 y E2) y, con `arena`, R-2 (arena 0.8 m3 en Muros E1), cotizadas
    por Cemex a 195 el bulto y 380 el m3."""
    requisitar(g, (g.muros(1), "MAT-CEM", e1), (g.muros(2), "MAT-CEM", e2))
    if arena:
        requisitar(g, (g.muros(1), "MAT-ARE", "0.8"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))],
    )


def _a_pedir(g, cemex, *, cemento=16, arena=0, solo=None):
    """La propuesta a Cemex con el cemento y la arena a esas tasas; con `solo`, solo los renglones
    de ese insumo."""
    tasas = {"MAT-CEM": cemento, "MAT-ARE": arena}
    return [
        dataclasses.replace(r, tasa_de_iva=tasas[r.fila.insumo.clave])
        for r in pedidos.propuesta(g.obra, cemex)
        if solo is None or r.fila.insumo.clave == solo
    ]


def _pedir(g, cemex, robledo, ajuste=None, *, quien=None, **opciones):
    extra = {} if ajuste is None else {"ajuste_de_iva": D(ajuste)}
    return pedidos.crear(
        quien or g.compras,
        g.obra,
        cemex,
        robledo,
        _a_pedir(g, cemex, **opciones),
        **extra,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _renglon(g, pedido, clave, edificio):
    return next(
        r
        for r in pedido.renglones.all()
        if r.renglon_de_requisicion.insumo.clave == clave
        and r.renglon_de_requisicion.partida == g.muros(edificio)
    )


def _cifras(pedido):
    pedido = Pedido.objects.get(pk=pedido.pk)
    return pedido.ajuste_de_iva_que_le_toca, pedido.iva, pedido.total


def _por_pedir(g):
    return sorted(
        (r.insumo.clave, r.partida.pk, r.por_pedir)
        for r in RenglonDeRequisicion.objects.filter(requisicion__obra=g.obra)
    )


# El ajuste se guarda con el pedido y entra en su IVA y su total.


@pytest.mark.parametrize(
    ("ajuste", "guardado", "iva", "total"),
    [
        ("12.50", D("12.50"), D("324.50"), D("2578.50")),
        ("-0.40", D("-0.40"), D("311.60"), D("2565.60")),
        (None, D("0"), D("312.00"), D("2566.00")),
    ],
)
def test_el_ajuste_de_iva_se_guarda_y_entra_en_el_iva_y_el_total(
    g, cemex, robledo, ajuste, guardado, iva, total
):
    _caso_base(g, cemex)

    pedido = _pedir(g, cemex, robledo, ajuste)

    pedido = Pedido.objects.get(pk=pedido.pk)
    assert pedido.ajuste_de_iva == guardado
    assert (pedido.subtotal, pedido.iva_calculado) == (D("2254.00"), D("312.00"))
    assert (pedido.iva, pedido.total) == (iva, total)


# El ajuste no deja el IVA del pedido bajo cero.


def test_un_ajuste_de_iva_que_deja_el_iva_en_cero_se_crea(g, cemex, robledo):
    _caso_base(g, cemex)

    pedido = _pedir(g, cemex, robledo, "-312.00")

    assert _cifras(pedido) == (D("-312.00"), D("0.00"), D("2254.00"))


def test_un_ajuste_de_iva_que_deja_el_iva_bajo_cero_no_crea_el_pedido(g, cemex, robledo):
    _caso_base(g, cemex)
    antes = _por_pedir(g)
    assert sorted(p for _, _, p in antes) == [D("0.8"), D("4"), D("6")]

    with pytest.raises(pedidos.PedidoRechazado, match=EN_NEGATIVO):
        _pedir(g, cemex, robledo, "-312.01")

    assert not Pedido.objects.exists()
    assert _por_pedir(g) == antes
    assert sorted(r.cantidad for r in pedidos.propuesta(g.obra, cemex)) == [
        D("0.8"),
        D("4"),
        D("6"),
    ]


# Un pedido sin IVA en sus renglones no lleva ajuste.


# Con un ajuste negativo se cumplen las dos reglas (sin IVA, y el IVA bajo cero): dice la de sin
# IVA, que es la que se corrige poniendo la tasa al insumo que la lleva.
@pytest.mark.parametrize("ajuste", ["1.00", "-1.00"])
def test_solo_la_arena_al_cero_por_ciento_no_lleva_ajuste_de_iva(g, cemex, robledo, ajuste):
    _caso_base(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match=SIN_IVA):
        _pedir(g, cemex, robledo, ajuste, solo="MAT-ARE")

    assert not Pedido.objects.exists()


def test_solo_la_arena_sin_ajuste_de_iva_si_se_crea(g, cemex, robledo):
    _caso_base(g, cemex)

    pedido = _pedir(g, cemex, robledo, "0", solo="MAT-ARE")

    assert _cifras(pedido) == (D("0.00"), D("0.00"), D("304.00"))


def test_cemento_y_arena_al_cero_por_ciento_no_llevan_ajuste_de_iva_ni_de_un_centavo(
    g, cemex, robledo
):
    _caso_base(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match=SIN_IVA):
        _pedir(g, cemex, robledo, "0.01", cemento=0, arena=0)

    assert not Pedido.objects.exists()


# El umbral se juzga con lo mayor entre lo pedido con IVA de 16 % por renglón, sin restar el ajuste,
# y el total que lleva el ajuste (ADR 0036): la arena al 0 % cuenta 304.00 + 48.64, y el pedido,
# 2,614.64 aunque su total con el ajuste de 12.50 sea 2,578.50 o con el de -1.00, 2,565.00.


@pytest.mark.parametrize(
    ("umbral", "ajuste", "estado", "folio"),
    [
        ("2614.64", "12.50", EstadoDePedido.EMITIDO, "CA-1"),
        ("2614.63", "12.50", EstadoDePedido.POR_AUTORIZAR, "Sin folio"),
        ("2578.50", "12.50", EstadoDePedido.POR_AUTORIZAR, "Sin folio"),
        ("2614.64", "-1.00", EstadoDePedido.EMITIDO, "CA-1"),
        ("2614.63", "-1.00", EstadoDePedido.POR_AUTORIZAR, "Sin folio"),
        # Con un ajuste que sube el total por encima, cuenta el total: 2,616.00.
        ("2616.00", "50.00", EstadoDePedido.EMITIDO, "CA-1"),
        ("2615.99", "50.00", EstadoDePedido.POR_AUTORIZAR, "Sin folio"),
    ],
)
def test_el_umbral_cuenta_el_16_por_ciento_y_no_resta_el_ajuste_de_iva(
    g, cemex, robledo, umbral, ajuste, estado, folio
):
    g.obra.umbral_de_autorizacion = D(umbral)
    g.obra.save()
    _caso_base(g, cemex)

    pedido = _pedir(g, cemex, robledo, ajuste)

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.folio) == (estado, folio)


# Cuando algo vuelve a quedar por pedir, el ajuste baja en proporción al IVA calculado de lo que
# sigue pedido.


def test_al_cerrar_con_faltante_el_cemento_de_e2_el_ajuste_de_iva_baja_con_el_iva_calculado(
    g, cemex, robledo, almacenista, foto
):
    _caso_base(g, cemex)
    pedido = _pedir(g, cemex, robledo, "12.50")
    llegan = {
        _renglon(g, pedido, "MAT-CEM", 1): D("4"),
        _renglon(g, pedido, "MAT-ARE", 1): D("0.8"),
    }

    recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido)

    # 12.50 × 124.80 ÷ 312.00. Contra el importe sin IVA: 12.50 × 1,084 ÷ 2,254 = 6.01, y el
    # total 1,214.81.
    assert _cifras(pedido) == (D("5.00"), D("129.80"), D("1213.80"))


def test_al_cerrar_con_faltante_la_arena_el_ajuste_de_iva_queda_completo(
    g, cemex, robledo, almacenista, foto
):
    _caso_base(g, cemex)
    pedido = _pedir(g, cemex, robledo, "12.50")
    llegan = {_renglon(g, pedido, "MAT-CEM", 1): D("4"), _renglon(g, pedido, "MAT-CEM", 2): D("6")}

    recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido)

    # La arena no lleva IVA: el IVA calculado no baja. Contra el importe saldría 2,272.81.
    assert _cifras(pedido) == (D("12.50"), D("324.50"), D("2274.50"))


def test_al_devolver_al_proveedor_el_cemento_de_e2_el_ajuste_de_iva_baja_con_el_iva_calculado(
    g, cemex, robledo, almacenista, foto
):
    _caso_base(g, cemex)
    pedido = _pedir(g, cemex, robledo, "12.50")
    e2 = _renglon(g, pedido, "MAT-CEM", 2)
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {r: r.cantidad for r in pedido.renglones.all()},
        ficha_de_la_foto=foto(pedido),
    )
    assert _cifras(pedido) == (D("12.50"), D("324.50"), D("2578.50"))
    (recibidos_de_e2,) = recepcion.renglones.filter(renglon=e2)

    devoluciones.devolver(almacenista, recepcion, {recibidos_de_e2: D("6")}, motivo="Rotos")

    assert _cifras(pedido) == (D("5.00"), D("129.80"), D("1213.80"))


def test_un_pedido_cancelado_queda_en_cero_con_su_ajuste_de_iva(g, cemex, robledo):
    _caso_base(g, cemex)
    pedido = _pedir(g, cemex, robledo, "12.50")

    pedidos.cancelar(g.compras, pedido, "Ya no")

    assert _cifras(pedido) == (D("0.00"), D("0.00"), D("0.00"))


def test_un_pedido_rechazado_queda_en_cero_con_su_ajuste_de_iva(g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("1000")
    g.obra.save()
    _caso_base(g, cemex)
    pedido = _pedir(g, cemex, robledo, "12.50")
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    assert _cifras(pedido) == (D("0.00"), D("0.00"), D("0.00"))


@pytest.mark.parametrize(
    ("ajuste", "le_toca", "iva", "total"),
    [
        # 0.25 × 31.20 ÷ 312.00 = 0.025: la mitad hacia arriba da 0.03 (al par o truncado, 0.02).
        ("0.25", D("0.03"), D("31.23"), D("226.23")),
        ("-0.25", D("-0.03"), D("31.17"), D("226.17")),
        # 0.21 × 31.20 ÷ 312.00 = 0.021, bajo la mitad: 0.02 (siempre hacia arriba, 0.03).
        ("0.21", D("0.02"), D("31.22"), D("226.22")),
        ("-0.21", D("-0.02"), D("31.18"), D("226.18")),
    ],
)
def test_el_ajuste_de_iva_que_toca_redondea_la_mitad_hacia_arriba_tambien_en_los_negativos(
    g, cemex, robledo, almacenista, foto, ajuste, le_toca, iva, total
):
    _caso_base(g, cemex, e1="1", e2="9", arena=False)
    pedido = _pedir(g, cemex, robledo, ajuste)
    e1 = _renglon(g, pedido, "MAT-CEM", 1)
    assert (e1.iva, _renglon(g, pedido, "MAT-CEM", 2).iva) == (D("31.20"), D("280.80"))

    recepciones.recibir(almacenista, pedido, {e1: D("1")}, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido)

    assert _cifras(pedido) == (le_toca, iva, total)


@pytest.mark.parametrize(("ajuste", "consultas"), [(None, 2), ("12.50", 3)])
def test_sin_ajuste_de_iva_el_total_no_lee_el_iva_calculado_al_crearlo(
    g, cemex, robledo, ajuste, consultas
):
    _caso_base(g, cemex)
    pedido = Pedido.objects.get(pk=_pedir(g, cemex, robledo, ajuste).pk)

    with CaptureQueriesContext(connection) as hechas:
        total = pedido.total

    # Sus renglones para el subtotal y el IVA calculado; con ajuste, otra vez para medirlo.
    assert total == {None: D("2566.00"), "12.50": D("2578.50")}[ajuste]
    assert len(hechas) == consultas


def test_la_misma_regla_da_el_ajuste_de_iva_de_cualquier_iva_calculado(g, cemex, robledo):
    # La que usará el cuadre con el IVA calculado de lo recibido.
    _caso_base(g, cemex)
    pedido = Pedido.objects.get(pk=_pedir(g, cemex, robledo, "12.50").pk)

    assert [
        pedido.ajuste_de_iva_para(D(iva)) for iva in ("124.80", "187.20", "312.00", "343.20")
    ] == [
        D("5.00"),
        D("7.50"),
        D("12.50"),
        D("13.75"),
    ]
