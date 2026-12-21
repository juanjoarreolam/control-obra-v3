"""La comparación por línea (spec #129, ticket #133): `compras.comparacion_por_linea`.

Los datos comunes (`compras.tests.facturas_con_conceptos`): la empresa Edificadora Cumbre (clave
PE), la obra Los Olmos y el proveedor Tubos y Conexiones Vértice. Los pedidos son de artículos de la
bolsa, cada uno una línea, en su orden; sus folios no son los del caso: las variables se llaman
así. Las facturas van en pesos, con sus conceptos al 16 % de IVA y sin descuento, salvo que el caso
diga otra cosa, y cada concepto trae un número de identificación que no es el SKU de nadie.

El PE-412, sin ligadas, al 16 % (lo que sigue pedido es lo emitido), con un subtotal de $9,360.00:

| L1 | Codo 90                     | 100 pz    | $10.00  | $1,000.00 |                  |
| L2 | Codo 90 largo               | 50 pz     | $10.00  | $500.00   |                  |
| L3 | Tubo PVC sanitario 4 pulg   | 10 tramo  | $180.00 | $1,800.00 |                  |
| L4 | Alambre recocido            | 50 kg     | $36.00  | $1,800.00 |                  |
| L5 | Tubo PVC hidráulico 4 pulg  | 20 tramo  | $150.00 | $3,000.00 | SKU «tub pvc 4»  |
| L6 | Alambre galvanizado         | 30 kg     | $42.00  | $1,260.00 | SKU «ALR-16»     |

Sus ligadas, solo en los casos que las nombran (`_ligadas_del_pe412`): BV-1394 (8 dic 10:00, el
alambre recocido de L4), BV-1380 (11:00, «Material varios» en empate entre L3 y L4), BV-1383
(12:00, una llave de paso sin línea), BV-1395 (13:00, 9 tramos de L3), BV-1396 (14:00, 1 tramo de
L3), BV-1397 (15:00, 10 tramos de L3 a $179.90) y BV-1398 (16:00, 12 tramos de L3, que la rebasan).
"""

import ast
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import (
    comparacion_por_linea,
    cuadre,
    facturas,
    lo_que_tiene_el_pedido,
    tabla_de_la_comparacion,
)
from compras.comparacion_por_linea import Marca, Pareja, PorQue
from compras.models import RenglonDePedido
from compras.tests.facturas_con_conceptos import EXENTO, Concepto, Escenario, Linea, en_la_app

pytestmark = pytest.mark.django_db

L1 = Linea("Codo 90", "100", "pz", "10.00")
L2 = Linea("Codo 90 largo", "50", "pz", "10.00")
L3 = Linea("Tubo PVC sanitario 4 pulg", "10", "tramo", "180.00")
L4 = Linea("Alambre recocido", "50", "kg", "36.00")
L5 = Linea("Tubo PVC hidráulico 4 pulg", "20", "tramo", "150.00", sku="tub pvc 4")
L6 = Linea("Alambre galvanizado", "30", "kg", "42.00", sku="ALR-16")


def pz(descripcion, cantidad, precio, **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "pz", "H87", **opciones)


def tramo(descripcion, cantidad, precio, **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "tramo", "XTU", **opciones)


def kg(descripcion, cantidad, precio, **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "kg", "KGM", **opciones)


def lote(descripcion, cantidad, precio, **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "lote", "XLT", **opciones)


def servicio(descripcion, precio, **opciones) -> Concepto:
    return Concepto(descripcion, "1", precio, "servicio", "E48", **opciones)


def anticipo(precio) -> Concepto:
    return Concepto("Anticipo 30 %", "1", precio, "", "ACT", clave="84111506")


CODO_PVC_4 = pz("CODO PVC 4", "100", "10.00")
CODOS_Y_COPLES = lote("Codos y coples", "1", "500.00")
MATERIAL_VARIOS = lote("Material varios", "1", "1800.00")
LLAVE_DE_PASO = pz("Llave de paso", "3", "145.00")


@pytest.fixture
def e(archivos_en_memoria):
    return Escenario(archivos_en_memoria)


@pytest.fixture
def pe412(e):
    return e.pedido(L1, L2, L3, L4, L5, L6)


_DEL_PE412 = {
    "BV-1394": (8, 10, [kg("Alambre recocido", "50", "36.00")]),
    "BV-1380": (8, 11, [MATERIAL_VARIOS]),
    "BV-1383": (8, 12, [pz('Llave de paso 1/2"', "3", "145.00")]),
    "BV-1395": (8, 13, [tramo("Tubo PVC sanitario", "9", "180.00")]),
    "BV-1396": (8, 14, [tramo("Tubo PVC sanitario", "1", "180.00")]),
    "BV-1397": (8, 15, [tramo("Tubo PVC", "10", "179.90")]),
    "BV-1398": (8, 16, [tramo("Tubo PVC sanitario", "12", "180.00")]),
}


def _ligadas_del_pe412(e, pe412, *folios: str) -> list:
    """Las ligadas del PE-412 que nombra el caso, cada una con su hora de ligar."""
    ligadas = []
    for folio in folios:
        dia, hora, conceptos = _DEL_PE412[folio]
        ligadas.append(e.ligar(e.factura(folio, *conceptos), pe412, en_la_app(dia, hora)))
    return ligadas


def _sola(e, pedido, *conceptos, folio="BV-1400"):
    """La comparación de `pedido` con sus ligadas y una factura sola, con esos conceptos, y la
    factura comparada, para quien ve costos (con la casilla de precio)."""
    factura = e.factura(folio, *conceptos)
    comparacion = comparacion_por_linea.de(pedido, [factura], ve_costos=True)
    return comparacion, comparacion.factura(factura.pk)


def _primero(e, pedido, concepto):
    """El concepto comparado de una factura sola de un concepto."""
    _, factura = _sola(e, pedido, concepto)
    [comparado] = factura.conceptos
    return comparado


def _pareja(concepto) -> tuple:
    """Sus líneas, por qué se formó la pareja y sus casillas (`_casillas`) o, sin ellas, el texto
    de su marca."""
    por_que = concepto.por_que.value if concepto.por_que else None
    dice = concepto.texto if concepto.casillas is None else _casillas(concepto)
    return [linea.numero for linea in concepto.lineas], por_que, dice


def _casillas(concepto) -> str:
    """El ícono de cada casilla, en su orden: SKU, cantidad y precio (la de precio, solo a quien
    ve costos). «— ◐ ✓»: el pedido no tiene SKU, la cantidad es parcial y el precio coincide."""
    casillas = concepto.casillas
    return " ".join(
        tabla_de_la_comparacion.ICONOS[c.estado]
        for c in (casillas.sku, casillas.cantidad, casillas.precio)
        if c is not None
    )


def _y_su_cantidad(concepto) -> tuple:
    """`_pareja` y lo que dice su casilla de cantidad, que distingue lo que «◐» no: la cantidad
    parcial, la que va en otra unidad y la que no se sabe cuánto le queda. Sin casillas, solo
    `_pareja`."""
    if concepto.casillas is None:
        return _pareja(concepto)
    return (*_pareja(concepto), concepto.casillas.cantidad.texto)


def _cifras(linea) -> tuple:
    """Ya facturado · esta factura · queda, cada una en cantidad e importe sin IVA."""
    return tuple(
        (cifras.cantidad, cifras.importe)
        for cifras in (linea.ya_facturado, linea.esta_factura, linea.queda)
    )


def _linea(comparacion, numero: int):
    return comparacion.lineas[numero - 1]


def _importes(linea) -> tuple:
    return linea.ya_facturado.importe, linea.esta_factura.importe, linea.queda.importe


# Cada paso de la regla empareja con su porqué, en orden fijo.


@pytest.mark.parametrize("numero", ["TUB-PVC-4", "TUB.PVC 4"])
def test_por_sku_con_el_numero_normalizado(e, pe412, numero):
    concepto = tramo('Tubo hidráulico 4"', "20", "150.00", numero=numero)

    assert _pareja(_primero(e, pe412, concepto)) == ([5], "por SKU", "✓ ✓ ✓")


def test_el_sku_va_antes_que_el_precio(e, pe412):
    # $10.00 es el precio de L1 y de L2.
    concepto = tramo('Tubo hidráulico 4"', "20", "10.00", numero="TUB-PVC-4")

    assert _pareja(_primero(e, pe412, concepto)) == ([5], "por SKU", "✓ ✓ ✗")


def test_un_numero_que_normalizado_es_otro_no_empareja_por_sku(e, pe412):
    concepto = tramo('Tubo hidráulico 4"', "20", "150.00", numero="TUB-PVC-04")

    comparado = _primero(e, pe412, concepto)

    assert ([linea.numero for linea in comparado.lineas], comparado.por_que) == ([5], PorQue.PRECIO)
    assert _casillas(comparado) == "✗ ✓ ✓"
    assert comparado.casillas.sku.texto == "TUB-PVC-04 contra tub pvc 4"


def test_por_precio(e, pe412):
    concepto = tramo("Tubo sanitario", "4", "180.00")

    assert _y_su_cantidad(_primero(e, pe412, concepto)) == (
        [3],
        "por precio",
        "— ◐ ✓",
        "4 de 10 tramo que quedan",
    )


@pytest.mark.parametrize(
    ("precio", "pareja"),
    [
        ("180.01", ([3], "por precio", "— ◐ ✓", "4 de 10 tramo que quedan")),
        ("180.02", ([], None, "no está en el pedido")),
    ],
)
def test_el_precio_a_un_centavo(e, pe412, precio, pareja):
    assert _y_su_cantidad(_primero(e, pe412, tramo("Tubo sanitario", "4", precio))) == pareja


def test_el_importe_elige_entre_las_que_dejo_el_precio(e, pe412):
    comparacion, factura = _sola(e, pe412, CODO_PVC_4)
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([1], "por importe", "— ✓ ✓")
    # No el grupo de L1 y L2, que daría la cantidad parcial contra 150 pz.
    assert concepto.pareja == Pareja.LINEA
    assert _cifras(_linea(comparacion, 1)) == ((0, 0), (100, D("1000.00")), (0, 0))


def test_por_importe_con_unidad_no_segura(e, pe412):
    comparacion, factura = _sola(e, pe412, CODOS_Y_COPLES)
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([2], "por importe", "— ◐ ◐")
    # Las dos cantidades a la vista: 1 lote y 50 pz.
    assert (concepto.cantidad, concepto.unidad) == (1, "lote")
    assert concepto.casillas.cantidad.texto == "dos cantidades (1 lote contra 50 pz)"
    assert _importes(_linea(comparacion, 2))[1:] == (D("500.00"), 0)


def test_por_cantidad_saltando_los_pasos_que_no_dejan_ninguna(e, pe412):
    # Ningún precio es $38.00 y ningún importe queda a $1 de $1,900.00. L2 también pide 50, pero
    # en pz, que no es una unidad segura contra kg.
    concepto = kg("Alambre recocido negro", "50", "38.00")

    assert _pareja(_primero(e, pe412, concepto)) == ([4], "por cantidad", "— ✓ ✗")


# La descripción solo desempata; el grupo, solo si tampoco ella deja una línea; si no, empate.


def test_la_descripcion_desempata_despues_de_los_cuatro_pasos(e, pe412):
    # El precio deja L1 y L2; ni el importe ni la cantidad eligen. L2 comparte «codo» y «largo».
    comparado = _primero(e, pe412, pz("Codo 90 largo", "25", "10.00"))

    assert _y_su_cantidad(comparado) == ([2], "por precio", "— ◐ ✓", "25 de 50 pz que quedan")


def test_la_descripcion_no_empareja_sola(e, pe412):
    comparado = _primero(e, pe412, pz("Codo 90 largo", "7", "12.00"))

    assert _pareja(comparado) == ([], None, "no está en el pedido")


def test_el_grupo_por_mismo_precio_y_unidad(e, pe412):
    # El precio deja L1 y L2, y las dos comparten solo «codo».
    comparacion, factura = _sola(e, pe412, pz("Codo PVC", "120", "10.00"))
    [concepto] = factura.conceptos

    assert concepto.pareja == Pareja.GRUPO
    assert _y_su_cantidad(concepto) == (
        [1, 2],
        "por precio",
        "— ◐ ✓",
        "120 de 150 pz que quedan",
    )
    assert _cifras(_linea(comparacion, 1))[1:] == ((100, D("1000.00")), (0, 0))
    assert _cifras(_linea(comparacion, 2))[1:] == ((20, D("200.00")), (30, D("300.00")))


def test_el_grupo_por_mismo_sku(e):
    pe419 = e.pedido(
        Linea("Cople 4 pulg", "10", "pz", "35.00", sku="CP-4"),
        Linea("Cople 4 pulg reforzado", "10", "pz", "40.00", sku="CP-4"),
    )

    comparacion, factura = _sola(e, pe419, pz("Cople", "20", "37.50", numero="CP-4"))
    [concepto] = factura.conceptos

    assert concepto.pareja == Pareja.GRUPO
    assert _pareja(concepto) == ([1, 2], "por SKU", "✓ ✓ ✓")
    assert _cifras(_linea(comparacion, 1))[1] == (10, D("350.00"))
    assert _cifras(_linea(comparacion, 2))[1] == (10, D("400.00"))


