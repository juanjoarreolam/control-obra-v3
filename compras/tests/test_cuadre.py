"""El cuadre de un pedido: lo pedido, lo recibido, lo facturado y lo pagado, con IVA, y las
diferencias que marca (#456).

El pedido de las pruebas, a María Rosales (el emisor de los XML de `compras.tests.cfdis`) y a
nombre de la Constructora Obra Demo (su receptor): cemento a 215.37 el bulto con IVA de 16 %,
arena a 433.335 el m3 con IVA de 0 % y, de la bolsa, guantes a 18.57 el par con IVA de 16 %.
Las cuentas a mano de cada cifra van junto a la prueba.
"""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cfdi.estatus import CANCELADO, NO_ENCONTRADO, VIGENTE
from compras import (
    bolsa,
    cuadre,
    devoluciones,
    empresas,
    facturas,
    pagos,
    pedidos,
    recepciones,
    requisiciones,
)
from compras.models import Comprobante, Pedido, SituacionDeLaFactura, TipoDeComprobante
from compras.tests import test_recepciones as base
from compras.tests.cfdis import (
    EMISOR,
    OTRO_EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    uuid_del_egreso,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

g, almacenista, foto = base.g, base.almacenista, base.foto


@pytest.fixture
def admin(g):
    return crear_administrador()


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def rosales(admin, demo, g):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de la Obra
    Demo."""
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=g.obra)


def _pedido(g, proveedor, empresa, *, cemento="10", arena="3", guantes="12"):
    """El pedido de cemento (16 %), arena (0 %) y guantes de la bolsa (16 %), con estas
    cantidades. Con las de omisión, 4,056.79 con IVA: 2,153.70 + 344.59, 1,300.01 y
    222.84 + 35.65."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave, cantidad in (("MAT-CEM", cemento), ("MAT-ARE", arena)):
        requisiciones.agregar(
            requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), motivo="Prueba"
        )
    requisiciones.enviar(g.residente, requisicion)
    de_cemento = requisicion.renglones.get(insumo=g.insumo("MAT-CEM"))
    de_arena = requisicion.renglones.get(insumo=g.insumo("MAT-ARE"))
    de_guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D(guantes))
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        [
            pedidos.Renglon(de_cemento, D(cemento), D("215.37")),
            pedidos.Renglon(de_arena, D(arena), D("433.335"), tasa_de_iva=0),
            pedidos.Renglon(de_guantes, D(guantes), D("18.57")),
        ],
    )


def _renglones(pedido):
    """Sus renglones de cemento, arena y guantes."""
    return (
        pedido.renglones.get(descripcion__icontains="cemento"),
        pedido.renglones.get(descripcion__icontains="arena"),
        pedido.renglones.get(articulo__isnull=False),
    )


def _subir(admin, *contenidos: bytes):
    resultados = facturas.subir(admin, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    for resultado in resultados:
        assert resultado.que_paso == facturas.QuePaso.NUEVA, resultado
    return [r.comprobante for r in resultados]


def _ligar(g, admin, pedido, *contenidos: bytes):
    subidas = _subir(admin, *contenidos)
    for factura in subidas:
        facturas.ligar(g.compras, factura, pedido)
    return subidas


def _pagar(contabilidad, pedido, monto: str):
    pagos.registrar(
        contabilidad, pedido, fecha=timezone.localdate(), monto=D(monto), referencia="SPEI"
    )


# Las cuatro cifras.


def test_las_cuatro_cifras_con_lo_recibido_por_renglon_y_al_centavo(
    g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    cemento, arena, guantes = _renglones(pedido)
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {cemento: D("7"), arena: D("1"), guantes: D("13")},  # un par de más
        ficha_de_la_foto=foto(pedido),
        directo_al_frente=[arena],
    )
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(renglon=cemento): D("2")}, motivo="Rotos"
    )
    _ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"), factura_por(2, "800.00", "0"))
    _pagar(contabilidad, pedido, "1000.00")

    del_pedido = cuadre.de(pedido)

    # Pedido, de lo que sigue pedido (los 2 bultos devueltos volvieron a por pedir):
    #   cemento 8 × 215.37 = 1,722.96 + 275.67 de IVA; arena 3 × 433.335 = 1,300.01;
    #   guantes 12 × 18.57 = 222.84 + 35.65 = 3,557.13.
    # Recibido, por renglón: (recibido - devuelto) × precio al centavo, más su IVA al centavo:
    #   cemento 5 × 215.37 = 1,076.85 + 172.30; arena 1 × 433.335 = 433.34; guantes (los 13)
    #   241.41 + 38.63 = 1,962.53 (sin redondear cada renglón saldría 1,962.52).
    # Facturado: 1,740.00 + 800.00.
    assert (
        del_pedido.pedido,
        del_pedido.recibido,
        del_pedido.facturado,
        del_pedido.pagado,
    ) == (D("3557.13"), D("1962.53"), D("2540.00"), D("1000.00"))


def test_un_pedido_recibido_completo_da_exactamente_su_total(
    g, almacenista, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo, cemento="7")
    cemento, arena, guantes = _renglones(pedido)
    # El cemento en dos recepciones: redondeada cada una, sumarían un centavo más
    # (861.48 + 137.84 y 646.11 + 103.38).
    recepciones.recibir(
        almacenista, pedido, {cemento: D("4"), arena: D("3")}, ficha_de_la_foto=foto(pedido)
    )
    recepciones.recibir(
        almacenista, pedido, {cemento: D("3"), guantes: D("12")}, ficha_de_la_foto=foto(pedido)
    )

    del_pedido = cuadre.de(pedido)

    # 7 × 215.37 = 1,507.59 + 241.21; 1,300.01; 222.84 + 35.65.
    assert del_pedido.recibido == del_pedido.pedido == D("3307.30")


# Las diferencias.

FACTURADO_SOBRE_PEDIDO = cuadre.TipoDeDiferencia.FACTURADO_SOBRE_PEDIDO
FACTURADO_SOBRE_RECIBIDO = cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO
PAGADO_SOBRE_FACTURADO = cuadre.TipoDeDiferencia.PAGADO_SOBRE_FACTURADO


def _diferencias(pedido) -> list[tuple]:
    return [(d.tipo, d.monto) for d in cuadre.de(pedido).diferencias]


def _recibir_el_cemento(almacenista, pedido, foto):
    """Llegan los 10 bultos y nada más: lo recibido es 2,153.70 + 344.59 = 2,498.29."""
    cemento, _, _ = _renglones(pedido)
    recepciones.recibir(almacenista, pedido, {cemento: D("10")}, ficha_de_la_foto=foto(pedido))


def test_marca_lo_facturado_que_rebasa_lo_recibido_aunque_no_rebase_el_pedido(
    g, admin, almacenista, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)  # 4,056.79
    _recibir_el_cemento(almacenista, pedido, foto)
    _ligar(g, admin, pedido, factura_por(1, "2155.00", "344.80"))  # 2,499.80

    # 1.51 sobre lo recibido; 1,556.99 bajo el pedido no se marca.
    assert _diferencias(pedido) == [(FACTURADO_SOBRE_RECIBIDO, D("1.51"))]