def test_el_empate_no_da_pareja(e, pe412):
    # El importe deja L3 y L4; la cantidad, la descripción y el grupo no eligen.
    comparacion, factura = _sola(e, pe412, MATERIAL_VARIOS)
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([], None, "puede ser de la línea 3 o de la 4")
    assert concepto.marca == Marca.PUEDE_SER_DE_VARIAS
    assert [linea.numero for linea in concepto.lineas_posibles] == [3, 4]
    assert (_importes(_linea(comparacion, 3))[1], _importes(_linea(comparacion, 4))[1]) == (0, 0)
    assert comparacion.no_estan_en_el_pedido == ()


def test_con_la_ligada_bv1394_el_importe_ya_deja_una_sola_linea(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1394")

    assert _pareja(_primero(e, pe412, MATERIAL_VARIOS)) == ([3], "por importe", "— ◐ ◐")


@pytest.fixture
def pe413(e):
    """L1 «Cemento gris 50 kg» y L2 «Cal hidratada», con la ligada BV-1391, que deja L1 en 0."""
    pedido = e.pedido(
        Linea("Cemento gris 50 kg", "100", "bulto", "230.00"),
        Linea("Cal hidratada", "40", "bulto", "95.00"),
    )
    cemento = Concepto("Cemento gris", "100", "230.00", "bulto", "H87")
    e.ligar(e.factura("BV-1391", cemento), pedido, en_la_app(8, 9))
    return pedido


def test_no_hay_pareja_por_descarte(e, pe413):
    # L2 es la única línea a la que le queda algo.
    comparado = _primero(e, pe413, Concepto("Arena", "3", "450.00", "m3", "MTQ"))

    assert _pareja(comparado) == ([], None, "no está en el pedido")


def test_no_hay_pareja_por_descarte_control(e, pe413):
    comparado = _primero(e, pe413, Concepto("Cal", "40", "96.00", "bulto", "H87"))

    assert _pareja(comparado) == ([2], "por cantidad", "— ✓ ✗")


# Una línea recibe sumados sus conceptos; los de una misma factura en ella se juzgan juntos.


@pytest.fixture
def pe414(e):
    return e.pedido(Linea("Cemento gris 50 kg", "188", "bulto", "230.00"))


def _bultos(*cuantos: str) -> list[Concepto]:
    return [Concepto("Cemento gris", n, "230.00", "bulto", "H87") for n in cuantos]


def _de_la_linea(linea) -> tuple:
    """«188, en 4 conceptos»: lo que le traen y cuántos conceptos."""
    return linea.esta_factura.cantidad, len(linea.conceptos_de_esta_factura)


def test_cuatro_conceptos_en_una_linea_suman_lo_que_le_queda(e, pe414):
    comparacion, factura = _sola(e, pe414, *_bultos("50", "50", "50", "38"), folio="BV-1320")
    l1 = _linea(comparacion, 1)

    assert [_pareja(c) for c in factura.conceptos] == [([1], "por precio", "— ✓ ✓")] * 4
    assert _de_la_linea(l1) == (188, 4)
    assert _cifras(l1) == ((0, 0), (188, D("43240.00")), (0, 0))


def test_tres_conceptos_que_no_llegan(e, pe414):
    comparacion, factura = _sola(e, pe414, *_bultos("50", "50", "50"), folio="BV-1320")
    l1 = _linea(comparacion, 1)

    assert [_casillas(c) for c in factura.conceptos] == ["— ◐ ✓"] * 3
    assert factura.conceptos[0].casillas.cantidad.texto == (
        "con los otros 2 conceptos de esta factura: 150 de 188 bulto que quedan"
    )
    assert _de_la_linea(l1) == (150, 3)
    assert _cifras(l1)[2] == (38, D("8740.00"))


def test_cinco_conceptos_que_rebasan(e, pe414):
    comparacion, factura = _sola(e, pe414, *_bultos("50", "50", "50", "38", "1"), folio="BV-1320")
    l1 = _linea(comparacion, 1)

    assert [_casillas(c) for c in factura.conceptos] == ["— ✗ ✓"] * 5
    assert factura.conceptos[4].casillas.cantidad.texto == (
        "con los otros 4 conceptos de esta factura: 189 y quedan 188 bulto: rebasa por 1"
    )
    assert _de_la_linea(l1) == (189, 5)
    assert _cifras(l1)[2] == (-1, D("-230.00"))


def test_en_dos_facturas_cada_una_se_juzga_contra_lo_que_le_dejo_la_anterior(e, pe414):
    bv1320 = e.factura("BV-1320", *_bultos("50", "50", "50"), emitida=en_la_app(3))
    bv1321 = e.factura("BV-1321", *_bultos("38"), emitida=en_la_app(4))

    comparacion = comparacion_por_linea.de(pe414, [bv1320, bv1321], ve_costos=True)

    assert _de_la_linea(_linea(comparacion, 1)) == (188, 4)
    assert [_y_su_cantidad(c)[2:] for c in comparacion.factura(bv1320.pk).conceptos] == [
        ("— ◐ ✓", "con los otros 2 conceptos de esta factura: 150 de 188 bulto que quedan")
    ] * 3
    [de_la_bv1321] = comparacion.factura(bv1321.pk).conceptos
    assert _casillas(de_la_bv1321) == "— ✓ ✓"
    assert de_la_bv1321.casillas.cantidad.texto == "lo que queda (38 bulto)"


# El concepto sin desglose cubre todas las líneas, solo si va solo, la regla no le da pareja y vale
# lo que le falta al pedido entero.


def _sin_desglose(importe: str) -> Concepto:
    return servicio("Materiales según pedido", importe)


_LO_QUE_LE_QUEDA_A_CADA_UNA = [
    (100, D("1000.00")),
    (50, D("500.00")),
    (10, D("1800.00")),
    (50, D("1800.00")),
    (20, D("3000.00")),
    (30, D("1260.00")),
]


def test_el_concepto_sin_desglose_cubre_las_seis_lineas(e, pe412):
    comparacion, factura = _sola(e, pe412, _sin_desglose("9360.00"), folio="BV-1312")
    [concepto] = factura.conceptos

    assert concepto.pareja == Pareja.SIN_DESGLOSE
    assert _pareja(concepto) == ([1, 2, 3, 4, 5, 6], None, "en el concepto sin desglose")
    assert [_cifras(linea)[1] for linea in comparacion.lineas] == _LO_QUE_LE_QUEDA_A_CADA_UNA
    assert [linea.queda.importe for linea in comparacion.lineas] == [0] * 6


@pytest.mark.parametrize(
    ("importe", "marca"),
    [
        ("9361.00", Marca.EN_EL_CONCEPTO_SIN_DESGLOSE),
        ("9359.00", Marca.EN_EL_CONCEPTO_SIN_DESGLOSE),
        ("9361.01", Marca.NO_ESTA_EN_EL_PEDIDO),
        ("9358.99", Marca.NO_ESTA_EN_EL_PEDIDO),
    ],
)
def test_el_borde_del_concepto_sin_desglose(e, pe412, importe, marca):
    assert _primero(e, pe412, _sin_desglose(importe)).marca == marca


def test_el_concepto_sin_desglose_va_solo(e, pe412):
    flete = servicio("Flete", "350.00")

    _, factura = _sola(e, pe412, _sin_desglose("9360.00"), flete, folio="BV-1312")

    assert [c.marca for c in factura.conceptos] == [Marca.NO_ESTA_EN_EL_PEDIDO] * 2


def test_el_concepto_sin_desglose_con_lo_ya_facturado(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1394")  # al PE-412 le faltan $7,560.00

    comparacion, factura = _sola(e, pe412, _sin_desglose("7560.00"))
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([1, 2, 3, 5, 6], None, "en el concepto sin desglose")
    assert _linea(comparacion, 4).esta_factura == comparacion_por_linea.Cifras(0, 0)
    assert _primero(e, pe412, _sin_desglose("9360.00")).marca == Marca.NO_ESTA_EN_EL_PEDIDO


@pytest.mark.parametrize(
    ("importe", "marca"),
    [
        # $1,000.00 + $500.00 - $360.00 + $1,800.00 + $3,000.00 + $1,260.00.
        ("7200.00", Marca.EN_EL_CONCEPTO_SIN_DESGLOSE),
        # La suma sin el negativo de L3.
        ("7560.00", Marca.NO_ESTA_EN_EL_PEDIDO),
    ],
)
def test_las_rebasadas_cuentan_en_negativo(e, pe412, importe, marca):
    _ligadas_del_pe412(e, pe412, "BV-1398")

    assert _primero(e, pe412, _sin_desglose(importe)).marca == marca


def test_el_anticipo_no_cuenta_para_el_unico_concepto(e, pe412):
    comparacion, factura = _sola(
        e, pe412, _sin_desglose("9360.00"), anticipo("500.00"), folio="BV-1312"
    )
    sin_desglose, el_anticipo = factura.conceptos

    assert _pareja(sin_desglose) == ([1, 2, 3, 4, 5, 6], None, "en el concepto sin desglose")
    assert [_cifras(linea)[1] for linea in comparacion.lineas] == _LO_QUE_LE_QUEDA_A_CADA_UNA
    assert el_anticipo.texto == "anticipo: no se compara por línea"


@pytest.fixture
def pe418(e):
    """L1 «Tubo PVC 4 pulg», 16 pz a $392.00, recibidas las 16 y devueltas 4, que dejaron de
    contar: sigue pedido 12 pz, $4,704.00."""
    pedido = e.pedido(Linea("Tubo PVC 4 pulg", "16", "pz", "392.00"))
    [renglon] = pedido.renglones.all()
    e.devolver(e.recibir(pedido, {renglon: "16"}), {renglon: "4"})
    return pedido


@pytest.mark.parametrize(
    ("importe", "pareja"),
    [
        ("4704.00", ([1], "por importe", "— ◐ ◐")),
        # Lo emitido.
        ("6272.00", ([], None, "no está en el pedido")),
    ],
)
def test_la_regla_va_antes_que_el_concepto_sin_desglose(e, pe418, importe, pareja):
    comparado = _primero(e, pe418, servicio("Material según pedido", importe))

    assert _pareja(comparado) == pareja
    assert comparado.pareja != Pareja.SIN_DESGLOSE


# El anticipo del proveedor, con 84111506 y ACT juntas, queda fuera de la regla.


def test_el_anticipo_no_se_compara_por_linea(e, pe412):
    # A L2 le quedan justo $500.00.
    comparacion, factura = _sola(e, pe412, anticipo("500.00"))
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([], None, "anticipo: no se compara por línea")
    assert concepto.es_anticipo is True
    assert _linea(comparacion, 2).esta_factura.importe == 0
    assert comparacion.no_estan_en_el_pedido == ()


@pytest.mark.parametrize(
    "concepto",
    [
        Concepto("Anticipo 30 %", "1", "500.00", "", "E48", clave="84111506"),
        Concepto("Instalación", "1", "500.00", "act", "ACT", clave="72102900"),
    ],
    ids=["84111506-con-E48", "ACT-sin-84111506"],
)
def test_con_solo_una_de_las_dos_claves_se_compara(e, pe412, concepto):
    assert _pareja(_primero(e, pe412, concepto)) == ([2], "por importe", "— ◐ ◐")


def test_un_anticipo_que_vale_el_pedido_entero_tampoco_es_sin_desglose(e, pe412):
    comparado = _primero(e, pe412, anticipo("9360.00"))

    assert (comparado.marca, comparado.pareja) == (Marca.ANTICIPO, Pareja.NINGUNA)


# Las cantidades se comparan solo en una unidad segura.

_SEGURAS = [
    ("PZA", "H87", "pieza"),
    ("PZA", "H87", "PZ"),
    ("PZA", "XBG", "PIEZA"),
    ("PZA", "H87", "Pza."),
    ("pieza", "H87", "PZA"),
    ("TON", "TNE", "TON NETA"),
    ("TON", "TNE", "t"),
    ("TON", "TNE", "tn"),
    ("TN", "TNE", "Tonelada"),
    ("KG", "KGM", "Kilogramo"),
    ("KG", "H87", "kg"),
    ("BULTO", "H87", "BT"),
    ("BULTO", "H87", "Bto"),
    ("rollo", "XRO", "ROL"),
    ("rollo", "XRO", "roll"),
    ("cubeta", "H87", "CUB"),
    ("cubeta", "H87", "cb"),
    ("CAJA", "XBX", "Caja"),
    ("TRAMO", "XTU", "tramo"),
    ("SACO", "H87", "sac"),
    ("M", "MTR", "m"),
    ("M2", "MTK", "m2"),
    ("M3", "MTQ", "m3"),
    ("LT", "LTR", "lt"),
    # El mismo texto normalizado.
    ("BULTO 25KG", "H87", "Bulto 25 kg"),
    # Con el texto vacío, por la clave de medida.
    ("KG", "KGM", ""),
    ("TON", "TNE", ""),
    ("M", "MTR", ""),
    ("M2", "MTK", ""),
    ("M3", "MTQ", ""),
    ("LT", "LTR", ""),
    # El texto decide sobre la clave.
    ("PZA", "KGM", "pieza"),
]

_NO_SEGURAS = [
    # Con el texto vacío, H87 y las de empaque solo cuentan por su texto.
    ("PZA", "H87", ""),
    ("KG", "H87", ""),
    ("TRAMO", "XTU", ""),
    ("CAJA", "XBX", ""),
    ("rollo", "XRO", ""),
    ("PZA", "XBG", ""),
    # El texto decide sobre la clave.
    ("KG", "KGM", "pieza"),
    ("BULTO", "H87", "bulto 25kg"),
    ("BULTO 25KG", "H87", "BULTO"),
    ("AJUSTE", "H87", "PIEZA"),
    # «ajuste» no es unidad.
    ("AJUSTE", "H87", "AJUSTE"),
    ("CAJA", "H87", "PIEZA"),
    ("rollo", "H87", "PIEZA"),
    ("PZA", "XTU", "TRAMO"),
    # No se convierte entre longitud, área y volumen.
    ("M", "MTK", ""),
    ("LT", "MTQ", ""),
]


def _pe415(e, unidad: str):
    return e.pedido(Linea("Material de prueba", "12", unidad, "100.00"))


@pytest.mark.parametrize(
    ("unidad", "pareja"),
    [(u, ([1], "por cantidad", "— ✓ ✗")) for u in _SEGURAS]
    + [(u, ([], None, "no está en el pedido")) for u in _NO_SEGURAS],
    ids=[f"{u[0]}<-{u[1]}-{u[2] or 'vacio'}" for u in _SEGURAS + _NO_SEGURAS],
)
def test_la_unidad_segura(e, unidad, pareja):
    de_la_linea, clave, texto = unidad
    # 12 a $105.00 = $1,260.00: ni el precio ni el importe emparejan.
    concepto = Concepto("Material de prueba", "12", "105.00", texto, clave)

    assert _pareja(_primero(e, _pe415(e, de_la_linea), concepto)) == pareja


@pytest.mark.parametrize(
    ("cantidad", "casillas"), [("12", "— ✓ ✓"), ("13", "— ✗ ✓")], ids=["12", "13"]
)
def test_el_precio_igual_vuelve_segura_la_unidad(e, cantidad, casillas):
    concepto = Concepto("Material de prueba", cantidad, "100.00", "TRAMO", "XTU")

    comparado = _primero(e, _pe415(e, "PZA"), concepto)

    assert (comparado.lineas[0].numero, comparado.por_que) == (1, PorQue.PRECIO)
    # Sin «dos cantidades»: la cantidad se juzga.
    assert _casillas(comparado) == casillas


def test_tramos_contra_piezas_se_comparan_por_importe(e):
    pe415 = _pe415(e, "PZA")

    comparacion, factura = _sola(e, pe415, Concepto("Material", "16", "75.00", "TRAMO", "XTU"))
    [concepto] = factura.conceptos

    assert _pareja(concepto) == ([1], "por importe", "— ◐ ◐")
    assert (concepto.cantidad, concepto.unidad) == (16, "TRAMO")
    assert concepto.casillas.cantidad.texto == "dos cantidades (16 TRAMO contra 12 PZA)"
    assert _importes(_linea(comparacion, 1))[1:] == (D("1200.00"), 0)
    # La línea dice las dos cantidades: los tramos no se suman a sus piezas.
    assert _linea(comparacion, 1).esta_factura.cantidad == 0
    assert _linea(comparacion, 1).esta_factura.otras == ((16, "TRAMO"),)


# Toneladas y kilogramos se convierten: 1 TNE = 1,000 KGM.


def _pe420(e, unidad="KG", cantidad="2000", precio="5.00"):
    return e.pedido(Linea("Varilla corrugada", cantidad, unidad, precio))


def test_toneladas_contra_kilos_por_importe(e):
    comparado = _primero(e, _pe420(e), Concepto("Varilla", "2", "5000.00", "", "TNE"))

    # El precio se compara tal cual, en la unidad de cada uno.
    assert _pareja(comparado) == ([1], "por importe", "— ✓ ✓")
    assert comparado.cantidad_en_la_linea == 2000


@pytest.mark.parametrize(
    ("clave", "pareja"),
    [
        ("TNE", ([1], "por cantidad", "— ✓ ✗")),
        ("H87", ([], None, "no está en el pedido")),
    ],
)
def test_toneladas_contra_kilos_por_cantidad(e, clave, pareja):
    assert _pareja(_primero(e, _pe420(e), Concepto("Varilla", "2", "5100.00", "", clave))) == pareja


def test_kilos_contra_toneladas(e):
    pe420 = _pe420(e, "TON", "2", "5000.00")

    comparado = _primero(e, pe420, Concepto("Varilla", "2000", "5.10", "", "KGM"))

    assert _pareja(comparado) == ([1], "por cantidad", "— ✓ ✗")
    assert comparado.cantidad_en_la_linea == 2


# La tolerancia del precio es de $1 por línea sobre el importe sin IVA; la cantidad se compara
# exacta y el precio neto de descuento.


@pytest.fixture
def pe421(e):
    return e.pedido(Linea("Material de prueba", "10", "pz", "100.00"))


@pytest.mark.parametrize(
    ("cantidad", "precio", "descuento", "pareja", "esta_factura"),
    [
        # La tolerancia.
        ("10", "100.10", "0", ([1], "por importe", "— ✓ ✓", "lo que queda (10 pz)"), "1001.00"),
        ("10", "100.101", "0", ([1], "por cantidad", "— ✓ ✗", "lo que queda (10 pz)"), "1001.01"),
        ("10", "99.90", "0", ([1], "por importe", "— ✓ ✓", "lo que queda (10 pz)"), "999.00"),
        ("10", "99.899", "0", ([1], "por cantidad", "— ✓ ✗", "lo que queda (10 pz)"), "998.99"),
        # La cantidad exacta, aunque el importe quede a $0.10.
        (
            "10.001",
            "100.00",
            "0",
            ([1], "por precio", "— ✗ ✓", "10.001 y quedan 10 pz: rebasa por 0.001"),
            "1000.10",
        ),
        (
            "9.999",
            "100.00",
            "0",
            ([1], "por precio", "— ◐ ✓", "9.999 de 10 pz que quedan"),
            "999.90",
        ),
        ("10", "100.00", "0", ([1], "por precio", "— ✓ ✓", "lo que queda (10 pz)"), "1000.00"),
        # Neto de descuento: sin restarlo saldría por cantidad, con el precio distinto.
        ("10", "125.00", "250.00", ([1], "por precio", "— ✓ ✓", "lo que queda (10 pz)"), "1000.00"),
        (
            "10",
            "125.00",
            "200.00",
            ([1], "por cantidad", "— ✓ ✗", "lo que queda (10 pz)"),
            "1050.00",
        ),
        # Lo que rebasa lo dice la cantidad; el precio, aparte.
        (
            "12",
            "100.00",
            "0",
            ([1], "por precio", "— ✗ ✓", "12 y quedan 10 pz: rebasa por 2"),
            "1200.00",
        ),
        ("10", "110.00", "0", ([1], "por cantidad", "— ✓ ✗", "lo que queda (10 pz)"), "1100.00"),
    ],
)
def test_la_tolerancia_la_cantidad_exacta_y_el_descuento(
    e, pe421, cantidad, precio, descuento, pareja, esta_factura
):
    concepto = pz("Material", cantidad, precio, descuento=descuento)

    comparacion, factura = _sola(e, pe421, concepto)

    assert _y_su_cantidad(factura.conceptos[0]) == pareja
    assert _linea(comparacion, 1).esta_factura.importe == D(esta_factura)


@pytest.fixture
def pe422(e):
    return e.pedido(Linea("Material de prueba", "10", "pz", "100.00", sku="MP-1"))


DOS_CANTIDADES = "dos cantidades (1 lote contra 10 pz)"


@pytest.mark.parametrize(
    ("concepto", "casillas"),
    [
        # La cantidad y el precio se juzgan cada uno por su lado.
        (pz("Material", "8", "110.00", numero="MP-1"), ("✓ ◐ ✗", "8 de 10 pz que quedan")),
        (
            pz("Material", "12", "110.00", numero="MP-1"),
            ("✓ ✗ ✗", "12 y quedan 10 pz: rebasa por 2"),
        ),
        # Sin unidad segura no se juzgan, ni por el importe: a $1.00 o a $1.01 de lo que queda.
        (lote("Material", "1", "1001.00", numero="MP-1"), ("✓ ◐ ◐", DOS_CANTIDADES)),
        (lote("Material", "1", "1001.01", numero="MP-1"), ("✓ ◐ ◐", DOS_CANTIDADES)),
    ],
    ids=["8pz", "12pz", "1001.00", "1001.01"],
)
def test_con_sku_y_sin_unidad_segura(e, pe422, concepto, casillas):
    comparado = _primero(e, pe422, concepto)

    assert (comparado.lineas[0].numero, comparado.por_que) == (1, PorQue.SKU)
    assert _y_su_cantidad(comparado)[2:] == casillas


# El IVA se compara por tasa, no por pesos.


@pytest.mark.parametrize(
    ("de_la_linea", "iva", "iva_importe", "nota"),
    [
        (16, "8", None, True),
        (16, "0", None, True),
        (16, EXENTO, None, True),
        # El redondeo del proveedor.
        (16, "16", "160.01", False),
        (0, EXENTO, None, False),
        (0, "0", None, False),
        (0, "16", None, True),
    ],
)
def test_el_iva_por_tasa(e, de_la_linea, iva, iva_importe, nota):
    pedido = e.pedido(Linea("Material de prueba", "10", "pz", "100.00", iva=de_la_linea))
    concepto = pz("Material", "10", "100.00", iva=iva, iva_importe=iva_importe)

    comparado = _primero(e, pedido, concepto)

    assert comparado.por_que == PorQue.PRECIO
    # La nota no cambia las casillas.
    assert (comparado.iva_a_otra_tasa, _casillas(comparado)) == (nota, "— ✓ ✓")


def _contra_dos_codos(e, primero: dict, segundo: dict, **del_concepto):
    """150 codos a $10.00 contra un pedido de dos líneas con ese precio y esa unidad, «Codo 90»
    (100 pz) y «Codo 90 largo» (50 pz), cada una con lo suyo (`iva`, `sku`): hacen grupo."""
    pedido = e.pedido(
        Linea("Codo 90", "100", "pz", "10.00", **primero),
        Linea("Codo 90 largo", "50", "pz", "10.00", **segundo),
    )
    comparado = _primero(e, pedido, pz("Codo PVC", "150", "10.00", **del_concepto))
    assert comparado.pareja == Pareja.GRUPO
    assert ([linea.numero for linea in comparado.lineas], comparado.por_que) == (
        [1, 2],
        PorQue.PRECIO,
    )
    return comparado


@pytest.mark.parametrize(
    ("de_las_lineas", "iva", "nota"),
    [
        # La tasa del concepto es la de una línea del grupo y no la de la otra.
        ((16, 0), "16", True),
        ((0, 16), "16", True),
        ((16, 0), EXENTO, True),
        # Ni la de una ni la de la otra.
        ((16, 0), "8", True),
        # Control: la de las dos.
        ((16, 16), "16", False),
        ((0, 0), EXENTO, False),
    ],
    ids=["16-y-0-al-16", "0-y-16-al-16", "16-y-0-exento", "16-y-0-al-8", "16-y-16", "0-y-0"],
)
def test_el_iva_por_tasa_contra_un_grupo(e, de_las_lineas, iva, nota):
    primero, segundo = ({"iva": tasa} for tasa in de_las_lineas)

    comparado = _contra_dos_codos(e, primero, segundo, iva=iva)

    assert (comparado.iva_a_otra_tasa, _casillas(comparado)) == (nota, "— ✓ ✓")


# La casilla de SKU: distinto si el concepto trae otro número que el SKU de su línea.


@pytest.mark.parametrize(
    ("concepto", "pareja", "sku"),
    [
        # L6 tiene el SKU «ALR-16».
        (
            kg("Alambre galvanizado", "30", "42.00", numero="ALAM-GV"),
            ([6], "por precio", "✗ ✓ ✓"),
            "ALAM-GV contra ALR-16",
        ),
        # L4 no tiene SKU.
        (
            kg("Alambre recocido", "50", "36.00", numero="ALAM-RC"),
            ([4], "por precio", "— ✓ ✓"),
            "el pedido no tiene SKU",
        ),
        (
            kg("Alambre", "30", "42.00", numero="alr 16"),
            ([6], "por SKU", "✓ ✓ ✓"),
            "el mismo (ALR-16)",
        ),
        # No traer número no es traer otro.
        (
            kg("Alambre galvanizado", "30", "42.00", numero=""),
            ([6], "por precio", "— ✓ ✓"),
            "la factura no trae número",
        ),
    ],
    ids=["con-otro-sku", "linea-sin-sku", "el-mismo-sku", "sin-numero"],
)
def test_la_casilla_de_sku(e, pe412, concepto, pareja, sku):
    comparado = _primero(e, pe412, concepto)

    assert _pareja(comparado) == pareja
    assert comparado.casillas.sku.texto == sku


@pytest.mark.parametrize(
    ("skus", "numero", "casillas", "sku"),
    [
        # Otro número que el SKU de una línea del grupo; la otra no tiene.
        (("CD-90", ""), "CODO-PVC", "✗ ✓ ✓", "CODO-PVC contra CD-90"),
        (("", "CD-90"), "CODO-PVC", "✗ ✓ ✓", "CODO-PVC contra CD-90"),
        # Otro que el de las dos, que tampoco es el mismo.
        (("CD-90", "CD-91"), "CODO-PVC", "✗ ✓ ✓", "CODO-PVC contra CD-90, CD-91"),
        # Control: sin número no hay otro; y sin SKU en ninguna, tampoco.
        (("CD-90", ""), "", "— ✓ ✓", "el pedido no tiene SKU"),
        (("", ""), "CODO-PVC", "— ✓ ✓", "el pedido no tiene SKU"),
    ],
    ids=["la-1-con-sku", "la-2-con-sku", "dos-skus", "sin-numero", "sin-sku"],
)
def test_la_casilla_de_sku_contra_un_grupo(e, skus, numero, casillas, sku):
    primero, segundo = ({"sku": de_la_linea} for de_la_linea in skus)

    comparado = _contra_dos_codos(e, primero, segundo, numero=numero)

    assert _casillas(comparado) == casillas
    assert comparado.casillas.sku.texto == sku


# Cada concepto de una factura de varios, con sus casillas y la nota del IVA.


def _bv1330(*mas: Concepto) -> list[Concepto]:
    return [
        pz("Codo 90", "100", "10.00"),
        tramo("Tubo sanitario", "4", "180.00", iva="8"),
        kg("Alambre recocido negro", "50", "38.00"),
        LLAVE_DE_PASO,
        tramo("Tubo hidráulico", "25", "150.00", numero="TUB-PVC-4", iva="8"),
        *mas,
    ]


def test_cada_concepto_con_sus_casillas_y_la_nota_del_iva(e, pe412):
    _, factura = _sola(e, pe412, *_bv1330(), folio="BV-1330")

    assert [_y_su_cantidad(c) for c in factura.conceptos] == [
        ([1], "por importe", "— ✓ ✓", "lo que queda (100 pz)"),
        ([3], "por precio", "— ◐ ✓", "4 de 10 tramo que quedan"),
        ([4], "por cantidad", "— ✓ ✗", "lo que queda (50 kg)"),
        ([], None, "no está en el pedido"),
        ([5], "por SKU", "✓ ✗ ✓", "25 y quedan 20 tramo: rebasa por 5"),
    ]
    assert [c.iva_a_otra_tasa for c in factura.conceptos] == [False, True, False, False, True]


def test_el_anticipo_no_suma_a_la_cifra_de_orden(e, pe412):
    _, factura = _sola(e, pe412, *_bv1330(anticipo("500.00")), folio="BV-1330")

    assert _pareja(factura.conceptos[-1]) == ([], None, "anticipo: no se compara por línea")
    assert (factura.cifra_de_orden, factura.se_parece) == (D("6520.00"), True)


def _textos_de(modulo) -> list[str]:
    """Lo que `modulo` puede decir: cada cadena de su código, también las partes fijas de sus
    f-strings, sin sus docstrings ni sus comentarios."""
    arbol = ast.parse(Path(modulo.__file__).read_text(encoding="utf-8"))
    sueltas = {
        id(nodo.value)
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Expr) and isinstance(nodo.value, ast.Constant)
    }
    return [
        nodo.value
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, str)
        and id(nodo) not in sueltas
    ]