def test_lo_facturado_hasta_un_peso_sobre_el_pedido_y_lo_recibido_no_se_marca_un_centavo_mas_si(
    g, admin, almacenista, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    cemento, arena, guantes = _renglones(pedido)
    recepciones.recibir(
        almacenista,
        pedido,
        {cemento: D("10"), arena: D("3"), guantes: D("12")},
        ficha_de_la_foto=foto(pedido),
    )  # lo recibido es el pedido: 2,498.29 + 1,300.01 + 258.49 = 4,056.79
    _ligar(g, admin, pedido, factura_por(1, "3498.10", "559.69"))  # 4,057.79

    assert _diferencias(pedido) == []

    _ligar(g, admin, pedido, factura_por(2, "0.01", "0"))

    assert _diferencias(pedido) == [
        (FACTURADO_SOBRE_PEDIDO, D("1.01")),
        (FACTURADO_SOBRE_RECIBIDO, D("1.01")),
    ]


def test_lo_pagado_hasta_un_peso_sobre_lo_facturado_no_se_marca_un_centavo_mas_si(
    g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    _recibir_el_cemento(almacenista, pedido, foto)
    _ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))  # 1,740.00
    _pagar(contabilidad, pedido, "1741.00")

    # Lo facturado queda bajo el pedido y bajo lo recibido: eso no se marca.
    assert _diferencias(pedido) == []

    _pagar(contabilidad, pedido, "0.01")

    assert _diferencias(pedido) == [(PAGADO_SOBRE_FACTURADO, D("1.01"))]