def test_ningun_texto_de_la_comparacion_dice_diferencia_ni_discrepancia():
    """Ni las marcas, ni las casillas, ni el veredicto, ni la barra (CONTEXT.md, «Comparación por
    línea»); solo el resumen de la barra cuenta «con diferencias» (#158 y DESIGN.md)."""
    textos = [*_textos_de(comparacion_por_linea), *_textos_de(tabla_de_la_comparacion)]

    dicen = [t for t in textos if "diferencia" in t.lower() or "discrepancia" in t.lower()]
    assert dicen == ["con diferencias", "con diferencias"]
    # Control: se leyeron los textos de las marcas, de las casillas y del veredicto.
    assert {
        Marca.NO_ESTA_EN_EL_PEDIDO.value,
        PorQue.SKU.value,
        "el pedido no tiene SKU",
        "la cantidad es parcial",
        "No coincide nada: no asegura que sea la misma",
        "Coinciden SKU, cantidad y precio",
        ": rebasa por ",
    } <= set(textos)


# Las ligadas entran por su hora de ligar y después las que se suman, por fecha de emisión; los
# empates se rompen por fecha de emisión, fecha de subida y pk.


@pytest.fixture
def pe417(e):
    return e.pedido(Linea("Tubo PVC 4 pulg", "10", "pz", "392.00"))


def _tubos(e, folio: str, **fechas):
    """Una factura de 10 pz a $392.00, que va con L1 por precio."""
    return e.factura(folio, pz("Tubo PVC 4 pulg", "10", "392.00"), **fechas)


def _cantidad_de(comparacion, factura) -> str:
    """Lo que dice la casilla de cantidad del único concepto de `factura`."""
    [concepto] = comparacion.factura(factura.pk).conceptos
    return concepto.casillas.cantidad.texto


# Los 10 pz de L1 y, sobre ellos, otros 10.
_LO_QUE_QUEDA = "lo que queda (10 pz)"
_YA_NO_QUEDA = "10 y ya no queda nada: rebasa por 10"


def test_las_ligadas_van_por_su_hora_de_ligar(e, pe417):
    bv1350 = e.ligar(_tubos(e, "BV-1350", emitida=en_la_app(2)), pe417, en_la_app(9, 11))
    bv1351 = e.ligar(_tubos(e, "BV-1351", emitida=en_la_app(4)), pe417, en_la_app(9, 10))

    comparacion = comparacion_por_linea.de(pe417, ve_costos=True)

    # Aunque BV-1350 es más antigua.
    assert (_cantidad_de(comparacion, bv1351), _cantidad_de(comparacion, bv1350)) == (
        _LO_QUE_QUEDA,
        _YA_NO_QUEDA,
    )
    assert [f.factura for f in comparacion.ligadas] == [bv1351, bv1350]
    assert _cifras(_linea(comparacion, 1))[0::2] == (
        (20, D("7840.00")),
        (-10, D("-3920.00")),
    )


@pytest.mark.parametrize(
    ("de_la_1352", "de_la_1353", "primera"),
    [
        # Por fecha de emisión, aunque la BV-1352 tenga el pk mayor.
        ({"emitida": en_la_app(3)}, {"emitida": en_la_app(4)}, "BV-1352"),
        # A la misma emisión, por fecha de subida.
        (
            {"emitida": en_la_app(3), "subida": en_la_app(4)},
            {"emitida": en_la_app(3), "subida": en_la_app(5)},
            "BV-1352",
        ),
        # A la misma emisión y subida, por pk.
        (
            {"emitida": en_la_app(3), "subida": en_la_app(4)},
            {"emitida": en_la_app(3), "subida": en_la_app(4)},
            "BV-1353",
        ),
    ],
    ids=["emision", "subida", "pk"],
)
def test_los_empates_entre_ligadas_de_la_misma_tanda(e, pe417, de_la_1352, de_la_1353, primera):
    bv1353 = e.ligar(_tubos(e, "BV-1353", **de_la_1353), pe417, en_la_app(9, 10))
    bv1352 = e.ligar(_tubos(e, "BV-1352", **de_la_1352), pe417, en_la_app(9, 10))
    assert bv1353.pk < bv1352.pk

    comparacion = comparacion_por_linea.de(pe417, ve_costos=True)

    cantidades = {
        f.factura.folio: _cantidad_de(comparacion, f.factura) for f in comparacion.ligadas
    }
    segunda = "BV-1352" if primera == "BV-1353" else "BV-1353"
    assert (cantidades[primera], cantidades[segunda]) == (_LO_QUE_QUEDA, _YA_NO_QUEDA)


@pytest.mark.parametrize(
    ("de_la_1360", "de_la_1361", "primera"),
    [
        ({"emitida": en_la_app(5)}, {"emitida": en_la_app(6)}, "BV-1360"),
        (
            {"emitida": en_la_app(5), "subida": en_la_app(6)},
            {"emitida": en_la_app(5), "subida": en_la_app(7)},
            "BV-1360",
        ),
        (
            {"emitida": en_la_app(5), "subida": en_la_app(6)},
            {"emitida": en_la_app(5), "subida": en_la_app(6)},
            "BV-1361",
        ),
    ],
    ids=["emision", "subida", "pk"],
)
def test_las_que_se_suman_van_por_fecha_de_emision(e, pe417, de_la_1360, de_la_1361, primera):
    bv1361 = _tubos(e, "BV-1361", **de_la_1361)
    bv1360 = _tubos(e, "BV-1360", **de_la_1360)
    assert bv1361.pk < bv1360.pk

    comparacion = comparacion_por_linea.de(pe417, [bv1361, bv1360], ve_costos=True)

    cantidades = {
        f.factura.folio: _cantidad_de(comparacion, f.factura) for f in comparacion.se_suman
    }
    segunda = "BV-1360" if primera == "BV-1361" else "BV-1361"
    assert (cantidades[primera], cantidades[segunda]) == (_LO_QUE_QUEDA, _YA_NO_QUEDA)


def test_las_ligadas_van_antes_aunque_la_que_se_suma_sea_mas_antigua(e, pe417):
    bv1355 = e.ligar(_tubos(e, "BV-1355", emitida=en_la_app(8)), pe417, en_la_app(9, 10))
    bv1362 = _tubos(e, "BV-1362", emitida=en_la_app(1))

    antes = comparacion_por_linea.de(pe417, [bv1362], ve_costos=True)
    e.ligar(bv1362, pe417, en_la_app(10, 12))
    # Ordenar las ligadas por fecha de emisión las invertiría.
    despues = comparacion_por_linea.de(pe417, ve_costos=True)

    for comparacion in (antes, despues):
        assert (_cantidad_de(comparacion, bv1355), _cantidad_de(comparacion, bv1362)) == (
            _LO_QUE_QUEDA,
            _YA_NO_QUEDA,
        )


@pytest.mark.parametrize("como", ["cancelada", "sustituida", "en USD"])
def test_una_ligada_que_no_cuenta_no_entra_al_ya_facturado(e, pe417, como):
    bv1354 = _tubos(e, "BV-1354", moneda="USD" if como == "en USD" else "MXN")
    e.ligar(bv1354, pe417, en_la_app(9, 10))
    if como == "cancelada":
        e.cancelar_en_el_sat(bv1354)
    elif como == "sustituida":
        # Ligada a otro pedido: una por ligar no le quita lo que cuenta (ADR 0035).
        otro = e.pedido(Linea("Material de prueba", "1", "pz", "1.00"))
        e.ligar(e.sustituir(bv1354), otro, en_la_app(9, 11))
    bv1360 = _tubos(e, "BV-1360", emitida=en_la_app(5))

    comparacion = comparacion_por_linea.de(pe417, [bv1360], ve_costos=True)

    assert _cifras(_linea(comparacion, 1))[0] == (0, 0)
    assert _cantidad_de(comparacion, bv1360) == _LO_QUE_QUEDA
    assert comparacion.ligadas == ()


def test_una_ligada_que_no_cuenta_no_entra_al_ya_facturado_control(e, pe417):
    e.ligar(_tubos(e, "BV-1354"), pe417, en_la_app(9, 10))
    bv1360 = _tubos(e, "BV-1360", emitida=en_la_app(5))

    comparacion = comparacion_por_linea.de(pe417, [bv1360], ve_costos=True)

    assert _cifras(_linea(comparacion, 1))[0] == (10, D("3920.00"))
    assert _cantidad_de(comparacion, bv1360) == _YA_NO_QUEDA


def test_una_factura_en_otra_moneda_no_se_compara(e, pe417):
    bv1363 = e.factura(
        "BV-1363", pz("Tubo PVC 4 pulg", "10", "20.00"), emitida=en_la_app(4), moneda="USD"
    )
    bv1360 = _tubos(e, "BV-1360", emitida=en_la_app(5))

    comparacion = comparacion_por_linea.de(pe417, [bv1363, bv1360], ve_costos=True)

    assert _cantidad_de(comparacion, bv1360) == _LO_QUE_QUEDA
    assert _cifras(_linea(comparacion, 1))[1] == (10, D("3920.00"))
    assert comparacion.factura(bv1363.pk) is None
    assert comparacion.no_estan_en_el_pedido == ()


# Las que se suman se emparejan cada una con lo que le dejó la anterior; una candidata sola, solo
# contra las ligadas.


def _bv1370_y_bv1371(e):
    """Cada una con «Codos y coples», 1 lote a $500.00; la BV-1370, más antigua, con el pk mayor."""
    bv1371 = e.factura("BV-1371", CODOS_Y_COPLES, emitida=en_la_app(5))
    bv1370 = e.factura("BV-1370", CODOS_Y_COPLES, emitida=en_la_app(3))
    return bv1370, bv1371


def _sumadas(comparacion, *facturas) -> list[tuple]:
    return [_pareja(comparacion.factura(f.pk).conceptos[0]) for f in facturas]


def test_las_que_se_suman_toman_lo_que_les_dejo_la_anterior(e, pe412):
    bv1370, bv1371 = _bv1370_y_bv1371(e)

    comparacion = comparacion_por_linea.de(pe412, [bv1370, bv1371], ve_costos=True)

    assert _sumadas(comparacion, bv1370, bv1371) == [
        ([2], "por importe", "— ◐ ◐"),
        # A L2 ya no le queda nada.
        ([], None, "no está en el pedido"),
    ]
    assert _linea(comparacion, 2).esta_factura.importe == D("500.00")