def test_sin_facturas_ligadas_dice_sin_factura_y_no_marca_nada_aunque_tenga_pagos(
    g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    _pagar(contabilidad, pedido, "500.00")

    sin_facturas = cuadre.de(pedido)

    assert (sin_facturas.sin_factura, sin_facturas.diferencias) == (True, [])

    _ligar(g, admin, pedido, factura_por(1, "250.00", "40.00"))  # 290.00

    con_una = cuadre.de(pedido)
    assert (con_una.sin_factura, con_una.facturado) == (False, D("290.00"))
    # Aún no llega nada: lo facturado también rebasa lo recibido.
    assert [(d.tipo, d.monto) for d in con_una.diferencias] == [
        (FACTURADO_SOBRE_RECIBIDO, D("290.00")),
        (PAGADO_SOBRE_FACTURADO, D("210.00")),
    ]


def test_con_retencion_el_importe_con_iva_va_contra_el_pedido_y_lo_recibido_y_el_total_contra_los_pagos(  # noqa: E501
    g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    _recibir_el_cemento(almacenista, pedido, foto)  # 2,498.29
    # Importe con IVA 2,499.80; total del CFDI, sin los 26.94 retenidos, 2,472.86.
    _ligar(g, admin, pedido, factura_por(1, "2155.00", "344.80", retenido="26.94"))
    _pagar(contabilidad, pedido, "2472.86")

    del_pedido = cuadre.de(pedido)

    assert (del_pedido.facturado, del_pedido.total_de_las_facturas) == (
        D("2499.80"),
        D("2472.86"),
    )
    # Pagar el total del CFDI no es pagar de más; el importe sí rebasa lo recibido.
    assert _diferencias(pedido) == [(FACTURADO_SOBRE_RECIBIDO, D("1.51"))]

    _pagar(contabilidad, pedido, "8.75")  # 2,481.61: aún bajo el importe con IVA

    assert _diferencias(pedido) == [
        (FACTURADO_SOBRE_RECIBIDO, D("1.51")),
        (PAGADO_SOBRE_FACTURADO, D("8.75")),
    ]


def test_de_cada_factura_va_contra_el_pedido_lo_que_consume_con_sus_impuestos_locales(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)  # 4,056.79
    # Sin subtotal ni IVA: todo su total es un traslado local.
    (sin_subtotal,) = _subir(admin, factura_por(1, "0.00", "0.00", locales=("4056.79", "0.00")))
    assert (sin_subtotal.importe_con_iva, sin_subtotal.total) == (D("0.00"), D("4056.79"))

    quedaria = cuadre.como_quedaria(pedido, mas=[sin_subtotal])
    assert (quedaria.facturado, quedaria.falta_por_facturar) == (D("4056.79"), D("0.00"))

    facturas.ligar(g.compras, sin_subtotal, pedido)
    del_pedido = cuadre.de(pedido)
    assert (del_pedido.facturado, del_pedido.falta_por_facturar) == (D("4056.79"), D("0.00"))
    assert cuadre.faltas_por_facturar([pedido]) == {pedido.pk: D("0.00")}

    # 1,000.00 + 160.00 de IVA: con hospedaje de 30.00 (traslado local) consume 1,190.00; con
    # cinco al millar de 5.00 (retención local), su importe con IVA, 1,160.00, aunque cobre menos.
    _ligar(
        g,
        admin,
        pedido,
        factura_por(2, "1000.00", "160.00", locales=("30.00", "0.00")),
        factura_por(3, "1000.00", "160.00", locales=("0.00", "5.00")),
    )

    del_pedido = cuadre.de(pedido)
    assert (del_pedido.facturado, del_pedido.total_de_las_facturas) == (
        D("6406.79"),  # 4,056.79 + 1,190.00 + 1,160.00
        D("6401.79"),  # 4,056.79 + 1,190.00 + 1,155.00
    )
    assert _diferencias(pedido)[0] == (FACTURADO_SOBRE_PEDIDO, D("2350.00"))


def test_el_egreso_resta_de_lo_facturado_con_la_regla_con_que_la_factura_consume(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)  # 4,056.79
    # 1,000.00 + 160.00 de IVA en las dos: con hospedaje de 30.00 (traslado local) consume
    # 1,190.00; con cinco al millar de 5.00 (retención local), su importe con IVA, 1,160.00.
    con_hospedaje, con_retencion = _ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1000.00", "160.00", locales=("30.00", "0.00")),
        factura_por(2, "1000.00", "160.00", locales=("0.00", "5.00")),
    )
    assert cuadre.de(pedido).facturado == D("2350.00")

    # Cada una acreditada completa por un egreso con sus mismos impuestos locales.
    nota, _ = _subir(
        admin,
        egreso_por(
            1, "1000.00", "160.00", (("01", con_hospedaje.uuid),), locales=("30.00", "0.00")
        ),
        egreso_por(2, "1000.00", "160.00", (("01", con_retencion.uuid),), locales=("0.00", "5.00")),
    )

    del_pedido = cuadre.de(pedido)
    assert (nota.importe_con_iva, nota.total) == (D("1160.00"), D("1190.00"))
    assert (del_pedido.facturado, del_pedido.lo_que_restan_los_egresos) == (
        D("0.00"),
        D("2350.00"),
    )
    assert (del_pedido.total_de_las_facturas, del_pedido.falta_por_facturar) == (
        D("0.00"),
        D("4056.79"),
    )
    assert cuadre.facturado([pedido]) == {pedido.pk: D("0.00")}
    # Sin la de la retención, su egreso dejaría de restar lo mismo que ella consumía.
    quedaria = cuadre.como_quedaria(pedido, menos=[con_retencion])
    assert [c.importe for c in quedaria.dejan_de_restar] == [D("-1160.00")]
    assert quedaria.facturado == D("0.00")
    sin_la_del_hospedaje = cuadre.como_quedaria(pedido, menos=[con_hospedaje])
    assert [c.importe for c in sin_la_del_hospedaje.dejan_de_restar] == [D("-1190.00")]

    # La que la repone, igual a la primera, deja lo facturado en lo que ella consume.
    _ligar(g, admin, pedido, factura_por(3, "1000.00", "160.00", locales=("30.00", "0.00")))

    assert cuadre.de(pedido).facturado == D("1190.00")


def test_una_factura_en_otra_moneda_se_lista_pero_no_entra_a_las_sumas_ni_se_compara(
    g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    en_pesos, en_dolares = _ligar(
        g,
        admin,
        pedido,
        factura_por(1, "250.00", "40.00"),  # 290.00
        factura_por(2, "5000.00", "800.00", moneda="USD"),
    )
    _pagar(contabilidad, pedido, "1000.00")

    del_pedido = cuadre.de(pedido)

    assert del_pedido.facturas == [en_pesos, en_dolares]
    assert del_pedido.en_otra_moneda == [en_dolares]
    assert (del_pedido.facturado, del_pedido.total_de_las_facturas) == (D("290.00"), D("290.00"))
    # Contra lo recibido (nada aún) y lo pagado, solo los 290.00 en pesos.
    assert [(d.tipo, d.monto) for d in del_pedido.diferencias] == [
        (FACTURADO_SOBRE_RECIBIDO, D("290.00")),
        (PAGADO_SOBRE_FACTURADO, D("710.00")),
    ]


def test_con_solo_una_factura_en_otra_moneda_dice_sin_factura(
    g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    (en_dolares,) = _ligar(g, admin, pedido, factura_por(1, "5000.00", "800.00", moneda="USD"))
    _pagar(contabilidad, pedido, "1000.00")

    del_pedido = cuadre.de(pedido)

    assert (del_pedido.sin_factura, del_pedido.en_otra_moneda, del_pedido.diferencias) == (
        True,
        [en_dolares],
        [],
    )


# Los egresos (#457): restan de lo facturado si todas las facturas que relacionan están ligadas
# al mismo pedido.


def test_el_cierre_con_faltante_con_su_nota_de_credito_queda_sin_diferencia(
    g, admin, almacenista, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    cemento, arena, guantes = _renglones(pedido)
    recepciones.recibir(
        almacenista,
        pedido,
        {cemento: D("10"), arena: D("3"), guantes: D("7")},
        ficha_de_la_foto=foto(pedido),
    )
    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no tiene guantes")
    # La factura de todo lo pedido: 3,676.55 + 380.24 = 4,056.79.
    (factura,) = _ligar(g, admin, pedido, factura_por(1, "3676.55", "380.24"))

    # Sin la nota de crédito, lo facturado rebasa por los 5 pares que no llegaron: el pedido
    # quedó en lo recibido, 2,498.29 + 1,300.01 + 7 × 18.57 = 129.99 + 20.80 = 3,949.09.
    assert _diferencias(pedido) == [
        (FACTURADO_SOBRE_PEDIDO, D("107.70")),
        (FACTURADO_SOBRE_RECIBIDO, D("107.70")),
    ]

    # La nota de crédito por los 5 pares: 92.85 + 14.86 = 107.71.
    (nota,) = _subir(admin, egreso_por(1, "92.85", "14.86", (("01", factura.uuid),)))

    del_pedido = cuadre.de(pedido)
    assert del_pedido.egresos == [nota]
    assert (del_pedido.pedido, del_pedido.recibido, del_pedido.facturado) == (
        D("3949.09"),
        D("3949.09"),
        D("3949.08"),
    )
    assert del_pedido.diferencias == []


def test_el_anticipo_en_tres_comprobantes_da_el_total_del_pedido(
    g, admin, almacenista, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)  # 4,056.79
    cemento, arena, guantes = _renglones(pedido)
    recepciones.recibir(
        almacenista,
        pedido,
        {cemento: D("10"), arena: D("3"), guantes: D("12")},
        ficha_de_la_foto=foto(pedido),
    )
    # La factura del anticipo, 1,000.00 + 160.00, y la de todo lo pedido, 3,676.55 + 380.24, que
    # relaciona el anticipo con 07 (y no lo sustituye).
    _, de_todo = _ligar(
        g,
        admin,
        pedido,
        factura_por(1, "1000.00", "160.00"),
        factura_por(2, "3676.55", "380.24", relaciona=(("07", uuid_de_la_factura(1)),)),
    )

    assert _diferencias(pedido) == [
        (FACTURADO_SOBRE_PEDIDO, D("1160.00")),
        (FACTURADO_SOBRE_RECIBIDO, D("1160.00")),
    ]

    # El egreso que aplica el anticipo a la factura de todo, también con 07.
    _subir(admin, egreso_por(1, "1000.00", "160.00", (("07", de_todo.uuid),)))

    del_pedido = cuadre.de(pedido)
    assert del_pedido.facturado == del_pedido.pedido == D("4056.79")
    assert del_pedido.diferencias == []


def test_del_egreso_va_su_importe_con_iva_contra_lo_recibido_y_su_total_contra_los_pagos(
    g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    _recibir_el_cemento(almacenista, pedido, foto)  # 2,498.29
    # La factura: 2,500.00 + 400.00 = 2,900.00; sin los 31.25 retenidos, 2,868.75.
    (factura,) = _ligar(g, admin, pedido, factura_por(1, "2500.00", "400.00", retenido="31.25"))
    # La devolución: 345.00 + 55.20 = 400.20; sin los 4.31 retenidos, 395.89.
    _subir(admin, egreso_por(1, "345.00", "55.20", (("03", factura.uuid),), retenido="4.31"))
    _pagar(contabilidad, pedido, "2472.86")  # 2,868.75 - 395.89

    del_pedido = cuadre.de(pedido)

    assert (del_pedido.facturado, del_pedido.total_de_las_facturas) == (
        D("2499.80"),
        D("2472.86"),
    )
    assert _diferencias(pedido) == [(FACTURADO_SOBRE_RECIBIDO, D("1.51"))]

    _pagar(contabilidad, pedido, "1.01")

    assert _diferencias(pedido) == [
        (FACTURADO_SOBRE_RECIBIDO, D("1.51")),
        (PAGADO_SOBRE_FACTURADO, D("1.01")),
    ]


def test_un_egreso_con_facturas_de_dos_pedidos_sin_ligar_sin_subir_o_en_dolares_no_resta(
    g, admin, demo, rosales, archivos_en_memoria
):
    uno = _pedido(g, rosales, demo)
    otro = _pedido(g, rosales, demo, cemento="5")
    (del_uno,) = _ligar(g, admin, uno, factura_por(1, "1000.00", "160.00"))  # 1,160.00
    (del_otro,) = _ligar(g, admin, otro, factura_por(2, "500.00", "80.00"))  # 580.00
    (sin_ligar,) = _subir(admin, factura_por(3, "200.00", "32.00"))  # 232.00
    _subir(
        admin,
        # 116.00, 58.00 y 11.60, cada uno con una factura del primer pedido y otra que no.
        egreso_por(1, "100.00", "16.00", (("01", del_uno.uuid), ("01", del_otro.uuid))),
        egreso_por(2, "50.00", "8.00", (("01", del_uno.uuid), ("03", sin_ligar.uuid))),
        egreso_por(3, "10.00", "1.60", (("01", del_uno.uuid), ("01", uuid_de_la_factura(9)))),
        # Y uno en dólares, aunque solo relacione la del primer pedido: no se suma a los pesos.
        egreso_por(4, "5.00", "0.80", (("01", del_uno.uuid),), moneda="USD"),
    )

    assert cuadre.facturado([uno, otro]) == {uno.pk: D("1160.00"), otro.pk: D("580.00")}
    assert (cuadre.de(uno).facturado, cuadre.de(otro).facturado) == (D("1160.00"), D("580.00"))
    assert cuadre.de(uno).egresos_que_restan == []
    # Ninguno resta: los tres primeros no tienen pedido del que restar, y la bandeja no los lista
    # entre los que restan.
    egresos = Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO)
    assert _restan_de(egresos) == {}

    # Control: al ligar al mismo pedido la que faltaba, su egreso resta: 1,160.00 + 232.00 - 58.00.
    facturas.ligar(g.compras, sin_ligar, uno)

    assert cuadre.facturado([uno, otro]) == {uno.pk: D("1334.00"), otro.pk: D("580.00")}
    assert [e.folio for e in cuadre.de(uno).egresos_que_restan] == ["2"]
    assert _restan_de(egresos) == {egresos.get(folio="2").pk: uno}


# Las sustituidas (#457): otra factura la relaciona con 04.


def test_una_ligada_deja_de_contar_cuando_se_liga_la_que_la_sustituye_aunque_siga_vigente(
    g, admin, contabilidad, demo, rosales, archivos_en_memoria
):
    pedido = _pedido(g, rosales, demo)
    # Llega primero la que la sustituye, 2,000.00 + 320.00: la sustituida aún no está.
    (nueva,) = _subir(
        admin,
        factura_por(
            2,
            "2000.00",
            "320.00",
            fecha="2026-10-25T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
    )
    # Luego la sustituida, 2,500.00 + 400.00, ligada al pedido; el SAT la reporta vigente. (Con
    # la nueva guardada, `facturas.ligar` ya no la liga, #481: se liga por debajo.)
    (vieja,) = _subir(admin, factura_por(1, "2500.00", "400.00", fecha="2026-10-20T10:00:00"))
    Comprobante.objects.filter(pk=vieja.pk).update(
        situacion=SituacionDeLaFactura.LIGADA,
        pedido=pedido,
        estado="Vigente",
        consultado_en=timezone.now(),
    )
    _pagar(contabilidad, pedido, "500.00")

    del_pedido = cuadre.de(pedido)

    # Mientras la que la sustituye sigue por ligar, la ligada cuenta (ADR 0035).
    assert [(f, f.sustituida) for f in del_pedido.facturas] == [(vieja, False)]
    assert (del_pedido.facturado, del_pedido.sin_factura) == (D("2900.00"), False)

    # Ligada la que la sustituye, cuenta ella sola. Un egreso que la relaciona con 04 no
    # la sustituye: solo otra factura (y este no resta, porque relaciona otra sin subir).
    facturas.ligar(g.compras, nueva, pedido)
    _subir(
        admin,
        egreso_por(1, "100.00", "16.00", (("04", nueva.uuid), ("01", uuid_de_la_factura(9)))),
    )

    del_pedido = cuadre.de(pedido)
    assert [(f, f.sustituida) for f in del_pedido.facturas] == [(vieja, True), (nueva, False)]
    assert (del_pedido.facturado, del_pedido.sin_factura) == (D("2320.00"), False)


# La regla de la sustitución vive en Python (`la_sustituye`, que lee `con_sustituta`) y en la base
# (`sustituida`, para filtrar y anotar): de cada factura, las dos dicen lo mismo.


def _sustituidas():
    """De cada factura guardada, por su folio, si está sustituida: en Python y en la base."""
    guardadas = Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA).order_by("pk")
    en_python = {f.folio: f.sustituida for f in cuadre.con_sustituta(guardadas)}
    en_la_base = dict(guardadas.annotate(s=cuadre.sustituida()).values_list("folio", "s"))
    return en_python, en_la_base


@pytest.mark.parametrize(
    ("ligadas", "cambio", "sustituida"),
    [
        ({"1", "2"}, "", True),
        ({"1"}, "", False),
        (set(), "", True),
        ({"2"}, "", True),
        ({"1", "2"}, "otro_emisor", False),
        ({"1", "2"}, "otra_empresa", False),
        ({"1", "2"}, "cancelada", False),
        ({"1", "2"}, "no_encontrada", False),
    ],
    ids=[
        "las-dos-ligadas",
        "la-que-la-sustituye-por-ligar",
        "las-dos-por-ligar",
        "solo-la-que-la-sustituye-ligada",
        "de-otro-emisor",
        "de-otra-empresa",
        "la-que-la-sustituye-cancelada",
        "la-que-la-sustituye-no-encontrada",
    ],
)
def test_la_base_y_python_dicen_lo_mismo_de_que_factura_esta_sustituida(
    g, admin, demo, rosales, archivos_en_memoria, ligadas, cambio, sustituida
):
    # A2 relaciona a A1 con 04; las dos llegan por ligar.
    pedido = _pedido(g, rosales, demo)
    _subir(
        admin,
        factura_por(1, "2500.00", "400.00", fecha="2026-10-20T10:00:00"),
        factura_por(
            2,
            "2000.00",
            "320.00",
            fecha="2026-10-25T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
    )
    guardadas = Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA)
    guardadas.filter(folio__in=ligadas).update(situacion=SituacionDeLaFactura.LIGADA, pedido=pedido)
    if cambio == "otro_emisor":
        guardadas.filter(folio="2").update(rfc_emisor=OTRO_EMISOR)
    elif cambio == "otra_empresa":
        otra = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
        guardadas.filter(folio="2").update(empresa=otra)
    elif cambio:
        estado = {"cancelada": CANCELADO, "no_encontrada": NO_ENCONTRADO}[cambio]
        guardadas.filter(folio="2").update(estado=estado, consultado_en=timezone.now())

    en_python, en_la_base = _sustituidas()

    assert en_python == {"1": sustituida, "2": False}
    assert en_la_base == en_python


def test_la_factura_que_se_relaciona_a_si_misma_no_se_sustituye_tampoco_en_la_base(
    g, admin, demo, rosales, archivos_en_memoria
):
    # A1, ligada, dice sustituirse a sí misma: sigue contando.
    pedido = _pedido(g, rosales, demo)
    (rara,) = _subir(
        admin, factura_por(1, "2500.00", "400.00", relaciona=(("04", uuid_de_la_factura(1)),))
    )
    Comprobante.objects.filter(pk=rara.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
    )

    en_python, en_la_base = _sustituidas()

    assert en_python == {"1": False}
    assert en_la_base == en_python
    assert cuadre.de(pedido).facturado == D("2900.00")


def test_los_egresos_y_las_sustituidas_de_varios_pedidos_salen_en_un_numero_fijo_de_consultas(
    g, admin, demo, rosales, archivos_en_memoria
):
    folios, pedidos = iter(range(1, 100)), []

    def agregar(cuantos: int):
        """Pedidos con una factura sustituida, la que la sustituye (que se liga sola) y un egreso
        de esta: 1,044.00 - 116.00."""
        for _ in range(cuantos):
            pedido = _pedido(g, rosales, demo)
            (vieja,) = _ligar(g, admin, pedido, factura_por(next(folios), "1000.00", "160.00"))
            folio = next(folios)
            _subir(
                admin,
                factura_por(folio, "900.00", "144.00", relaciona=(("04", vieja.uuid),)),
                egreso_por(folio, "100.00", "16.00", (("01", uuid_de_la_factura(folio)),)),
            )
            pedidos.append(pedido)

    def consultas(cuantos: int) -> int:
        with CaptureQueriesContext(connection) as hechas:
            cuadres = cuadre.de_varios(pedidos)
            facturado = cuadre.facturado(pedidos)
        # Control: cada uno con su sustituida fuera y su egreso restando.
        assert [c.facturado for c in cuadres.values()] == [D("928.00")] * cuantos
        assert list(facturado.values()) == [D("928.00")] * cuantos
        return len(hechas)

    agregar(2)
    con_2 = consultas(2)
    agregar(3)

    assert consultas(5) == con_2


# El egreso que sustituye a otro egreso (#718): lo relaciona con 04 y acredita lo que acreditaba.
#
# A1, de 2,500.00 + 400.00 = 2,900.00, ligada al pedido de las pruebas, sin nada recibido; el
# egreso 88, del 4 nov, de 100.00 + 16.00 = 116.00, relaciona A1; el 89, del 6 nov, de 50.00 +
# 8.00 = 58.00, relaciona A1 y sustituye al 88. Con los dos restando, 2,726.00; solo el 88,
# 2,784.00; solo el 89, 2,842.00; ninguno, 2,900.00.


def _con_a1(g, admin, demo, rosales):
    """El pedido de las pruebas, con A1 ligada."""
    pedido = _pedido(g, rosales, demo)
    (a1,) = _ligar(g, admin, pedido, factura_por(1, "2500.00", "400.00"))
    return pedido, a1


def _el_88(a1) -> bytes:
    return egreso_por(88, "100.00", "16.00", (("01", a1.uuid),))


def _el_89(acredita) -> bytes:
    """Acredita la factura `acredita` y sustituye al 88."""
    return egreso_por(
        89,
        "50.00",
        "8.00",
        (("01", acredita.uuid), ("04", uuid_del_egreso(88))),
        fecha="2026-11-06T10:15:00",
    )


def _el_90() -> bytes:
    """De 20.00 + 3.20 = 23.20: solo relaciona al 88, al que sustituye."""
    return egreso_por(90, "20.00", "3.20", (("04", uuid_del_egreso(88)),))


def _en_el_sat(uuid: str, estado: str):
    """El SAT reporta así («Vigente», «Cancelado») al comprobante `uuid`, ya consultado."""
    Comprobante.objects.filter(uuid=uuid).update(estado=estado, consultado_en=timezone.now())


def _por_que_no_restan(pedido) -> list[tuple[str, str | None]]:
    """Lo que el bloque «Cuadre» dice de cada egreso: su folio y por qué no resta (None: resta)."""
    return [
        (e.folio, motivo and motivo.label)
        for e, motivo in cuadre.de(pedido).egresos_y_por_que_no_restan
    ]


def _restan_de(egresos) -> dict:
    """De `egresos`, los que la bandeja de facturas dice que restan, por su pk, con el pedido del
    que restan (`cuadre.de_su_pedido`, sin motivo para no restar)."""
    return {pk: d.pedido for pk, d in cuadre.de_su_pedido(egresos).items() if d.no_resta is None}


def _restan() -> dict:
    """Los egresos que la bandeja de facturas dice que restan, por su folio, con el pedido del que
    restan."""
    egresos = Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO)
    return {egresos.get(pk=pk).folio: p for pk, p in _restan_de(egresos).items()}


def test_si_el_sustituido_nunca_se_sube_resta_el_que_lo_sustituye(
    g, admin, demo, rosales, archivos_en_memoria
):
    """Como cuando el script del SAT baja solo los vigentes: el 88, ya cancelado, no llega."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_89(a1))

    assert cuadre.de(pedido).facturado == D("2842.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2842.00")}
    assert _por_que_no_restan(pedido) == [("89", None)]
    assert _restan() == {"89": pedido}


def test_llega_el_egreso_que_sustituye_a_otro_y_el_sustituido_deja_de_restar_aunque_siga_vigente(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1))
    # Control: solo el 88, resta como cualquiera.
    assert cuadre.de(pedido).facturado == D("2784.00")
    assert _restan() == {"88": pedido}

    _subir(admin, _el_89(a1))
    _en_el_sat(uuid_del_egreso(88), VIGENTE)

    assert cuadre.de(pedido).facturado == D("2842.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2842.00")}
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("89", None),
    ]
    assert _restan() == {"89": pedido}


def test_el_sustituido_que_el_sat_cancela_sigue_sin_restar_y_dice_que_esta_cancelado(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1), _el_89(a1))
    _en_el_sat(uuid_del_egreso(88), CANCELADO)

    assert cuadre.de(pedido).facturado == D("2842.00")
    assert _por_que_no_restan(pedido) == [("88", "no resta: está cancelado"), ("89", None)]
    assert _restan() == {"89": pedido}


def test_el_sustituido_que_llega_despues_del_que_lo_sustituye_ya_no_resta(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_89(a1))
    assert cuadre.de(pedido).facturado == D("2842.00")  # control: el 89 ya resta

    _subir(admin, _el_88(a1))

    assert cuadre.de(pedido).facturado == D("2842.00")
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("89", None),
    ]
    assert _restan() == {"89": pedido}


def test_si_el_sat_cancela_al_que_sustituye_el_sustituido_vuelve_a_restar(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1), _el_89(a1))
    _en_el_sat(uuid_del_egreso(89), CANCELADO)
    _en_el_sat(uuid_del_egreso(88), VIGENTE)

    assert cuadre.de(pedido).facturado == D("2784.00")
    assert _por_que_no_restan(pedido) == [("88", None), ("89", "no resta: está cancelado")]
    assert _restan() == {"88": pedido}


def test_el_egreso_que_solo_relaciona_al_que_sustituye_resta_del_pedido_de_ese(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1), _el_90())

    assert cuadre.de(pedido).facturado == D("2876.80")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2876.80")}
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("90", None),
    ]
    assert _restan() == {"90": pedido}


def test_el_que_hereda_no_cuenta_lo_que_sustituye_el_sustituido(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 88 sustituye a su vez a un egreso 87 que no se subió: el 90 hereda solo A1."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(
        admin,
        egreso_por(88, "100.00", "16.00", (("01", a1.uuid), ("04", uuid_del_egreso(87)))),
        _el_90(),
    )

    assert cuadre.de(pedido).facturado == D("2876.80")
    assert _restan() == {"90": pedido}


def test_el_egreso_que_solo_relaciona_a_uno_sin_subir_no_resta(
    g, admin, demo, rosales, archivos_en_memoria
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_90())

    del_pedido = cuadre.de(pedido)
    assert (del_pedido.facturado, del_pedido.sin_factura) == (D("2900.00"), False)
    assert _por_que_no_restan(pedido) == []
    assert _restan() == {}

    # Control: al subir el 88, el 90 resta en su lugar.
    _subir(admin, _el_88(a1))

    assert cuadre.de(pedido).facturado == D("2876.80")
    assert _restan() == {"90": pedido}


def test_un_egreso_que_relaciona_con_04_una_factura_por_ligar_no_resta(
    g, admin, demo, rosales, archivos_en_memoria
):
    """Solo se deja de contar lo que relaciona con 04 y no es una factura guardada: una factura
    por ligar sigue contando, y el egreso no tiene pedido del que restar."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    (por_ligar,) = _subir(admin, factura_por(2, "300.00", "48.00"))
    _subir(admin, egreso_por(91, "10.00", "1.60", (("01", a1.uuid), ("04", por_ligar.uuid))))

    assert cuadre.de(pedido).facturado == D("2900.00")
    assert _restan() == {}

    # Control: ligada al mismo pedido, el egreso resta: 2,900.00 + 348.00 - 11.60.
    facturas.ligar(g.compras, por_ligar, pedido)

    assert cuadre.de(pedido).facturado == D("3236.40")
    assert _restan() == {"91": pedido}


def test_el_que_sustituye_con_facturas_propias_no_hereda_las_del_sustituido(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 88 relaciona A1 y una factura por ligar, así que no resta; el 89 relaciona A1 y
    sustituye al 88: resta por A1, la suya. Si heredara también la por ligar del 88, se quedaría
    sin pedido del que restar."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    (por_ligar,) = _subir(admin, factura_por(2, "300.00", "48.00"))
    _subir(admin, egreso_por(88, "100.00", "16.00", (("01", a1.uuid), ("01", por_ligar.uuid))))
    # Control: el 88 solo no resta de ningún pedido.
    assert cuadre.de(pedido).facturado == D("2900.00")
    assert _restan() == {}

    _subir(admin, _el_89(a1))

    assert cuadre.de(pedido).facturado == D("2842.00")
    assert _por_que_no_restan(pedido) == [("89", None)]
    assert _restan() == {"89": pedido}


def test_una_factura_que_relaciona_con_04_a_un_egreso_no_lo_sustituye(
    g, admin, demo, rosales, archivos_en_memoria
):
    """Solo otro egreso sustituye a un egreso: una factura que relaciona al 88 con 04 lo deja
    restando."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1))
    _subir(admin, factura_por(3, "300.00", "48.00", relaciona=(("04", uuid_del_egreso(88)),)))

    assert cuadre.de(pedido).facturado == D("2784.00")
    assert _por_que_no_restan(pedido) == [("88", None)]
    assert _restan() == {"88": pedido}

    # Control: el egreso 90, que lo relaciona con 04, sí lo sustituye.
    _subir(admin, _el_90())

    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("90", None),
    ]


def test_restan_contesta_por_el_que_hereda_aunque_no_le_pasen_al_sustituido(
    g, admin, demo, rosales, archivos_en_memoria
):
    """`cuadre.de_su_pedido` dice de cada egreso que le pasan de qué pedido resta, venga o no en la
    lista el egreso al que sustituye: el 90, que solo relaciona al 88, resta del pedido de ese."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    el_88, el_90 = _subir(admin, _el_88(a1), _el_90())

    assert _restan_de([el_90]) == {el_90.pk: pedido}
    # Control: con los dos, lo mismo; el 88, sustituido, no resta.
    assert _restan_de([el_88, el_90]) == {el_90.pk: pedido}


def test_el_que_solo_sustituye_hereda_lo_que_el_sustituido_acreditaba_con_04(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 88 relaciona A1 con 04 y la acredita, porque A1 es una factura guardada; un egreso 90
    de 100.00 + 16.00 = 116.00, como el 88, solo lo sustituye: hereda A1 con la misma regla y
    resta en su lugar."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, egreso_por(88, "100.00", "16.00", (("04", a1.uuid),)))
    # Control: el 88 solo resta como cualquiera.
    assert cuadre.de(pedido).facturado == D("2784.00")
    assert _restan() == {"88": pedido}

    _subir(admin, egreso_por(90, "100.00", "16.00", (("04", uuid_del_egreso(88)),)))

    assert cuadre.de(pedido).facturado == D("2784.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2784.00")}
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("90", None),
    ]
    assert _restan() == {"90": pedido}


def test_en_una_cadena_de_egresos_que_solo_sustituyen_resta_el_ultimo(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 90 solo sustituye al 88, y un egreso 92, del 8 nov, de 100.00 + 16.00 = 116.00, solo
    sustituye al 90: hereda lo que acreditaba el 90, que heredaba A1 del 88, y resta él solo."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1), _el_90())
    # Control: sin el 92, resta el 90: 2,900.00 - 23.20.
    assert cuadre.de(pedido).facturado == D("2876.80")

    (el_92,) = _subir(
        admin,
        egreso_por(
            92, "100.00", "16.00", (("04", uuid_del_egreso(90)),), fecha="2026-11-08T10:15:00"
        ),
    )

    assert cuadre.de(pedido).facturado == D("2784.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2784.00")}
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("90", "no resta: lo sustituye otro egreso"),
        ("92", None),
    ]
    assert _restan() == {"92": pedido}
    # Y si a `cuadre.de_su_pedido` le pasan solo el 92, sin el 90 ni el 88, también.
    assert _restan_de([el_92]) == {el_92.pk: pedido}


# La misma cadena cuando el SAT cancela un eslabón (#743): manda la cadena. El sustituido no vuelve
# a restar mientras alguno de los que van después de él, directo o por la cadena, siga vigente; si
# todos los de después están cancelados, resta el vigente más cercano al final. El 88 y el 92 son
# de 116.00: «Facturado» no distingue cuál resta, lo dicen el bloque y la bandeja.

SUSTITUIDO = "no resta: lo sustituye otro egreso"
ESTA_CANCELADO = "no resta: está cancelado"


def _el_92() -> bytes:
    """Del 8 nov, de 100.00 + 16.00 = 116.00: solo relaciona al 90, al que sustituye."""
    return egreso_por(
        92, "100.00", "16.00", (("04", uuid_del_egreso(90)),), fecha="2026-11-08T10:15:00"
    )


def _la_cadena(g, admin, demo, rosales, *, cancelados=()):
    """El pedido con A1, el 88, el 90 y el 92, con el SAT reportando cancelados a los de
    `cancelados` (sus folios) y vigentes a los demás."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    egresos = _subir(admin, _el_88(a1), _el_90(), _el_92())
    for folio in (88, 90, 92):
        _en_el_sat(uuid_del_egreso(folio), CANCELADO if folio in cancelados else VIGENTE)
    return pedido, *egresos


@pytest.mark.parametrize(
    ("cancelados", "que_dice"),
    [
        ((90,), [("88", SUSTITUIDO), ("90", ESTA_CANCELADO), ("92", None)]),
        ((90, 88), [("88", ESTA_CANCELADO), ("90", ESTA_CANCELADO), ("92", None)]),
        ((), [("88", SUSTITUIDO), ("90", SUSTITUIDO), ("92", None)]),  # control
    ],
)
def test_el_sustituido_no_vuelve_a_restar_mientras_alguien_despues_de_el_en_la_cadena_siga_vigente(
    g, admin, demo, rosales, archivos_en_memoria, cancelados, que_dice
):
    """Con el 90 cancelado, el 88 no vuelve a restar: el 92, vigente, lo sustituye por la cadena.
    Si restaran los dos, 2,900.00 - 116.00 - 116.00 = 2,668.00."""
    pedido, *_ = _la_cadena(g, admin, demo, rosales, cancelados=cancelados)

    assert cuadre.de(pedido).facturado == D("2784.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2784.00")}
    assert _por_que_no_restan(pedido) == que_dice
    assert _restan() == {"92": pedido}


@pytest.mark.parametrize(
    ("cancelados", "facturado", "que_dice", "resta"),
    [
        # 2,900.00 - 23.20.
        ((92,), D("2876.80"), [("88", SUSTITUIDO), ("90", None), ("92", ESTA_CANCELADO)], "90"),
        # 2,900.00 - 116.00.
        (
            (92, 90),
            D("2784.00"),
            [("88", None), ("90", ESTA_CANCELADO), ("92", ESTA_CANCELADO)],
            "88",
        ),
    ],
)
def test_con_todos_los_de_despues_cancelados_resta_el_vigente_mas_cercano_al_final(
    g, admin, demo, rosales, archivos_en_memoria, cancelados, facturado, que_dice, resta
):
    """El último eslabón cancelado sale en el bloque con su motivo, como un egreso solo."""
    pedido, *_ = _la_cadena(g, admin, demo, rosales, cancelados=cancelados)

    assert cuadre.de(pedido).facturado == facturado
    assert cuadre.facturado([pedido]) == {pedido.pk: facturado}
    assert _por_que_no_restan(pedido) == que_dice
    assert _restan() == {resta: pedido}


def test_restan_sigue_la_cadena_hacia_adelante_aunque_no_le_pasen_a_los_de_despues(
    g, admin, demo, rosales, archivos_en_memoria
):
    """Con el 90 cancelado, `cuadre.de_su_pedido` dice lo mismo que el bloque con solo el 92 (que
    resta) o solo el 88 (que no: lo sustituye el 92, que no le pasaron)."""
    pedido, el_88, _, el_92 = _la_cadena(g, admin, demo, rosales, cancelados=(90,))

    assert _restan_de([el_92]) == {el_92.pk: pedido}
    assert _restan_de([el_88]) == {}

    # Control: con el 92 también cancelado, el 88 vuelve a restar.
    _en_el_sat(uuid_del_egreso(92), CANCELADO)

    assert _restan_de([el_88]) == {el_88.pk: pedido}


@pytest.mark.parametrize("cancelado", [90, 92])
def test_con_un_eslabon_cancelado_el_cuadre_hace_las_mismas_consultas_que_sin_cancelaciones(
    g, admin, demo, rosales, archivos_en_memoria, cancelado
):
    pedido, *_ = _la_cadena(g, admin, demo, rosales)

    def consultas(facturado: D) -> int:
        leido = Pedido.objects.get(pk=pedido.pk)  # sin sus renglones precargados, cada vez
        with CaptureQueriesContext(connection) as hechas:
            del_pedido = cuadre.de(leido)
            de_varios = cuadre.facturado([leido])
            restan = _restan_de(Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO))
        assert (del_pedido.facturado, de_varios) == (facturado, {pedido.pk: facturado})
        assert list(restan.values()) == [pedido]
        return len(hechas)

    sin_cancelaciones = consultas(D("2784.00"))
    _en_el_sat(uuid_del_egreso(cancelado), CANCELADO)

    # Con el 90 cancelado resta el 92; con el 92, el 90: 2,900.00 - 23.20.
    assert consultas({90: D("2784.00"), 92: D("2876.80")}[cancelado]) == sin_cancelaciones


def test_el_egreso_en_dolares_que_sustituye_a_otro_lo_deja_sin_restar_y_tampoco_resta(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 89 llega en dólares: sustituye al 88 aunque él no reste, por no ser en pesos, como una
    factura sustituida por otra en dólares."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1))
    # Control: el 88 solo resta.
    assert cuadre.de(pedido).facturado == D("2784.00")

    _subir(
        admin,
        egreso_por(
            89,
            "50.00",
            "8.00",
            (("01", a1.uuid), ("04", uuid_del_egreso(88))),
            fecha="2026-11-06T10:15:00",
            moneda="USD",
        ),
    )

    assert cuadre.de(pedido).facturado == D("2900.00")
    assert cuadre.facturado([pedido]) == {pedido.pk: D("2900.00")}
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("89", "no resta: no es en pesos"),
    ]
    assert _restan() == {}


def test_una_cadena_de_egresos_que_vuelve_sobre_si_misma_no_se_queda_leyendo(
    g, admin, demo, rosales, archivos_en_memoria
):
    """El 90 sustituye al 88 y a un egreso 92, que solo sustituye al 90: lo que relacionan
    llega de fuera y puede dar la vuelta. Los tres quedan sustituidos y ninguno resta."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _, el_90 = _subir(
        admin,
        _el_88(a1),
        egreso_por(90, "20.00", "3.20", (("04", uuid_del_egreso(88)), ("04", uuid_del_egreso(92)))),
    )
    # Control: sin el 92, el 90 hereda A1 del 88 y resta: 2,900.00 - 23.20.
    assert cuadre.de(pedido).facturado == D("2876.80")

    (el_92,) = _subir(admin, egreso_por(92, "10.00", "1.60", (("04", uuid_del_egreso(90)),)))

    assert cuadre.de(pedido).facturado == D("2900.00")
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("90", "no resta: lo sustituye otro egreso"),
        ("92", "no resta: lo sustituye otro egreso"),
    ]
    assert _restan_de([el_92, el_90]) == {}