def test_una_candidata_sola_se_compara_solo_contra_las_ligadas(e, pe412):
    _, bv1371 = _bv1370_y_bv1371(e)

    comparacion = comparacion_por_linea.de(pe412, [bv1371], ve_costos=True)

    assert _sumadas(comparacion, bv1371) == [([2], "por importe", "— ◐ ◐")]
    assert comparacion.factura(bv1371.pk).cifra_de_orden == D("500.00")


def test_dentro_de_una_misma_factura_pasa_igual(e, pe412):
    comparacion, factura = _sola(e, pe412, CODOS_Y_COPLES, CODOS_Y_COPLES, folio="BV-1372")

    assert [_pareja(c) for c in factura.conceptos] == [
        ([2], "por importe", "— ◐ ◐"),
        ([], None, "no está en el pedido"),
    ]
    assert _importes(_linea(comparacion, 2))[1:] == (D("500.00"), 0)
    assert factura.cifra_de_orden == D("500.00")
    assert (
        comparacion.sin_iva_de_los_que_no_estan,
        comparacion.con_iva_de_los_que_no_estan,
    ) == (D("500.00"), D("580.00"))


def test_una_ligada_que_tambien_se_suma_entra_una_vez(e, pe412):
    [bv1394] = _ligadas_del_pe412(e, pe412, "BV-1394")

    comparacion = comparacion_por_linea.de(pe412, [bv1394], ve_costos=True)

    assert ([f.factura for f in comparacion.ligadas], comparacion.se_suman) == ([bv1394], ())
    assert _cifras(_linea(comparacion, 4))[:2] == ((50, D("1800.00")), (0, 0))


def test_cada_candidata_sola_y_el_conjunto_en_la_misma_llamada(e, pe412):
    bv1370, bv1371 = _bv1370_y_bv1371(e)

    sola_1370, sola_1371, juntas = comparacion_por_linea.de_varios(
        [(pe412, [bv1370]), (pe412, [bv1371]), (pe412, [bv1371, bv1370])], ve_costos=True
    )

    assert _sumadas(sola_1370, bv1370) == [([2], "por importe", "— ◐ ◐")]
    assert _sumadas(sola_1371, bv1371) == [([2], "por importe", "— ◐ ◐")]
    assert _sumadas(juntas, bv1370, bv1371) == [
        ([2], "por importe", "— ◐ ◐"),
        ([], None, "no está en el pedido"),
    ]
    assert _linea(juntas, 2).esta_factura.importe == D("500.00")


# Solo las líneas de un empate de un concepto de una ligada dicen «no se sabe cuánto queda»; en un
# concepto que cae en una de ellas, la casilla de cantidad no se juzga y la de precio sí.


def test_las_lineas_del_empate_de_una_ligada_no_saben_cuanto_les_queda(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1380")

    comparacion = comparacion_por_linea.de(pe412, ve_costos=True)

    assert [linea.numero for linea in comparacion.lineas if linea.no_se_sabe_cuanto_queda] == [3, 4]
    assert (_importes(_linea(comparacion, 3))[0], _importes(_linea(comparacion, 4))[0]) == (0, 0)


_NO_SE_SABE = "no se sabe cuánto queda"


@pytest.mark.parametrize(
    ("concepto", "con_bv1380", "sin_bv1380"),
    [
        (
            kg("Alambre recocido", "50", "36.00"),
            ([4], "por precio", "— ◐ ✓", _NO_SE_SABE),
            ([4], "por precio", "— ✓ ✓", "lo que queda (50 kg)"),
        ),
        (
            kg("Alambre recocido", "60", "36.00"),
            ([4], "por precio", "— ◐ ✓", _NO_SE_SABE),
            ([4], "por precio", "— ✗ ✓", "60 y quedan 50 kg: rebasa por 10"),
        ),
        (
            kg("Alambre recocido", "20", "36.00"),
            ([4], "por precio", "— ◐ ✓", _NO_SE_SABE),
            ([4], "por precio", "— ◐ ✓", "20 de 50 kg que quedan"),
        ),
        # El precio distinto no depende de lo que queda.
        (
            kg("Alambre recocido negro", "50", "38.00"),
            ([4], "por cantidad", "— ◐ ✗", _NO_SE_SABE),
            ([4], "por cantidad", "— ✓ ✗", "lo que queda (50 kg)"),
        ),
        # El precio, a $1.00 del importe: a $0.01 y a $0.02 por kg es el mismo.
        (
            kg("Alambre recocido", "50", "36.01"),
            ([4], "por precio", "— ◐ ✓", _NO_SE_SABE),
            ([4], "por precio", "— ✓ ✓", "lo que queda (50 kg)"),
        ),
        # $0.02: el importe deja L3 y L4 (a $1.00 de $1,800.00) y la cantidad elige L4.
        (
            kg("Alambre recocido", "50", "36.02"),
            ([4], "por cantidad", "— ◐ ✓", _NO_SE_SABE),
            ([4], "por cantidad", "— ✓ ✓", "lo que queda (50 kg)"),
        ),
        # L1 no es línea del empate.
        (
            CODO_PVC_4,
            ([1], "por importe", "— ✓ ✓", "lo que queda (100 pz)"),
            ([1], "por importe", "— ✓ ✓", "lo que queda (100 pz)"),
        ),
    ],
    ids=["igual", "rebasa", "falta", "precio-distinto", "36.01", "36.02", "L1"],
)
@pytest.mark.parametrize("con_la_ligada", [True, False], ids=["con-BV-1380", "sin-BV-1380"])
def test_sin_saber_cuanto_queda_la_cantidad_no_se_juzga(
    e, pe412, concepto, con_bv1380, sin_bv1380, con_la_ligada
):
    if con_la_ligada:
        _ligadas_del_pe412(e, pe412, "BV-1380")

    comparado = _primero(e, pe412, concepto)

    assert _y_su_cantidad(comparado) == (con_bv1380 if con_la_ligada else sin_bv1380)


@pytest.mark.parametrize(
    ("precio", "con_bv1380", "sin_bv1380", "dice"),
    [
        # $36,000.00 la tonelada es $36.00 el kilo: el precio de L4.
        ("36000.00", "— ◐ ✓", "— ✓ ✓", "el mismo ($36.00)"),
        ("38000.00", "— ◐ ✗", "— ✓ ✗", "$38.00 contra $36.00"),
    ],
    ids=["el-mismo-precio", "otro-precio"],
)
@pytest.mark.parametrize("con_la_ligada", [True, False], ids=["con-BV-1380", "sin-BV-1380"])
def test_sin_saber_cuanto_queda_el_precio_va_en_la_unidad_de_la_linea(
    e, pe412, precio, con_bv1380, sin_bv1380, dice, con_la_ligada
):
    # 0.05 t, por su clave TNE, son los 50 kg de L4.
    if con_la_ligada:
        _ligadas_del_pe412(e, pe412, "BV-1380")

    comparado = _primero(e, pe412, Concepto("Alambre recocido", "0.05", precio, "", "TNE"))

    assert _pareja(comparado) == (
        [4],
        "por cantidad",
        con_bv1380 if con_la_ligada else sin_bv1380,
    )
    assert comparado.casillas.precio.texto == dice


def test_lo_que_no_se_puede_comparar_cuenta_en_la_cifra_de_orden(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1380")

    _, factura = _sola(e, pe412, kg("Alambre recocido", "50", "36.00"))

    assert factura.cifra_de_orden == D("1800.00")


def test_el_empate_de_una_que_se_suma_no_marca_lineas(e, pe412):
    bv1381 = e.factura("BV-1381", MATERIAL_VARIOS, emitida=en_la_app(3))
    bv1382 = e.factura("BV-1382", kg("Alambre recocido", "50", "36.00"), emitida=en_la_app(4))

    comparacion = comparacion_por_linea.de(pe412, [bv1381, bv1382], ve_costos=True)

    assert _sumadas(comparacion, bv1381, bv1382) == [
        ([], None, "puede ser de la línea 3 o de la 4"),
        ([4], "por precio", "— ✓ ✓"),
    ]
    assert not any(linea.no_se_sabe_cuanto_queda for linea in comparacion.lineas)


# «No viene en esta factura»: ninguna de las que se suman toca la línea, no es de un empate de una
# ligada y las ligadas no la dejaron facturada completa (algo le trajeron y lo que le queda no pasa
# de $1.00 hacia ningún lado).


def _no_vienen(comparacion) -> list[int]:
    return [linea.numero for linea in comparacion.lineas if linea.no_viene_en_esta_factura]


def test_no_viene_en_esta_factura(e, pe412):
    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    # L1 la recibe.
    assert _no_vienen(comparacion) == [2, 3, 4, 5, 6]


def test_sin_ninguna_que_se_sume_ninguna_viene(e, pe412):
    assert _no_vienen(comparacion_por_linea.de(pe412, ve_costos=True)) == [1, 2, 3, 4, 5, 6]


def test_no_lo_dice_la_que_queda_en_cero(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1394")

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    assert _cifras(_linea(comparacion, 4))[2] == (0, 0)
    assert _no_vienen(comparacion) == [2, 3, 5, 6]


def test_el_borde_de_la_tolerancia(e, pe412):
    [bv1397] = _ligadas_del_pe412(e, pe412, "BV-1397")

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    # El precio no empareja, el importe deja L3 y L4 y la cantidad elige L3.
    assert _pareja(comparacion.factura(bv1397.pk).conceptos[0]) == ([3], "por cantidad", "— ✓ ✓")
    assert _cifras(_linea(comparacion, 3))[0::2] == ((10, D("1799.00")), (0, D("1.00")))
    assert _no_vienen(comparacion) == [2, 4, 5, 6]


def test_el_valor_de_al_lado_de_la_tolerancia(e, pe412):
    bv1397 = e.factura("BV-1397", tramo("Tubo PVC", "10", "179.899"))
    e.ligar(bv1397, pe412, en_la_app(8, 15))

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    assert _pareja(comparacion.factura(bv1397.pk).conceptos[0]) == ([3], "por cantidad", "— ✓ ✗")
    assert _cifras(_linea(comparacion, 3))[2] == (0, D("1.01"))
    assert _no_vienen(comparacion) == [2, 3, 4, 5, 6]


def test_las_del_empate_de_una_ligada_no_dicen_que_no_vienen(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1380")

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    assert [linea.numero for linea in comparacion.lineas if linea.no_se_sabe_cuanto_queda] == [3, 4]
    assert _no_vienen(comparacion) == [2, 5, 6]


def test_lo_dice_la_que_ya_no_sigue_pedida_si_nada_se_le_facturo(e):
    """La válvula, recibida y devuelta entera: ya no sigue pedida y le queda $0.00, sin que nadie
    se la haya facturado. No quedó facturada completa."""
    pedido = e.pedido(Linea("Válvula check 2 pulg", "10", "pz", "500.00"), L4)
    valvula = pedido.renglones.get(descripcion="Válvula check 2 pulg")
    e.devolver(e.recibir(pedido, {valvula: "10"}), {valvula: "10"})

    comparacion, _ = _sola(e, pedido, CODO_PVC_4)

    assert _cifras(_linea(comparacion, 1)) == ((0, 0), (0, 0), (0, 0))
    assert _no_vienen(comparacion) == [1, 2]


@pytest.mark.parametrize(
    ("precio", "queda", "no_vienen"),
    [
        # La tolerancia vale hacia los dos lados: rebasada por $1.00, quedó facturada completa.
        ("180.10", "-1.00", [2, 4, 5, 6]),
        ("180.101", "-1.01", [2, 3, 4, 5, 6]),
        ("216.00", "-360.00", [2, 3, 4, 5, 6]),
    ],
)
def test_lo_dice_la_que_las_ligadas_rebasaron_por_mas_de_un_peso(
    e, pe412, precio, queda, no_vienen
):
    e.ligar(e.factura("BV-1399", tramo("Tubo PVC", "10", precio)), pe412, en_la_app(8, 15))

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    assert _linea(comparacion, 3).queda.importe == D(queda)
    assert _no_vienen(comparacion) == no_vienen


# El aviso único cuenta los conceptos de las ligadas que no encontraron línea.


@pytest.fixture
def pe416(e):
    return e.pedido(Linea("Tubo PVC 4 pulg", "16", "pza", "392.00"))


def _bv1388(e, pe416):
    """16 tramos a $410.00: ni el precio ni el importe son los de L1, y tramo contra pza no es
    unidad segura."""
    tramos = Concepto('Tubo PVC 4" tramo', "16", "410.00", "TRAMO", "XTU")
    return e.ligar(e.factura("BV-1388", tramos), pe416, en_la_app(8, 10))


def _bv1389(e, *mas: Concepto):
    return e.factura("BV-1389", Concepto("Tubo PVC 4 pulg", "16", "392.00", "pza", "H87"), *mas)


def test_el_aviso_unico(e, pe416):
    bv1388 = _bv1388(e, pe416)
    bv1389 = _bv1389(e)

    comparacion = comparacion_por_linea.de(pe416, [bv1389], ve_costos=True)

    assert _pareja(comparacion.factura(bv1388.pk).conceptos[0]) == (
        [],
        None,
        "no está en el pedido",
    )
    assert _sumadas(comparacion, bv1389) == [([1], "por precio", "— ✓ ✓")]
    assert _cifras(_linea(comparacion, 1)) == ((0, 0), (16, D("6272.00")), (0, 0))
    assert comparacion.sin_linea_en_las_ligadas == 1


def test_el_aviso_es_uno_solo_para_todas_las_ligadas(e, pe416):
    _bv1388(e, pe416)
    bv1387 = e.factura("BV-1387", pz('Codo 45° 4"', "6", "47.00"))
    e.ligar(bv1387, pe416, en_la_app(8, 11))

    assert (
        comparacion_por_linea.de(pe416, [_bv1389(e)], ve_costos=True).sin_linea_en_las_ligadas == 2
    )


def test_una_ligada_cancelada_no_cuenta_en_el_aviso(e, pe416):
    e.cancelar_en_el_sat(_bv1388(e, pe416))
    bv1389 = _bv1389(e)

    comparacion = comparacion_por_linea.de(pe416, [bv1389], ve_costos=True)

    assert comparacion.sin_linea_en_las_ligadas == 0
    assert _sumadas(comparacion, bv1389) == [([1], "por precio", "— ✓ ✓")]


def test_el_anticipo_de_una_ligada_no_cuenta_en_el_aviso(e, pe416):
    _bv1388(e, pe416)
    e.ligar(e.factura("BV-1386", anticipo("1000.00")), pe416, en_la_app(8, 9))

    assert (
        comparacion_por_linea.de(pe416, [_bv1389(e)], ve_costos=True).sin_linea_en_las_ligadas == 1
    )


def test_lo_sin_linea_de_las_que_se_suman_no_cuenta_en_el_aviso(e, pe416):
    _bv1388(e, pe416)
    flete = servicio("Flete", "350.00")

    comparacion = comparacion_por_linea.de(pe416, [_bv1389(e, flete)], ve_costos=True)

    assert comparacion.sin_linea_en_las_ligadas == 1
    assert [c.descripcion for c in comparacion.no_estan_en_el_pedido] == ["Flete"]


@pytest.mark.parametrize(
    ("ligadas", "aviso"),
    [(["BV-1380"], 0), (["BV-1380", "BV-1383"], 1), (["BV-1383"], 1)],
    ids=["el-empate", "el-empate-y-uno-sin-linea", "control"],
)
def test_el_empate_de_una_ligada_no_cuenta_en_el_aviso(e, pe412, ligadas, aviso):
    _ligadas_del_pe412(e, pe412, *ligadas)

    assert comparacion_por_linea.de(pe412, ve_costos=True).sin_linea_en_las_ligadas == aviso


# Al pie, los conceptos «no está en el pedido» de las que se suman, sin IVA y con IVA.


def _bv1390(e, iva_del_flete="16"):
    return e.factura(
        "BV-1390",
        pz("Codo 90", "100", "10.00"),
        servicio("Flete", "350.00", clave="78101800", iva=iva_del_flete),
        LLAVE_DE_PASO,
        emitida=en_la_app(3),
    )


def _al_pie(comparacion) -> tuple:
    return (
        [c.descripcion for c in comparacion.no_estan_en_el_pedido],
        comparacion.sin_iva_de_los_que_no_estan,
        comparacion.con_iva_de_los_que_no_estan,
    )


def test_al_pie_salen_los_que_no_estan_en_el_pedido(e, pe412):
    comparacion = comparacion_por_linea.de(pe412, [_bv1390(e)], ve_costos=True)

    # El flete sale como cualquier concepto sin línea, aunque su clave sea de transporte.
    assert _al_pie(comparacion) == (["Flete", "Llave de paso"], D("785.00"), D("910.60"))


def test_al_pie_cada_uno_con_su_propio_iva(e, pe412):
    comparacion = comparacion_por_linea.de(pe412, [_bv1390(e, iva_del_flete="8")], ve_costos=True)

    # $378.00 + $504.60.
    assert _al_pie(comparacion)[1:] == (D("785.00"), D("882.60"))


def test_al_pie_suman_las_que_se_suman(e, pe412):
    bv1392 = e.factura(
        "BV-1392", Concepto("Cinta teflón", "2", "28.00", "rollo", "XRO"), emitida=en_la_app(4)
    )

    comparacion = comparacion_por_linea.de(pe412, [_bv1390(e), bv1392], ve_costos=True)

    assert _al_pie(comparacion)[1:] == (D("841.00"), D("975.56"))


@pytest.mark.parametrize(
    "conceptos",
    [[MATERIAL_VARIOS], [anticipo("500.00")], [_sin_desglose("9360.00")]],
    ids=["el-empate", "el-anticipo", "el-concepto-sin-desglose"],
)
def test_no_salen_al_pie(e, pe412, conceptos):
    comparacion, _ = _sola(e, pe412, *conceptos)

    assert _al_pie(comparacion) == ([], 0, 0)


def test_lo_sin_linea_de_las_ligadas_no_sale_al_pie(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1383")

    comparacion, _ = _sola(e, pe412, CODO_PVC_4)

    assert _al_pie(comparacion) == ([], 0, 0)
    assert comparacion.sin_linea_en_las_ligadas == 1


def test_la_remision_no_se_busca(e, pe412):
    renglon = pe412.renglones.order_by("pk").first()
    e.recibir(pe412, {renglon: "10"}, remision="R-4512")

    comparado = _primero(e, pe412, servicio("Material según remisión R-4512", "612.00"))

    assert _pareja(comparado) == ([], None, "no está en el pedido")


# La cifra de orden suma los pesos sin IVA emparejados, con tope en lo que le queda a cada línea;
# una factura se parece si tiene alguna pareja, empate o anticipo.


def test_la_cifra_de_orden_tiene_tope_en_lo_que_le_queda_a_la_linea(e, pe412):
    _, factura = _sola(e, pe412, tramo('Tubo PVC 4"', "500", "180.00"))

    assert _pareja(factura.conceptos[0]) == ([3], "por precio", "— ✗ ✓")
    # No $90,000.00.
    assert factura.cifra_de_orden == D("1800.00")


def test_dos_conceptos_en_la_misma_linea_topan_juntos(e, pe412):
    ocho = tramo('Tubo PVC 4"', "8", "180.00")

    comparacion, factura = _sola(e, pe412, ocho, ocho)
    l3 = _linea(comparacion, 3)

    assert (l3.esta_factura.cantidad, l3.queda.cantidad, len(l3.conceptos_de_esta_factura)) == (
        16,
        -6,
        2,
    )
    assert [_casillas(c) for c in factura.conceptos] == ["— ✗ ✓"] * 2
    assert factura.conceptos[0].casillas.cantidad.texto == (
        "con el otro concepto de esta factura: 16 y quedan 10 tramo: rebasa por 6"
    )
    # $1,440.00 + $360.00, no $2,880.00.
    assert factura.cifra_de_orden == D("1800.00")


@pytest.mark.parametrize(
    ("ligadas", "cifra"),
    [(["BV-1395", "BV-1396"], D("0.00")), (["BV-1395"], D("180.00"))],
    ids=["repetida", "con-1-tramo"],
)
def test_la_factura_repetida_suma_cero_y_se_parece(e, pe412, ligadas, cifra):
    _ligadas_del_pe412(e, pe412, *ligadas)

    _, factura = _sola(e, pe412, tramo("Tubo PVC sanitario", "10", "180.00"))

    assert _pareja(factura.conceptos[0]) == ([3], "por precio", "— ✗ ✓")
    assert (factura.cifra_de_orden, factura.se_parece) == (cifra, True)


@pytest.mark.parametrize(
    ("conceptos", "cifra", "se_parece"),
    [
        # $1,000.00 + $720.00 + $1,800.00 + $0.00 + $3,000.00.
        (_bv1330(), D("6520.00"), True),
        ([pz("Codo PVC", "120", "10.00")], D("1200.00"), True),
        ([_sin_desglose("9360.00")], D("9360.00"), True),
        # Los que cuentan $0.00.
        ([MATERIAL_VARIOS], D("0.00"), True),
        ([anticipo("500.00")], D("0.00"), True),
        ([LLAVE_DE_PASO], D("0.00"), False),
        ([LLAVE_DE_PASO, pz("Codo 90", "100", "10.00")], D("1000.00"), True),
    ],
    ids=["BV-1330", "el-grupo", "sin-desglose", "el-empate", "el-anticipo", "sin-linea", "una"],
)
def test_la_cifra_de_orden_y_si_se_parece(e, pe412, conceptos, cifra, se_parece):
    _, factura = _sola(e, pe412, *conceptos)

    assert (factura.cifra_de_orden, factura.se_parece) == (cifra, se_parece)


def test_la_cifra_de_orden_va_neta_de_descuento(e, pe421):
    _, factura = _sola(e, pe421, pz("Material", "10", "125.00", descuento="250.00"))

    # No $1,250.00.
    assert factura.cifra_de_orden == D("1000.00")


# «Queda» se mide contra lo que sigue pedido, no contra lo emitido.


@pytest.mark.parametrize(
    ("cantidad", "casillas", "queda"),
    [("12", "— ✓ ✓", (0, D("0.00"))), ("16", "— ✗ ✓", (-4, D("-1568.00")))],
)
def test_queda_contra_lo_que_sigue_pedido(e, pe418, cantidad, casillas, queda):
    comparacion, factura = _sola(e, pe418, pz("Tubo PVC 4 pulg", cantidad, "392.00"))
    l1 = _linea(comparacion, 1)

    assert _pareja(factura.conceptos[0]) == ([1], "por precio", casillas)
    assert _cifras(l1)[2] == queda
    assert (l1.linea.emitido, l1.sigue_pedido, l1.linea.recibido_neto) == (16, 12, 12)


# Los egresos no se reparten por línea.


def test_los_egresos_no_se_reparten_por_linea(e, pe412):
    [bv1394] = _ligadas_del_pe412(e, pe412, "BV-1394")
    nc14 = e.egreso("NC-14", "200.00", bv1394)  # -$232.00 con IVA
    # Control: el egreso sí resta del total, en el cuadre.
    assert [c.pk for c in cuadre.de(pe412).egresos_que_restan] == [nc14.pk]

    comparacion = comparacion_por_linea.de(pe412, ve_costos=True)

    assert _cifras(_linea(comparacion, 4))[0::2] == ((50, D("1800.00")), (0, 0))
    assert [f.factura for f in comparacion.facturas] == [bv1394]
    assert not [c for linea in comparacion.lineas for c in linea.conceptos if c.factura == nc14]


# La comparación se calcula al consultar y no guarda nada.


def test_calcularla_no_escribe_en_la_base(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1383", "BV-1380")
    factura = e.factura("BV-1330", *_bv1330())

    with CaptureQueriesContext(connection) as consultas:
        comparacion = comparacion_por_linea.de(pe412, [factura], ve_costos=True)

    assert comparacion.factura(factura.pk).cifra_de_orden == D("6520.00")
    assert [c["sql"] for c in consultas if not c["sql"].lstrip().upper().startswith("SELECT")] == []


def test_si_se_borra_el_sku_cambia_la_pareja(e, pe412):
    factura = e.factura("BV-1400", tramo('Tubo hidráulico 4"', "20", "150.00", numero="TUB-PVC-4"))

    antes = comparacion_por_linea.de(pe412, [factura], ve_costos=True)
    RenglonDePedido.objects.filter(pedido=pe412, descripcion=L5.descripcion).update(sku="")
    despues = comparacion_por_linea.de(pe412, [factura], ve_costos=True)

    [con_sku] = antes.factura(factura.pk).conceptos
    [sin_sku] = despues.factura(factura.pk).conceptos
    assert _pareja(con_sku) == ([5], "por SKU", "✓ ✓ ✓")
    assert _pareja(sin_sku) == ([5], "por precio", "— ✓ ✓")
    assert sin_sku.casillas.sku.texto == "el pedido no tiene SKU"


# Todo sale en un número fijo de consultas.


def _consultas(preguntas) -> int:
    with CaptureQueriesContext(connection) as consultas:
        comparacion_por_linea.de_varios(preguntas, ve_costos=True)
    return len(consultas)


def _de_27_conceptos(e, folio):
    return e.factura(
        folio, *(pz(f"Artículo {n}", "1", f"{n + 1}.37") for n in range(26)), CODO_PVC_4
    )


def test_10_y_60_candidatas_en_las_mismas_consultas(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1394", "BV-1380")
    candidatas = [_de_27_conceptos(e, "BV-1500")] + [
        e.factura(f"BV-{1501 + n}", pz("Codo 90", "1", "10.00"), CODOS_Y_COPLES) for n in range(59)
    ]

    def preguntas(cuantas):
        de_cada_una = [(pe412, [c]) for c in candidatas[:cuantas]]
        return [*de_cada_una, (pe412, candidatas[1:3])]

    assert _consultas(preguntas(10)) == _consultas(preguntas(60))
    comparaciones = comparacion_por_linea.de_varios(preguntas(60), ve_costos=True)
    assert len(comparaciones) == 61
    [de_27] = comparaciones[0].se_suman
    assert len(de_27.conceptos) == 27


def test_un_pedido_de_6_lineas_y_uno_de_100_renglones_en_las_mismas_consultas(e, pe412):
    grande = e.pedido(*(Linea(f"Artículo {n}", "2", "pz", f"{n + 1}.00") for n in range(100)))
    assert grande.renglones.count() == 100
    candidata = e.factura("BV-1330", *_bv1330())

    assert _consultas([(pe412, [candidata])]) == _consultas([(grande, [candidata])])
    assert len(comparacion_por_linea.de(grande, [candidata], ve_costos=True).lineas) == 100


def test_8_y_40_pedidos_con_sus_candidatas_solas_en_las_mismas_consultas(e):
    pedidos = [e.pedido(L1, Linea(f"Tubo {n}", "4", "tramo", "180.00")) for n in range(40)]
    candidatas = {
        p.pk: [
            e.factura(f"BV-{2000 + 2 * n}", CODO_PVC_4),
            e.factura(f"BV-{2001 + 2 * n}", tramo("Tubo", "4", "180.00")),
        ]
        for n, p in enumerate(pedidos)
    }

    def preguntas(cuantos):
        return [(p, [c]) for p in pedidos[:cuantos] for c in candidatas[p.pk]]

    assert _consultas(preguntas(8)) == _consultas(preguntas(40))
    assert all(
        c.factura(f.pk).se_parece
        for c, (_, [f]) in zip(
            comparacion_por_linea.de_varios(preguntas(40), ve_costos=True),
            preguntas(40),
            strict=True,
        )
    )


def _lo_que_da(comparacion) -> tuple:
    """Cada línea y cada concepto, para comparar una comparación leída sola y junto con otras."""
    return (
        [
            (linea.numero, _cifras(linea), linea.no_viene_en_esta_factura)
            for linea in comparacion.lineas
        ],
        [
            (f.factura.pk, f.cifra_de_orden, [_pareja(c) for c in f.conceptos])
            for f in comparacion.facturas
        ],
        comparacion.sin_linea_en_las_ligadas,
    )


def test_1_y_30_pedidos_del_mismo_proveedor_con_sus_ligadas_en_las_mismas_consultas(e, pe412):
    _ligadas_del_pe412(e, pe412, "BV-1383", "BV-1380")
    bv1330 = e.factura("BV-1330", *_bv1330())
    otros = []
    for n in range(29):
        otro = e.pedido(L1, L4)
        e.ligar(e.factura(f"BV-{3000 + n}", pz("Codo 90", "40", "10.00")), otro, en_la_app(9))
        e.ligar(e.factura(f"BV-{3100 + n}", MATERIAL_VARIOS), otro, en_la_app(9, 11))
        otros.append(otro)
    solo = [(pe412, [bv1330])]
    juntos = solo + [(otro, []) for otro in otros]

    assert _consultas(solo) == _consultas(juntos)
    [del_pe412, *de_los_otros] = comparacion_por_linea.de_varios(juntos, ve_costos=True)
    assert del_pe412.factura(bv1330.pk).cifra_de_orden == D("6520.00")
    assert _lo_que_da(del_pe412) == _lo_que_da(
        comparacion_por_linea.de(pe412, [bv1330], ve_costos=True)
    )
    for otro, comparacion in zip(otros, de_los_otros, strict=True):
        assert _lo_que_da(comparacion) == _lo_que_da(comparacion_por_linea.de(otro, ve_costos=True))
        assert _cifras(_linea(comparacion, 1))[0] == (40, D("400.00"))


# Caracterización (ticket #166): el orden de las candidatas, sus veredictos y sus casillas no
# dependían de las marcas que las casillas cubren, y no cambiaron al quitarlas. Cada candidata se
# compara sola contra la ligada BV-1380 («Material varios», en empate entre L3 y L4); al lado, la
# marca que daba cada una.

_CANDIDATAS_DE_CADA_MARCA = {
    # «igual»: el importe elige L1.
    "BV-1501": (2, [pz("Codo 90", "100", "10.00")]),
    # «falta»: la descripción elige L2.
    "BV-1502": (3, [pz("Codo 90 largo", "25", "10.00")]),
    # «rebasa»: 25 de los 20 tramos de L5, por su SKU.
    "BV-1503": (4, [tramo("Tubo PVC hidráulico", "25", "150.00", numero="TUB-PVC-4")]),
    # «precio distinto»: los 30 kg de L6 a $45.00, por su SKU.
    "BV-1504": (5, [kg("Alambre galvanizado", "30", "45.00", numero="ALR-16")]),
    # «SKU distinto del número de identificación» y «falta»: L6 por su precio.
    "BV-1505": (6, [kg("Alambre galvanizado", "10", "42.00", numero="ALR-18")]),
    # «dos cantidades» e «igual» por el importe: L2.
    "BV-1506": (7, [CODOS_Y_COPLES]),
    # «no se puede comparar»: L3, del empate de la ligada.
    "BV-1507": (8, [tramo("Tubo PVC sanitario", "4", "180.00")]),
    # Varios conceptos: «igual» en L5, «no está en el pedido» y «rebasa» en L6.
    "BV-1508": (
        9,
        [
            tramo("Tubo PVC hidráulico", "20", "150.00", numero="TUB-PVC-4"),
            LLAVE_DE_PASO,
            kg("Alambre galvanizado", "35", "42.00", numero="ALR-16"),
        ],
    ),
    # No se parece a ninguna línea.
    "BV-1509": (10, [LLAVE_DE_PASO]),
    # Se parece por su anticipo y cuenta $0.00.
    "BV-1510": (11, [anticipo("5000.00")]),
    # Los mismos $1,000.00 que BV-1501, con un flete que la deja más cerca de la falta.
    "BV-1511": (12, [pz("Codo 90", "100", "10.00"), servicio("Flete", "800.00")]),
}


def _candidatas_de_cada_marca(e, pe412) -> dict:
    _ligadas_del_pe412(e, pe412, "BV-1380")
    return {
        folio: e.factura(folio, *conceptos, emitida=en_la_app(dia))
        for folio, (dia, conceptos) in _CANDIDATAS_DE_CADA_MARCA.items()
    }


def _lo_que_se_ve(concepto) -> tuple:
    """Su veredicto, lo que dice y lo que dice cada casilla; sin casillas, solo lo que dice."""
    if concepto.casillas is None:
        return (None, concepto.texto)
    casillas = concepto.casillas
    return (
        casillas.veredicto.name,
        casillas.texto,
        *(c.texto for c in (casillas.sku, casillas.cantidad, casillas.precio)),
    )


def test_caracterizacion_del_orden_y_de_lo_que_se_ve_de_las_candidatas(e, pe412):
    candidatas = _candidatas_de_cada_marca(e, pe412)
    lista = list(candidatas.values())

    con_la_falta = facturas.en_el_orden_del_pedido(pe412, lista, con_la_falta=True)
    sin_la_falta = facturas.en_el_orden_del_pedido(pe412, lista, con_la_falta=False)
    comparaciones = comparacion_por_linea.de_varios([(pe412, [f]) for f in lista], ve_costos=True)
    se_ve = {
        f.folio: [_lo_que_se_ve(c) for c in comparacion.factura(f.pk).conceptos]
        for f, comparacion in zip(lista, comparaciones, strict=True)
    }

    # Los de BV-1501 y BV-1511 empatan en sus pesos: con la falta, BV-1511 la deja más cerca.
    assert [f.folio for f in con_la_falta] == [
        "BV-1508",
        "BV-1503",
        "BV-1504",
        "BV-1511",
        "BV-1501",
        "BV-1507",
        "BV-1506",
        "BV-1505",
        "BV-1502",
        "BV-1510",
        "BV-1509",
    ]
    # Sin la falta, quien no ve costos: solo se empareja por SKU y por cantidad (ADR 0034, enmienda
    # del 2026-12-21), y cada grupo va de la más antigua a la más reciente, sin la cifra de orden.
    assert [f.folio for f in sin_la_falta] == [
        "BV-1501",
        "BV-1503",
        "BV-1504",
        "BV-1508",
        "BV-1510",
        "BV-1511",
        "BV-1502",
        "BV-1505",
        "BV-1506",
        "BV-1507",
        "BV-1509",
    ]
    sin_sku = "el pedido no tiene SKU"
    no_esta = (None, "no está en el pedido")
    assert se_ve == {
        "BV-1501": [
            (
                "AZUL",
                "Coinciden la cantidad y el precio; el pedido no tiene SKU",
                sin_sku,
                "lo que queda (100 pz)",
                "el mismo ($10.00)",
            )
        ],
        "BV-1502": [
            (
                "AZUL",
                "Coincide el precio; el pedido no tiene SKU; la cantidad es parcial",
                sin_sku,
                "25 de 50 pz que quedan",
                "el mismo ($10.00)",
            )
        ],
        "BV-1503": [
            (
                "AMBAR",
                "Coinciden el SKU y el precio: no asegura que sea la misma",
                "el mismo (tub pvc 4)",
                "25 y quedan 20 tramo: rebasa por 5",
                "el mismo ($150.00)",
            )
        ],
        "BV-1504": [
            (
                "AMBAR",
                "Coinciden el SKU y la cantidad: no asegura que sea la misma",
                "el mismo (ALR-16)",
                "lo que queda (30 kg)",
                "$45.00 contra $42.00",
            )
        ],
        "BV-1505": [
            (
                "AMBAR",
                "Solo coincide el precio: no asegura que sea la misma",
                "ALR-18 contra ALR-16",
                "10 de 30 kg que quedan",
                "el mismo ($42.00)",
            )
        ],
        "BV-1506": [
            (
                "AZUL",
                "El pedido no tiene SKU; las cantidades van en otra unidad",
                sin_sku,
                "dos cantidades (1 lote contra 50 pz)",
                "en otra unidad ($500.00 el lote contra $10.00 el pz)",
            )
        ],
        "BV-1507": [
            (
                "AZUL",
                "Coincide el precio; el pedido no tiene SKU; no se sabe cuánto queda",
                sin_sku,
                "no se sabe cuánto queda",
                "el mismo ($180.00)",
            )
        ],
        "BV-1508": [
            (
                "VERDE",
                "Coinciden SKU, cantidad y precio",
                "el mismo (tub pvc 4)",
                "lo que queda (20 tramo)",
                "el mismo ($150.00)",
            ),
            no_esta,
            (
                "AMBAR",
                "Coinciden el SKU y el precio: no asegura que sea la misma",
                "el mismo (ALR-16)",
                "35 y quedan 30 kg: rebasa por 5",
                "el mismo ($42.00)",
            ),
        ],
        "BV-1509": [no_esta],
        "BV-1510": [(None, "anticipo: no se compara por línea")],
        "BV-1511": [
            (
                "AZUL",
                "Coinciden la cantidad y el precio; el pedido no tiene SKU",
                sin_sku,
                "lo que queda (100 pz)",
                "el mismo ($10.00)",
            ),
            no_esta,
        ],
    }


# Sin costos solo se empareja por SKU y por cantidad (ADR 0034, enmienda del 2026-12-21): nada de lo
# que llega a quien no ve costos depende de un precio ni de un importe. Cada caso, con y sin costos;
# los precios, sin IVA.


def pieza(descripcion, cantidad, precio, **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "pieza", "H87", **opciones)


def _con_y_sin_costos(e, pedido, *conceptos, folio="BV-1600") -> tuple:
    """El primer concepto de una factura sola, comparada para quien ve costos y para quien no, y
    sus dos comparaciones."""
    factura = e.factura(folio, *conceptos)
    con = comparacion_por_linea.de(pedido, [factura], ve_costos=True)
    sin = comparacion_por_linea.de(pedido, [factura], ve_costos=False)
    return con.factura(factura.pk).conceptos[0], sin.factura(factura.pk).conceptos[0], con, sin


def _lo_que_dice_sin_costos(comparacion, concepto) -> str:
    """Lo que la barra le dice del concepto a quien no ve costos (`tabla_de_la_comparacion`)."""
    pares = tabla_de_la_comparacion.pares(comparacion, ve_costos=False)
    todos = [*(p for linea in pares.lineas for p in linea.pares), *pares.no_estan]
    [par] = {p.texto for p in todos if p.concepto == concepto.concepto.pk}
    return par


def test_de_y_de_varios_piden_decir_si_ve_costos(e, pe412):
    with pytest.raises(TypeError, match="ve_costos"):
        comparacion_por_linea.de(pe412)
    with pytest.raises(TypeError, match="ve_costos"):
        comparacion_por_linea.de_varios([(pe412, [])])
    # Control: diciéndolo, responde.
    assert len(comparacion_por_linea.de(pe412, ve_costos=False).lineas) == 6


def test_la_varilla_al_mismo_precio_sin_costos_no_tiene_pareja(e):
    pedido = e.pedido(Linea("Varilla 3/8", "50", "pieza", "210.00"))

    con, sin, _, de_quien_no_ve = _con_y_sin_costos(e, pedido, pieza("Varilla 3/8", "48", "210.00"))

    assert _y_su_cantidad(con) == ([1], "por precio", "— ◐ ✓", "48 de 50 pieza que quedan")
    assert (sin.tiene_pareja, sin.marca) == (False, Marca.NO_ESTA_EN_EL_PEDIDO)
    assert _lo_que_dice_sin_costos(de_quien_no_ve, sin) == "sin pareja por SKU ni cantidad"


def test_el_importe_igual_sin_costos_no_da_pareja(e):
    pedido = e.pedido(Linea("Cemento gris", "40", "bulto", "250.00"))

    con, sin, de_quien_ve, _ = _con_y_sin_costos(
        e, pedido, Concepto("Cemento gris", "20", "500.00", "bulto", "XBG")
    )

    assert ([linea.numero for linea in con.lineas], con.por_que) == ([1], PorQue.IMPORTE)
    assert con.importe == _linea(de_quien_ve, 1).esta_factura.importe == D("10000.00")
    assert ([linea.numero for linea in sin.lineas], sin.por_que, sin.tiene_pareja) == (
        [],
        None,
        False,
    )


def test_la_cantidad_empareja_con_y_sin_costos(e):
    pedido = e.pedido(Linea("Cable THW 12", "100", "m", "12.50"))

    con, sin, _, _ = _con_y_sin_costos(
        e, pedido, Concepto("Cable THW 12", "100", "99.00", "m", "MTR")
    )

    assert _pareja(con) == ([1], "por cantidad", "— ✓ ✗")
    assert _pareja(sin) == ([1], "por cantidad", "— ✓")
    assert sin.texto == "Coincide la cantidad; el pedido no tiene SKU; el precio no lo ves"


def test_el_sku_empareja_con_y_sin_costos(e):
    pedido = e.pedido(Linea("Yee PVC 4", "60", "tramo", "96.00", sku="Y-PVC-04"))

    con, sin, _, _ = _con_y_sin_costos(e, pedido, tramo("Yee 4", "60", "101.00", numero="y pvc 04"))

    assert _pareja(con) == ([1], "por SKU", "✓ ✓ ✗")
    assert _pareja(sin) == ([1], "por SKU", "✓ ✓")


def test_sin_costos_el_precio_igual_no_vuelve_segura_la_unidad(e):
    pedido = e.pedido(Linea("Impermeabilizante", "5", "bote", "300.00"))

    con, sin, _, _ = _con_y_sin_costos(
        e, pedido, Concepto("Impermeabilizante", "5", "300.00", "", "H87")
    )

    assert _y_su_cantidad(con) == ([1], "por precio", "— ✓ ✓", "lo que queda (5 bote)")
    assert _pareja(sin) == ([], None, "no está en el pedido")


def test_sin_costos_con_el_mismo_sku_la_cantidad_en_otra_unidad_no_se_juzga(e):
    pedido = e.pedido(Linea("Impermeabilizante", "5", "bote", "300.00", sku="IMP-5"))

    con, sin, _, _ = _con_y_sin_costos(
        e, pedido, Concepto("Impermeabilizante", "5", "300.00", "", "H87", numero="IMP-5")
    )

    assert _y_su_cantidad(sin) == ([1], "por SKU", "✓ ◐", "dos cantidades (5 H87 contra 5 bote)")
    # Control: a quien ve costos, el precio igual vuelve segura la unidad.
    assert _y_su_cantidad(con) == ([1], "por SKU", "✓ ✓ ✓", "lo que queda (5 bote)")


def test_el_grupo_por_mismo_precio_y_unidad_sin_costos_no_se_forma(e):
    pedido = e.pedido(
        Linea("Block 15", "100", "pieza", "14.00"), Linea("Block 20", "100", "pieza", "14.00")
    )

    con, sin, _, _ = _con_y_sin_costos(e, pedido, pieza("Block", "200", "14.00"))

    assert (con.pareja, [linea.numero for linea in con.lineas]) == (Pareja.GRUPO, [1, 2])
    assert (sin.pareja, sin.lineas_posibles, sin.marca) == (
        Pareja.NINGUNA,
        (),
        Marca.NO_ESTA_EN_EL_PEDIDO,
    )


def test_sin_costos_las_que_deja_la_cantidad_al_mismo_precio_quedan_en_empate(e):
    pedido = e.pedido(
        Linea("Block 15", "100", "pieza", "14.00"), Linea("Block 20", "100", "pieza", "14.00")
    )

    con, sin, _, _ = _con_y_sin_costos(e, pedido, pieza("Block", "100", "14.00"))

    assert (con.pareja, [linea.numero for linea in con.lineas]) == (Pareja.GRUPO, [1, 2])
    assert (sin.pareja, sin.texto) == (Pareja.NINGUNA, "puede ser de la línea 1 o de la 2")
    assert sin.marca == Marca.PUEDE_SER_DE_VARIAS


def test_el_grupo_por_mismo_sku_se_forma_con_y_sin_costos(e):
    pedido = e.pedido(
        Linea("Block 15", "100", "pieza", "14.00", sku="BLK"),
        Linea("Block 20", "100", "pieza", "14.00", sku="BLK"),
    )

    con, sin, _, _ = _con_y_sin_costos(e, pedido, pieza("Block", "200", "14.00", numero="BLK"))

    for concepto in (con, sin):
        assert concepto.pareja == Pareja.GRUPO
        assert [linea.numero for linea in concepto.lineas] == [1, 2]
    # A quien ve costos, el precio también las deja a las dos; sin costos, solo el SKU.
    assert (con.por_que, sin.por_que) == (PorQue.PRECIO, PorQue.SKU)


def test_sin_costos_no_se_busca_el_concepto_sin_desglose(e):
    pedido = e.pedido(
        Linea("Material eléctrico", "10", "pieza", "600.00"),
        Linea("Material hidráulico", "20", "pieza", "200.00"),
    )

    con, sin, _, de_quien_no_ve = _con_y_sin_costos(
        e, pedido, lote("Materiales según pedido", "1", "10000.00")
    )

    assert (con.pareja, con.marca) == (Pareja.SIN_DESGLOSE, Marca.EN_EL_CONCEPTO_SIN_DESGLOSE)
    assert [linea.numero for linea in con.lineas] == [1, 2]
    assert (sin.pareja, sin.marca) == (Pareja.NINGUNA, Marca.NO_ESTA_EN_EL_PEDIDO)
    assert _lo_que_dice_sin_costos(de_quien_no_ve, sin) == "sin pareja por SKU ni cantidad"
    assert de_quien_no_ve.lineas[0].esta_factura.importe == 0


def test_sin_costos_la_facturada_completa_va_por_cantidad(e):
    pedido = e.pedido(Linea("Tornillo", "100", "pieza", "11.00"))
    e.ligar(e.factura("BV-1601", pieza("Tornillo", "100", "10.00")), pedido, en_la_app(9))

    [con] = comparacion_por_linea.de(pedido, ve_costos=True).lineas
    [sin] = comparacion_por_linea.de(pedido, ve_costos=False).lineas

    # A quien ve costos, a la línea le faltan $100.00: no está facturada completa.
    assert (con.queda.cantidad, con.queda.importe) == (0, D("100.00"))
    assert con.no_viene_en_esta_factura is True
    # Sin costos, por cantidad: le trajeron las 100 piezas y no le queda nada.
    assert sin.no_viene_en_esta_factura is False


@pytest.mark.parametrize(("ligadas", "completa"), [("99", False), ("101", False), ("100", True)])
def test_sin_costos_la_facturada_completa_es_exacta(e, ligadas, completa):
    pedido = e.pedido(Linea("Tornillo", "100", "pieza", "11.00"))
    concepto = pieza("Tornillo", ligadas, "11.00", numero="TOR")
    RenglonDePedido.objects.filter(pedido=pedido).update(sku="TOR")
    e.ligar(e.factura("BV-1601", concepto), pedido, en_la_app(9))

    [linea] = comparacion_por_linea.de(pedido, ve_costos=False).lineas

    assert linea.no_viene_en_esta_factura is not completa


def test_sin_costos_lo_que_llego_en_otra_unidad_no_la_deja_completa(e):
    pedido = e.pedido(Linea("Tornillo", "100", "pieza", "11.00", sku="TOR"))
    e.ligar(
        e.factura(
            "BV-1601",
            pieza("Tornillo", "100", "11.00", numero="TOR"),
            Concepto("Tornillo", "1", "5.00", "caja", "XBX", numero="TOR"),
        ),
        pedido,
        en_la_app(9),
    )

    [linea] = comparacion_por_linea.de(pedido, ve_costos=False).lineas

    assert linea.queda.cantidad == 0
    assert linea.ya_facturado.otras == ((1, "caja"),)
    assert linea.no_viene_en_esta_factura is True


def test_sin_costos_lo_dice_la_que_ya_no_sigue_pedida_si_nada_se_le_facturo(e):
    """La válvula, recibida y devuelta entera: ya no sigue pedida y le queda 0, sin que nadie se
    la haya facturado. Tampoco por cantidad quedó facturada completa."""
    pedido = e.pedido(
        Linea("Válvula check 2 pulg", "10", "pz", "500.00"),
        Linea("Tornillo", "100", "pieza", "11.00", sku="TOR"),
    )
    valvula = pedido.renglones.get(descripcion="Válvula check 2 pulg")
    e.devolver(e.recibir(pedido, {valvula: "10"}), {valvula: "10"})
    # Control: al tornillo sí le facturaron sus 100 piezas, y también le queda 0.
    e.ligar(
        e.factura("BV-1601", pieza("Tornillo", "100", "11.00", numero="TOR")), pedido, en_la_app(9)
    )

    comparacion = comparacion_por_linea.de(pedido, ve_costos=False)

    de_la_valvula, del_tornillo = comparacion.lineas
    assert (de_la_valvula.ya_facturado.cantidad, de_la_valvula.queda.cantidad) == (0, 0)
    assert (del_tornillo.ya_facturado.cantidad, del_tornillo.queda.cantidad) == (100, 0)
    assert _no_vienen(comparacion) == [1]


def test_sin_costos_las_candidatas_van_por_antiguedad_y_no_por_sus_pesos(e):
    pedido = e.pedido(Linea("Tubo galvanizado", "100", "tramo", "120.00", sku="TUB-1"))
    f_a = e.factura("F-A", tramo("Tubo", "75", "120.00", numero="TUB-1"), emitida=en_la_app(2))
    f_b = e.factura("F-B", tramo("Tubo", "25", "120.00", numero="TUB-1"), emitida=en_la_app(1))

    con_costos = facturas.en_el_orden_del_pedido(pedido, [f_a, f_b], con_la_falta=True)
    sin_costos = facturas.en_el_orden_del_pedido(pedido, [f_a, f_b], con_la_falta=False)

    assert [f.folio for f in con_costos] == ["F-A", "F-B"]
    assert [f.folio for f in sin_costos] == ["F-B", "F-A"]


def _lo_que_se_le_pinta(pedido, candidatas, *, ve_costos: bool) -> tuple:
    """Los pares de la barra con las candidatas marcadas, lo que tiene el pedido y el orden de las
    candidatas: lo que llega a la pantalla."""
    de_las_marcadas = comparacion_por_linea.de(pedido, candidatas, ve_costos=ve_costos)
    del_pedido = comparacion_por_linea.de(pedido, ve_costos=ve_costos)
    return (
        tabla_de_la_comparacion.pares(de_las_marcadas, ve_costos=ve_costos),
        lo_que_tiene_el_pedido.de(del_pedido, ve_costos=ve_costos),
        [
            f.folio
            for f in facturas.en_el_orden_del_pedido(pedido, candidatas, con_la_falta=ve_costos)
        ],
    )


def test_sin_costos_lo_que_se_pinta_no_depende_del_precio_de_las_lineas(e):
    """El mismo pedido, sus ligadas y sus candidatas, con el precio de la varilla de 3/8 en
    $210.00 y luego en $180.00, el de la de 1/2."""
    pedido = e.pedido(
        Linea("Varilla 3/8", "50", "pieza", "210.00"),
        Linea("Varilla 1/2", "30", "pieza", "180.00"),
    )
    e.ligar(e.factura("BV-1601", pieza("Varilla", "20", "210.00")), pedido, en_la_app(9))
    candidatas = [
        e.factura("BV-1602", pieza("Varilla 3/8", "30", "210.00"), emitida=en_la_app(2)),
        e.factura("BV-1603", pieza("Alambre", "50", "15.00"), emitida=en_la_app(3)),
    ]
    con_210 = _lo_que_se_le_pinta(pedido, candidatas, ve_costos=True)
    sin_210 = _lo_que_se_le_pinta(pedido, candidatas, ve_costos=False)

    RenglonDePedido.objects.filter(pedido=pedido, descripcion="Varilla 3/8").update(
        precio=D("180.00")
    )
    con_180 = _lo_que_se_le_pinta(pedido, candidatas, ve_costos=True)
    sin_180 = _lo_que_se_le_pinta(pedido, candidatas, ve_costos=False)

    assert sin_180 == sin_210
    # Control: a quien ve costos, las parejas sí cambian con el precio.
    assert con_180[0] != con_210[0]
    # Con $210.00, la ligada y BV-1602 van a la 3/8 por su precio; con $180.00, ninguna línea
    # tiene ese precio: BV-1602 va a la 1/2 y el alambre a la 3/8, por su cantidad.
    assert [linea.numero for linea in con_210[0].lineas] == [1]
    assert [linea.numero for linea in con_180[0].lineas] == [1, 2]
    # Y sin costos sí hay parejas que pintar: por la cantidad.
    assert [linea.numero for linea in sin_210[0].lineas] == [1, 2]