@pytest.mark.parametrize(
    ("pagado", "diferencias"),
    [
        (
            "2900.00",
            [(FACTURADO_SOBRE_RECIBIDO, D("2842.00")), (PAGADO_SOBRE_FACTURADO, D("58.00"))],
        ),
        ("2842.00", [(FACTURADO_SOBRE_RECIBIDO, D("2842.00"))]),
        ("2843.00", [(FACTURADO_SOBRE_RECIBIDO, D("2842.00"))]),  # hasta un peso
        (
            "2843.01",
            [(FACTURADO_SOBRE_RECIBIDO, D("2842.00")), (PAGADO_SOBRE_FACTURADO, D("1.01"))],
        ),
    ],
)
def test_la_diferencia_de_pago_de_mas_sale_con_lo_que_de_verdad_se_acredito(
    g, admin, contabilidad, demo, rosales, archivos_en_memoria, pagado, diferencias
):
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    _subir(admin, _el_88(a1), _el_89(a1))
    _en_el_sat(uuid_del_egreso(88), CANCELADO)
    _pagar(contabilidad, pedido, pagado)

    assert _diferencias(pedido) == diferencias


@pytest.mark.parametrize(
    ("acredita_el_89", "facturado", "del_89"),
    [
        ("A1", D("2668.00"), "no resta: acredita facturas que ya no cuentan"),
        ("A2", D("2610.00"), None),  # control: 2,668.00 - 58.00
    ],
)
def test_el_que_sustituye_a_otro_egreso_sigue_las_reglas_de_cualquier_egreso(
    g, admin, demo, rosales, archivos_en_memoria, acredita_el_89, facturado, del_89
):
    """A2, de 2,300.00 + 368.00 = 2,668.00, sustituye a A1 y se liga sola."""
    pedido, a1 = _con_a1(g, admin, demo, rosales)
    (a2,) = _subir(admin, factura_por(2, "2300.00", "368.00", relaciona=(("04", a1.uuid),)))
    _subir(admin, _el_88(a1), _el_89({"A1": a1, "A2": a2}[acredita_el_89]))

    assert [(f.folio_mostrado, f.sustituida) for f in cuadre.de(pedido).facturas] == [
        ("A1", True),
        ("A2", False),
    ]
    assert cuadre.de(pedido).facturado == facturado
    assert _por_que_no_restan(pedido) == [
        ("88", "no resta: lo sustituye otro egreso"),
        ("89", del_89),
    ]


@pytest.mark.parametrize(
    ("acredita_tambien_la_factura", "importe", "facturado"),
    [
        (True, ("50.00", "8.00"), D("1102.00")),  # 1,160.00 - 58.00
        (False, ("20.00", "3.20"), D("1136.80")),  # solo relaciona al que sustituye: hereda
    ],
)
def test_los_egresos_que_sustituyen_a_otros_de_varios_pedidos_salen_en_un_numero_fijo_de_consultas(
    g, admin, demo, rosales, archivos_en_memoria, acredita_tambien_la_factura, importe, facturado
):
    folios, pedidos = iter(range(1, 100)), []

    def agregar(cuantos: int):
        """Pedidos con una factura de 1,000.00 + 160.00 = 1,160.00, un egreso de 116.00 que la
        acredita y otro que lo sustituye."""
        for _ in range(cuantos):
            pedido = _pedido(g, rosales, demo)
            (factura,) = _ligar(g, admin, pedido, factura_por(next(folios), "1000.00", "160.00"))
            sustituido = next(folios)
            _subir(admin, egreso_por(sustituido, "100.00", "16.00", (("01", factura.uuid),)))
            # Control: sin el que lo sustituye, 1,160.00 - 116.00.
            assert cuadre.de(pedido).facturado == D("1044.00")
            relaciona = (("04", uuid_del_egreso(sustituido)),)
            if acredita_tambien_la_factura:
                relaciona = (("01", factura.uuid), *relaciona)
            _subir(admin, egreso_por(next(folios), *importe, relaciona))
            pedidos.append(pedido)

    def consultas(cuantos: int) -> int:
        with CaptureQueriesContext(connection) as hechas:
            cuadres = cuadre.de_varios(pedidos)
            del_pedido = cuadre.facturado(pedidos)
            restan = _restan_de(Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO))
        assert [c.facturado for c in cuadres.values()] == [facturado] * cuantos
        assert list(del_pedido.values()) == [facturado] * cuantos
        assert sorted(p.pk for p in restan.values()) == sorted(p.pk for p in pedidos)
        return len(hechas)

    agregar(2)
    con_2 = consultas(2)
    agregar(3)

    assert consultas(5) == con_2


@pytest.mark.parametrize("cancela_el_de_en_medio", [False, True])
def test_las_cadenas_de_egresos_de_varios_pedidos_salen_en_un_numero_fijo_de_consultas(
    g, admin, demo, rosales, archivos_en_memoria, cancela_el_de_en_medio
):
    folios, pedidos, ultimos = iter(range(1, 100)), [], []

    def agregar(cuantos: int):
        """Pedidos con una factura de 1,000.00 + 160.00 = 1,160.00, un egreso de 116.00 que la
        acredita, otro de 23.20 que solo lo sustituye y uno de 11.60 que solo sustituye a ese; con
        `cancela_el_de_en_medio`, el SAT reporta cancelado al de 23.20 (#743)."""
        for _ in range(cuantos):
            pedido = _pedido(g, rosales, demo)
            (factura,) = _ligar(g, admin, pedido, factura_por(next(folios), "1000.00", "160.00"))
            primero, segundo, tercero = next(folios), next(folios), next(folios)
            ultimo = _subir(
                admin,
                egreso_por(primero, "100.00", "16.00", (("01", factura.uuid),)),
                egreso_por(segundo, "20.00", "3.20", (("04", uuid_del_egreso(primero)),)),
                egreso_por(tercero, "10.00", "1.60", (("04", uuid_del_egreso(segundo)),)),
            )[-1]
            if cancela_el_de_en_medio:
                _en_el_sat(uuid_del_egreso(segundo), CANCELADO)
            pedidos.append(pedido)
            ultimos.append(ultimo)

    def consultas(cuantos: int) -> int:
        with CaptureQueriesContext(connection) as hechas:
            cuadres = cuadre.de_varios(pedidos)
            del_pedido = cuadre.facturado(pedidos)
            # Solo los últimos: lo que heredan lo lee por la cadena.
            restan = _restan_de(ultimos)
        # Cada uno, 1,160.00 - 11.60: resta el último de su cadena, aunque el de en medio esté
        # cancelado.
        assert [c.facturado for c in cuadres.values()] == [D("1148.40")] * cuantos
        assert list(del_pedido.values()) == [D("1148.40")] * cuantos
        assert restan == {u.pk: p for u, p in zip(ultimos, pedidos, strict=True)}
        return len(hechas)

    agregar(2)
    con_2 = consultas(2)
    agregar(3)

    assert consultas(5) == con_2


# Cómo queda lo que falta, con un peso hacia los dos lados: la única regla de ese peso (spec #129).


@pytest.mark.parametrize(
    ("falta", "queda"),
    [
        ("-1160.00", cuadre.Queda.REBASA),
        ("-1.01", cuadre.Queda.REBASA),
        ("-1.00", cuadre.Queda.IGUAL),  # el borde de abajo
        ("-0.50", cuadre.Queda.IGUAL),
        ("0.00", cuadre.Queda.IGUAL),
        ("0.50", cuadre.Queda.IGUAL),
        ("1.00", cuadre.Queda.IGUAL),  # el de arriba
        ("1.01", cuadre.Queda.FALTA),
        ("2320.00", cuadre.Queda.FALTA),
    ],
)
def test_como_queda_es_igual_hasta_un_peso_hacia_los_dos_lados_con_los_bordes(falta, queda):
    assert cuadre.como_queda(D(falta)) == queda
