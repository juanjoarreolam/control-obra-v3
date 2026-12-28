"""Las casillas y el veredicto de cada concepto en la comparación por línea (spec #150, ticket
#151): `compras.comparacion_por_linea.de(pedido, se_suman, ve_costos=...)`.

Los datos son los comunes de la spec #150, armados aquí con `compras.tests.facturas_con_conceptos`:
su empresa, su obra y su proveedor no son los del caso, pero la comparación no los lee. Tomás liga
en la obra (rol de compras: edita pedidos y ve costos); Inés es administradora, sin rol en ninguna
obra, y no ve costos. Cada prueba pregunta con lo que ve quien mira (`puede` con `VER_COSTOS` en
la obra).

El PE-412, emitido, con lo que sigue pedido de cada línea (la 4 se emitió por 12 y se cancelaron 2):

| L1  | Tubo PVC 4" sanitario          | 60 tramo | $385.00    | TUB-PVC-4 |
| L2  | Tubo PVC 2" sanitario          | 60 tramo | $142.00    | TUB-PVC-2 |
| L3  | Codo PVC 2" 90°                | 40 pza   | $18.90     | CODO-2-90 |
| L4  | Yee PVC 4"                     | 10 pza   | $96.00     | YEE-4     |
| L5  | Pegamento PVC 1 L              | 12 pza   | $210.00    |           |
| L6  | Varilla corrugada 3/8"         | 2 ton    | $21,500.00 | VAR-38    |
| L7  | Malla electrosoldada 6-6/10-10 | 5 rollo  | $1,850.00  | MALLA-66  |
| L8  | Abrazadera 4"                  | 20 pza   | $35.00     |           |
| L9  | Abrazadera 2"                  | 20 pza   | $28.00     |           |
| L10 | Coladera de piso               | 6 pza    | $145.00    |           |

Sus ligadas: BV-1990 (1 dic, la coladera de L10 por precio y una maniobra sin línea) y BV-1991
(1 dic, una abrazadera en empate entre L8 y L9). Las facturas por ligar BV-2001 a BV-2008 y BV-2013
son las del caso (`_POR_LIGAR`), con IVA al 16 % salvo el codo de BV-2005, al 8 %.
"""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import comparacion_por_linea
from compras.comparacion_por_linea import Casilla, Casillas, Estado, Veredicto
from compras.models import RenglonDePedido
from compras.tests.facturas_con_conceptos import Concepto, Escenario, Linea, en_la_app
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

COINCIDE, DISTINTO, PARCIAL, SIN_DATO = (
    Estado.COINCIDE,
    Estado.DISTINTO,
    Estado.PARCIAL,
    Estado.SIN_DATO,
)
VERDE, AMBAR, AZUL = Veredicto.VERDE, Veredicto.AMBAR, Veredicto.AZUL

L1 = Linea('Tubo PVC 4" sanitario', "60", "tramo", "385.00", sku="TUB-PVC-4")
L2 = Linea('Tubo PVC 2" sanitario', "60", "tramo", "142.00", sku="TUB-PVC-2")
L3 = Linea('Codo PVC 2" 90°', "40", "pza", "18.90", sku="CODO-2-90")
L4 = Linea('Yee PVC 4"', "12", "pza", "96.00", sku="YEE-4")
L5 = Linea("Pegamento PVC 1 L", "12", "pza", "210.00")
L6 = Linea('Varilla corrugada 3/8"', "2", "ton", "21500.00", sku="VAR-38")
L7 = Linea("Malla electrosoldada 6-6/10-10", "5", "rollo", "1850.00", sku="MALLA-66")
L8 = Linea('Abrazadera 4"', "20", "pza", "35.00")
L9 = Linea('Abrazadera 2"', "20", "pza", "28.00")
L10 = Linea("Coladera de piso", "6", "pza", "145.00")


def pz(descripcion, cantidad, precio, numero="", **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "pza", "H87", numero=numero, **opciones)


def tramo(descripcion, cantidad, precio, numero="", **opciones) -> Concepto:
    return Concepto(descripcion, cantidad, precio, "tramo", "XTU", numero=numero, **opciones)


def kg(descripcion, cantidad, precio, numero="") -> Concepto:
    return Concepto(descripcion, cantidad, precio, "kg", "KGM", numero=numero)


def m2(descripcion, cantidad, precio, numero="") -> Concepto:
    return Concepto(descripcion, cantidad, precio, "m2", "MTK", numero=numero)


def servicio(descripcion, precio) -> Concepto:
    return Concepto(descripcion, "1", precio, "servicio", "E48", numero="")


def lote(descripcion, precio, numero="") -> Concepto:
    return Concepto(descripcion, "1", precio, "lote", "XLT", numero=numero)


TUBO_DE_2 = tramo("TUBO PVC 2 SANITARIO", "15", "142.00", "TUB-PVC-2")

# Cada factura por ligar del caso: su día de emisión en diciembre y sus conceptos.
_POR_LIGAR = {
    "BV-2001": (
        2,
        [
            tramo("TUBO PVC 4 SANITARIO", "60", "385.00", "TUB-PVC-4"),
            pz("YEE PVC 4", "10", "96.00", "Y-PVC-04"),
        ],
    ),
    "BV-2002": (
        3,
        [
            tramo("TUBO PVC 2 SANITARIO", "50", "142.00", "TUB-PVC-2"),
            pz("CODO PVC 2 90", "40", "19.40", "CODO-2-90"),
        ],
    ),
    "BV-2003": (4, [tramo("TUBO PVC 4 SANITARIO", "40", "392.00", "TUB-PVC-4")]),
    "BV-2004": (
        5,
        [
            pz("PEGAMENTO P/PVC 1LT", "12", "210.00", "PEG-1L"),
            kg("VARILLA CORRUGADA 3/8", "2000", "21.50", "VAR-38"),
            m2("MALLA ELECTROSOLDADA 6-6/10-10", "100", "92.50", "MALLA-66"),
        ],
    ),
    "BV-2005": (
        6,
        [servicio("FLETE", "850.00"), pz('Codo PVC 2" 90 grados', "40", "18.90", iva="8")],
    ),
    "BV-2006": (7, [pz("ABRAZADERA 4 PULG", "20", "35.00", "ABR-4")]),
    "BV-2007": (8, [Concepto("Anticipo", "1", "5000.00", "", "ACT", numero="", clave="84111506")]),
    "BV-2008": (9, [TUBO_DE_2] * 4),
    "BV-2013": (12, [lote("MATERIAL PE-98", "5000.00")]),
}


@pytest.fixture
def e(archivos_en_memoria):
    return Escenario(archivos_en_memoria)


@pytest.fixture
def tomas(e):
    tomas = crear_usuario("tomas")
    asignar(tomas, "compras", e.obra)
    return tomas


@pytest.fixture
def ines(e):
    return crear_administrador("ines")


@pytest.fixture
def pe412(e):
    pedido = e.pedido(L1, L2, L3, L4, L5, L6, L7, L8, L9, L10)
    RenglonDePedido.objects.filter(pedido=pedido, descripcion=L4.descripcion).update(regresada=2)
    coladera_y_maniobra = e.factura(
        "BV-1990",
        pz("COLADERA PISO", "2", "145.00"),
        servicio("MANIOBRA", "300.00"),
        emitida=en_la_app(1),
    )
    abrazadera = e.factura("BV-1991", pz("ABRAZADERA", "20", "31.00"), emitida=en_la_app(1))
    e.ligar(coladera_y_maniobra, pedido, en_la_app(1, 10))
    e.ligar(abrazadera, pedido, en_la_app(1, 11))
    return pedido


def _facturas(e, *folios: str) -> list:
    """Las facturas por ligar del caso, cada una con su fecha de emisión."""
    facturas = []
    for folio in folios:
        dia, conceptos = _POR_LIGAR[folio]
        facturas.append(e.factura(folio, *conceptos, emitida=en_la_app(dia)))
    return facturas


def _de(pedido, facturas, quien):
    """La comparación de `pedido` con esas facturas, para `quien`."""
    ve_costos = puede(quien, Accion.VER_COSTOS, pedido.obra)
    return comparacion_por_linea.de(pedido, facturas, ve_costos=ve_costos)


def _conceptos(comparacion, factura) -> tuple:
    return comparacion.factura(factura.pk).conceptos


def _de_la_factura(e, pedido, folio, quien, *otras: str):
    """Los conceptos de la factura `folio` marcada con `otras` (por folio)."""
    facturas = _facturas(e, folio, *otras)
    return _conceptos(_de(pedido, facturas, quien), facturas[0])


def _pareja(concepto) -> tuple:
    por_que = concepto.por_que.value if concepto.por_que else None
    return [linea.numero for linea in concepto.lineas], por_que


def _juicio(casilla) -> tuple | None:
    """Su estado y lo que dice; None si no la recibe."""
    return None if casilla is None else (casilla.estado, casilla.texto)


def _sku(concepto) -> tuple:
    return _juicio(concepto.casillas.sku)


def _cantidad(concepto) -> tuple:
    return _juicio(concepto.casillas.cantidad)


def _precio(concepto) -> tuple | None:
    return _juicio(concepto.casillas.precio)


# Cada concepto con pareja dice por separado si coinciden su SKU, su cantidad y su precio, con su
# estado y los dos valores; las parejas y su regla no cambian.


def test_tub_pvc_4_de_bv2001_coincide_en_los_tres(e, pe412, tomas):
    tubo, _ = _de_la_factura(e, pe412, "BV-2001", tomas)

    assert _pareja(tubo) == ([1], "por SKU")
    assert tubo.casillas.sku == Casilla(COINCIDE, "TUB-PVC-4", "TUB-PVC-4", "el mismo (TUB-PVC-4)")
    assert tubo.casillas.cantidad == Casilla(
        COINCIDE, "60 tramo", "60 tramo", "lo que queda (60 tramo)"
    )
    assert tubo.casillas.precio == Casilla(COINCIDE, "$385.00", "$385.00", "el mismo ($385.00)")


def test_y_pvc_04_de_bv2001_tiene_otro_sku(e, pe412, tomas):
    _, yee = _de_la_factura(e, pe412, "BV-2001", tomas)

    assert _pareja(yee) == ([4], "por precio")
    assert yee.casillas.sku == Casilla(DISTINTO, "Y-PVC-04", "YEE-4", "Y-PVC-04 contra YEE-4")
    # Lo que sigue pedido: se emitieron 12 y se cancelaron 2.
    assert yee.casillas.cantidad == Casilla(COINCIDE, "10 pza", "10 pza", "lo que queda (10 pza)")
    assert yee.casillas.precio == Casilla(COINCIDE, "$96.00", "$96.00", "el mismo ($96.00)")


def _parejas(comparacion) -> list:
    return [(f.factura.folio, [_pareja(c) for c in f.conceptos]) for f in comparacion.facturas]


def test_con_bv2001_a_bv2005_las_parejas_y_su_regla_son_las_de_hoy(e, pe412, tomas):
    marcadas = _facturas(e, "BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005")

    comparacion = _de(pe412, marcadas, tomas)

    assert _parejas(comparacion) == [
        ("BV-1990", [([10], "por precio"), ([], None)]),
        ("BV-1991", [([], None)]),
        ("BV-2001", [([1], "por SKU"), ([4], "por precio")]),
        ("BV-2002", [([2], "por SKU"), ([3], "por SKU")]),
        ("BV-2003", [([1], "por SKU")]),
        ("BV-2004", [([5], "por precio"), ([6], "por SKU"), ([7], "por SKU")]),
        ("BV-2005", [([], None), ([3], "por precio")]),
    ]
    [abrazadera] = comparacion.ligadas[1].conceptos
    assert [linea.numero for linea in abrazadera.lineas_posibles] == [8, 9]


def test_a_ines_con_bv2001_a_bv2005_solo_se_empareja_por_sku_y_cantidad(e, pe412, tomas, ines):
    """Sin costos, los pasos del precio y del importe no se corren (ADR 0034, enmienda del
    2026-12-21): la yee y el pegamento se emparejan por su cantidad; la coladera de BV-1990 (2 de
    6) y el codo de BV-2005 (L3 ya la cubrió el de BV-2002) se quedan sin pareja."""
    marcadas = _facturas(e, "BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005")

    comparacion = _de(pe412, marcadas, ines)

    assert _parejas(comparacion) == [
        ("BV-1990", [([], None), ([], None)]),
        ("BV-1991", [([], None)]),
        ("BV-2001", [([1], "por SKU"), ([4], "por cantidad")]),
        ("BV-2002", [([2], "por SKU"), ([3], "por SKU")]),
        ("BV-2003", [([1], "por SKU")]),
        ("BV-2004", [([5], "por cantidad"), ([6], "por SKU"), ([7], "por SKU")]),
        ("BV-2005", [([], None), ([], None)]),
    ]
    # La abrazadera de BV-1991 empata igual, por su cantidad: 20 pza en L8 y en L9.
    [abrazadera] = comparacion.ligadas[1].conceptos
    assert [linea.numero for linea in abrazadera.lineas_posibles] == [8, 9]
    # Control: a Tomás, con las mismas facturas, la coladera sí se empareja por su precio.
    assert _parejas(_de(pe412, marcadas, tomas))[0] == (
        "BV-1990",
        [([10], "por precio"), ([], None)],
    )


def test_sin_costos_no_recibe_la_casilla_de_precio(e, pe412):
    [bv2001] = _facturas(e, "BV-2001")

    tubo, _ = _conceptos(comparacion_por_linea.de(pe412, [bv2001], ve_costos=False), bv2001)

    assert tubo.casillas.precio is None
    # Control: la de cantidad sí llega.
    assert _cantidad(tubo) == (COINCIDE, "lo que queda (60 tramo)")


# SKU: coincide si son iguales normalizados; distinto con sus dos valores; sin dato, con su razón,
# si a la línea o al concepto le falta.


def test_un_numero_que_normalizado_es_el_sku_coincide(e, pe412, tomas):
    factura = e.factura("BV-2020", tramo("TUBO PVC 4", "60", "385.00", "tub pvc 4"))

    [tubo] = _conceptos(_de(pe412, [factura], tomas), factura)

    assert _pareja(tubo) == ([1], "por SKU")
    assert tubo.casillas.sku == Casilla(COINCIDE, "tub pvc 4", "TUB-PVC-4", "el mismo (TUB-PVC-4)")


def test_peg_1l_en_una_linea_sin_sku_no_tiene_dato(e, pe412, tomas):
    pegamento, _, _ = _de_la_factura(e, pe412, "BV-2004", tomas)

    assert _pareja(pegamento) == ([5], "por precio")
    assert pegamento.casillas.sku == Casilla(
        SIN_DATO, "PEG-1L", "", "el pedido no tiene SKU", "el pedido no tiene SKU"
    )


def test_el_codo_sin_numero_de_bv2005_no_tiene_dato(e, pe412, tomas):
    flete, codo = _de_la_factura(e, pe412, "BV-2005", tomas)

    assert _pareja(codo) == ([3], "por precio")
    assert codo.casillas.sku == Casilla(
        SIN_DATO, "", "CODO-2-90", "la factura no trae número", "la factura no trae número"
    )
    # El flete no está en el pedido: sin casillas.
    assert (flete.texto, flete.casillas, flete.veredicto) == ("no está en el pedido", None, None)


def test_sin_sku_en_la_linea_ni_numero_en_el_concepto_dice_que_el_pedido_no_tiene_sku(
    e, pe412, tomas
):
    # La coladera de la ligada BV-1990, sin número, en L10, que no tiene SKU.
    comparacion = _de(pe412, [], tomas)
    coladera, _ = comparacion.ligadas[0].conceptos

    assert _pareja(coladera) == ([10], "por precio")
    assert _sku(coladera) == (SIN_DATO, "el pedido no tiene SKU")
    # Las ligadas también llevan sus casillas: 2 de las 6 que quedaban.
    assert _cantidad(coladera) == (PARCIAL, "2 de 6 pza que quedan")


# Cantidad: los conceptos de una factura en la misma línea se suman y se comparan con lo que le
# quedaba antes de esa factura: coincide, parcial si no llega, distinta si rebasa.


@pytest.mark.parametrize(
    ("cantidad", "juicio"),
    [
        ("59", (PARCIAL, "59 de 60 tramo que quedan")),
        ("60", (COINCIDE, "lo que queda (60 tramo)")),
        ("61", (DISTINTO, "61 y quedan 60 tramo: rebasa por 1")),
    ],
)
def test_los_bordes_de_la_cantidad_en_la_linea_2(e, pe412, tomas, cantidad, juicio):
    factura = e.factura("BV-2021", tramo("TUBO PVC 2", cantidad, "142.00", "TUB-PVC-2"))

    [tubo] = _conceptos(_de(pe412, [factura], tomas), factura)

    assert _pareja(tubo) == ([2], "por SKU")
    assert _cantidad(tubo) == juicio
    assert (tubo.casillas.cantidad.del_concepto, tubo.casillas.cantidad.de_la_linea) == (
        f"{cantidad} tramo",
        "60 tramo",
    )


def test_los_cuatro_conceptos_de_bv2008_juntos_coinciden(e, pe412, tomas):
    conceptos = _de_la_factura(e, pe412, "BV-2008", tomas)

    assert [_cantidad(c) for c in conceptos] == [
        (COINCIDE, "con los otros 3 conceptos de esta factura: lo que queda (60 tramo)")
    ] * 4
    assert [c.casillas.cantidad.del_concepto for c in conceptos] == ["15 tramo"] * 4


def test_dos_conceptos_de_una_factura_en_una_linea_dicen_el_otro(e, pe412, tomas):
    mitad = tramo("TUBO PVC 2", "30", "142.00", "TUB-PVC-2")
    factura = e.factura("BV-2022", mitad, mitad)

    conceptos = _conceptos(_de(pe412, [factura], tomas), factura)

    assert [_cantidad(c) for c in conceptos] == [
        (COINCIDE, "con el otro concepto de esta factura: lo que queda (60 tramo)")
    ] * 2


def test_bv2002_con_bv2008_el_tubo_de_bv2002_es_parcial_y_los_de_bv2008_rebasan(e, pe412, tomas):
    bv2002, bv2008 = _facturas(e, "BV-2002", "BV-2008")

    comparacion = _de(pe412, [bv2002, bv2008], tomas)

    tubo, _ = _conceptos(comparacion, bv2002)
    assert _cantidad(tubo) == (PARCIAL, "50 de 60 tramo que quedan")
    assert [_cantidad(c) for c in _conceptos(comparacion, bv2008)] == [
        (
            DISTINTO,
            "con los otros 3 conceptos de esta factura: 60 y quedan 10 tramo: rebasa por 50",
        )
    ] * 4


def test_bv2003_sola_es_parcial(e, pe412, tomas):
    [tubo] = _de_la_factura(e, pe412, "BV-2003", tomas)

    assert _cantidad(tubo) == (PARCIAL, "40 de 60 tramo que quedan")


def test_bv2003_con_bv2001_rebasa_lo_que_ya_no_queda(e, pe412, tomas):
    bv2001, bv2003 = _facturas(e, "BV-2001", "BV-2003")

    [tubo] = _conceptos(_de(pe412, [bv2001, bv2003], tomas), bv2003)

    assert _cantidad(tubo) == (DISTINTO, "40 y ya no queda nada: rebasa por 40")


def test_una_factura_repetida_se_suma_una_vez(e, pe412, tomas):
    [bv2001] = _facturas(e, "BV-2001")

    tubo, _ = _conceptos(_de(pe412, [bv2001, bv2001], tomas), bv2001)

    assert _cantidad(tubo) == (COINCIDE, "lo que queda (60 tramo)")


def test_var_38_en_kilogramos_coincide_con_las_toneladas(e, pe412, tomas):
    _, varilla, _ = _de_la_factura(e, pe412, "BV-2004", tomas)

    assert _pareja(varilla) == ([6], "por SKU")
    assert varilla.casillas.cantidad == Casilla(
        COINCIDE, "2,000 kg", "2 ton", "lo que queda (2 ton)"
    )


def test_malla_66_en_otra_unidad_no_juzga_la_cantidad(e, pe412, tomas):
    _, _, malla = _de_la_factura(e, pe412, "BV-2004", tomas)

    assert _pareja(malla) == ([7], "por SKU")
    assert _cantidad(malla) == (PARCIAL, "dos cantidades (100 m2 contra 5 rollo)")


def test_abr_4_en_la_linea_del_empate_de_bv1991_no_sabe_cuanto_queda(e, pe412, tomas):
    [abrazadera] = _de_la_factura(e, pe412, "BV-2006", tomas)

    assert _pareja(abrazadera) == ([8], "por precio")
    assert _cantidad(abrazadera) == (PARCIAL, "no se sabe cuánto queda")
    # Control: el precio sí se juzga.
    assert _precio(abrazadera) == (COINCIDE, "el mismo ($35.00)")


# Precio: con unidad segura, la prueba de «precio distinto» a $1, aunque la cantidad rebase. Sin
# unidad segura, el precio igual tal como viene la vuelve segura; si no es igual, «en otra unidad».


@pytest.mark.parametrize(
    ("precio", "importe", "casilla"),
    [
        ("18.925", D("757.00"), Casilla(COINCIDE, "$18.925", "$18.90", "el mismo ($18.90)")),
        (
            "18.92525",
            D("757.01"),
            Casilla(DISTINTO, "$18.9253", "$18.90", "$18.9253 contra $18.90"),
        ),
    ],
)
def test_los_bordes_del_precio_de_un_codo_en_la_linea_3(e, pe412, tomas, precio, importe, casilla):
    factura = e.factura("BV-2023", pz("CODO PVC 2 90", "40", precio, "CODO-2-90"))

    [codo] = _conceptos(_de(pe412, [factura], tomas), factura)

    assert (_pareja(codo), codo.importe) == (([3], "por SKU"), importe)
    assert codo.casillas.precio == casilla


def test_el_codo_de_bv2002_tiene_otro_precio(e, pe412, tomas):
    _, codo = _de_la_factura(e, pe412, "BV-2002", tomas)

    assert codo.casillas.precio == Casilla(DISTINTO, "$19.40", "$18.90", "$19.40 contra $18.90")
    # Control: la cantidad coincide.
    assert _cantidad(codo) == (COINCIDE, "lo que queda (40 pza)")


def test_dos_precios_iguales_a_centavos_se_leen_distintos_con_sus_decimales(e, tomas):
    pedido = e.pedido(
        Linea("Taquete de plástico", "1000", "pza", "0.121", sku="TAQ-1"),
        Linea("Malla sombra", "3", "rollo", "3.7625", sku="MALLA-S"),
    )
    factura = e.factura(
        "BV-2025",
        pz("TAQUETE", "1000", "0.1249", "TAQ-1"),
        m2("MALLA SOMBRA", "90", "0.1254", "MALLA-S"),
    )

    taquete, malla = _conceptos(_de(pedido, [factura], tomas), factura)

    assert taquete.casillas.precio == Casilla(
        DISTINTO, "$0.1249", "$0.121", "$0.1249 contra $0.121"
    )
    assert _precio(malla) == (PARCIAL, "en otra unidad ($0.1254 el m2 contra $3.7625 el rollo)")


def test_bv2003_con_bv2001_rebasa_y_tiene_otro_precio(e, pe412, tomas):
    bv2001, bv2003 = _facturas(e, "BV-2001", "BV-2003")

    [tubo] = _conceptos(_de(pe412, [bv2001, bv2003], tomas), bv2003)

    assert (_cantidad(tubo)[0], _precio(tubo)) == (DISTINTO, (DISTINTO, "$392.00 contra $385.00"))


def test_el_precio_de_var_38_se_convierte_a_la_tonelada(e, pe412, tomas):
    _, varilla, _ = _de_la_factura(e, pe412, "BV-2004", tomas)

    assert varilla.casillas.precio == Casilla(
        COINCIDE, "$21,500.00", "$21,500.00", "el mismo ($21,500.00)"
    )


def test_el_precio_de_malla_66_va_en_otra_unidad(e, pe412, tomas):
    _, _, malla = _de_la_factura(e, pe412, "BV-2004", tomas)

    assert malla.casillas.precio == Casilla(
        PARCIAL,
        "$92.50 el m2",
        "$1,850.00 el rollo",
        "en otra unidad ($92.50 el m2 contra $1,850.00 el rollo)",
        "las cantidades van en otra unidad",
    )


def test_el_precio_igual_vuelve_segura_la_unidad_y_la_cantidad_coincide(e, tomas):
    pedido = e.pedido(Linea("Arena", "6", "m3", "380.00"))
    factura = e.factura("BV-2024", Concepto("ARENA", "6", "380.00", "viaje", "E54", numero=""))

    [arena] = _conceptos(_de(pedido, [factura], tomas), factura)

    assert _pareja(arena) == ([1], "por precio")
    assert _precio(arena) == (COINCIDE, "el mismo ($380.00)")
    assert arena.casillas.cantidad == Casilla(COINCIDE, "6 viaje", "6 m3", "lo que queda (6 m3)")


# Veredicto: verde con las tres en «coincide», ámbar con alguna distinta y azul en los demás casos.


def test_verde_con_los_tres(e, pe412, tomas):
    bv2001, bv2004 = _facturas(e, "BV-2001", "BV-2004")
    comparacion = _de(pe412, [bv2001, bv2004], tomas)
    tubo, _ = _conceptos(comparacion, bv2001)
    _, varilla, _ = _conceptos(comparacion, bv2004)

    assert (tubo.veredicto, varilla.veredicto) == (VERDE, VERDE)
    assert VERDE.value == "coinciden en todo"


def test_ambar_con_alguno_distinto(e, pe412, tomas):
    bv2001, bv2002, bv2003 = _facturas(e, "BV-2001", "BV-2002", "BV-2003")
    comparacion = _de(pe412, [bv2001, bv2002, bv2003], tomas)
    _, yee = _conceptos(comparacion, bv2001)
    _, codo = _conceptos(comparacion, bv2002)
    [tubo] = _conceptos(comparacion, bv2003)

    assert [yee.veredicto, codo.veredicto, tubo.veredicto] == [AMBAR] * 3
    assert AMBAR.value == "no asegura"


def test_azul_en_los_demas_casos(e, pe412, tomas):
    bv2002, bv2004, bv2006 = _facturas(e, "BV-2002", "BV-2004", "BV-2006")
    comparacion = _de(pe412, [bv2002, bv2004, bv2006], tomas)
    tubo, _ = _conceptos(comparacion, bv2002)
    pegamento, _, malla = _conceptos(comparacion, bv2004)
    [abrazadera] = _conceptos(comparacion, bv2006)
    _, codo = _de_la_factura(e, pe412, "BV-2005", tomas)

    assert [
        tubo.veredicto,
        pegamento.veredicto,
        malla.veredicto,
        codo.veredicto,
        abrazadera.veredicto,
    ] == [AZUL] * 5
    assert AZUL.value == "sin asegurar"


def test_el_codo_de_bv2005_con_bv2002_rebasa_y_sale_ambar(e, pe412, tomas):
    bv2002, bv2005 = _facturas(e, "BV-2002", "BV-2005")

    _, codo = _conceptos(_de(pe412, [bv2002, bv2005], tomas), bv2005)

    assert _cantidad(codo) == (DISTINTO, "40 y ya no queda nada: rebasa por 40")
    assert codo.veredicto == AMBAR


# Quien no ve costos no recibe la casilla de precio: su veredicto, solo con SKU y cantidad, nunca
# es verde.


def test_ines_no_recibe_el_precio_y_el_tubo_de_bv2001_sale_azul(e, pe412, tomas, ines):
    [bv2001] = _facturas(e, "BV-2001")

    tubo_de_ines, _ = _conceptos(_de(pe412, [bv2001], ines), bv2001)
    tubo_de_tomas, _ = _conceptos(_de(pe412, [bv2001], tomas), bv2001)

    assert (tubo_de_ines.casillas.precio, tubo_de_ines.veredicto) == (None, AZUL)
    assert [_sku(tubo_de_ines)[0], _cantidad(tubo_de_ines)[0]] == [COINCIDE, COINCIDE]
    assert tubo_de_tomas.veredicto == VERDE


def test_ines_ve_azul_el_codo_de_bv2002(e, pe412, tomas, ines):
    [bv2002] = _facturas(e, "BV-2002")

    _, codo_de_ines = _conceptos(_de(pe412, [bv2002], ines), bv2002)
    _, codo_de_tomas = _conceptos(_de(pe412, [bv2002], tomas), bv2002)

    assert (codo_de_ines.casillas.precio, codo_de_ines.veredicto) == (None, AZUL)
    assert codo_de_tomas.veredicto == AMBAR


def test_a_ines_la_abrazadera_de_bv2006_empata_entre_l8_y_l9(e, pe412, tomas, ines):
    """Sin SKU en L8 ni en L9 y con 20 pza en las dos, a quien no ve costos solo el precio la
    elegiría: empata, sin casillas."""
    [abrazadera] = _de_la_factura(e, pe412, "BV-2006", ines)

    assert (abrazadera.casillas, abrazadera.texto) == (None, "puede ser de la línea 8 o de la 9")
    # Control: a quien ve costos, el precio la empareja con L8 y dice que coincide.
    [de_tomas] = _de_la_factura(e, pe412, "BV-2006", tomas)
    assert (de_tomas.veredicto, de_tomas.casillas.texto) == (
        AZUL,
        "Coincide el precio; el pedido no tiene SKU; no se sabe cuánto queda",
    )


def test_ines_ve_ambar_el_tubo_de_bv2003_que_rebasa(e, pe412, ines):
    bv2001, bv2003 = _facturas(e, "BV-2001", "BV-2003")

    [tubo] = _conceptos(_de(pe412, [bv2001, bv2003], ines), bv2003)

    assert (tubo.casillas.precio, _cantidad(tubo)[0], tubo.veredicto) == (None, DISTINTO, AMBAR)


# El empate, el anticipo y el concepto sin desglose no llevan casillas ni veredicto.


def test_el_empate_no_lleva_casillas(e, tomas):
    pedido = e.pedido(L8, L9)
    factura = e.factura("BV-2025", pz("ABRAZADERA", "20", "31.00"))

    [abrazadera] = _conceptos(_de(pedido, [factura], tomas), factura)

    assert abrazadera.texto == "puede ser de la línea 1 o de la 2"
    assert (abrazadera.casillas, abrazadera.veredicto) == (None, None)


def test_el_anticipo_no_lleva_casillas(e, pe412, tomas):
    [anticipo] = _de_la_factura(e, pe412, "BV-2007", tomas)

    assert anticipo.texto == "anticipo: no se compara por línea"
    assert (anticipo.casillas, anticipo.veredicto) == (None, None)


def test_el_concepto_sin_desglose_no_lleva_casillas(e, tomas):
    pe98 = e.pedido(
        Linea("Block 15×20×40", "500", "pza", "9.80"), Linea("Mortero", "10", "bulto", "10.00")
    )

    [material] = _de_la_factura(e, pe98, "BV-2013", tomas)

    assert material.texto == "en el concepto sin desglose"
    assert (material.casillas, material.veredicto) == (None, None)


# Un concepto que se compara contra un grupo lleva sus casillas contra el grupo.


def test_contra_el_grupo_de_dos_cintas_coincide_en_los_tres(e, tomas):
    cinta = Linea('Cinta teflón ½"', "10", "pza", "12.00", sku="TEF-12")
    pedido = e.pedido(cinta, cinta)
    factura = e.factura("BV-2026", pz("CINTA TEFLON", "20", "12.00", "TEF-12"))

    [concepto] = _conceptos(_de(pedido, [factura], tomas), factura)

    # El SKU deja las dos y el precio también: la regla de hoy.
    assert concepto.pareja == comparacion_por_linea.Pareja.GRUPO
    assert _pareja(concepto) == ([1, 2], "por precio")
    assert [_sku(concepto), _cantidad(concepto), _precio(concepto)] == [
        (COINCIDE, "el mismo (TEF-12)"),
        (COINCIDE, "lo que queda (20 pza)"),
        (COINCIDE, "el mismo ($12.00)"),
    ]
    assert concepto.veredicto == VERDE


def test_contra_un_grupo_de_precios_distintos_el_precio_es_el_del_grupo(e, tomas):
    pedido = e.pedido(
        Linea("Cople 4 pulg", "10", "pz", "35.00", sku="CP-4"),
        Linea("Cople 4 pulg reforzado", "10", "pz", "40.00", sku="CP-4"),
    )
    justo = e.factura("BV-2027", pz("COPLE", "20", "37.50", "CP-4"))
    caro = e.factura("BV-2028", pz("COPLE", "20", "38.00", "CP-4"))

    [de_justo] = _conceptos(_de(pedido, [justo], tomas), justo)
    [de_caro] = _conceptos(_de(pedido, [caro], tomas), caro)

    # 10 a $35.00 y 10 a $40.00: $750.00.
    assert _precio(de_justo) == (COINCIDE, "el mismo ($37.50)")
    assert _precio(de_caro) == (DISTINTO, "$38.00 contra $37.50")


# «IVA a otra tasa» sigue como nota y no entra al veredicto.


@pytest.mark.parametrize(("iva", "nota"), [("8", True), ("16", False)])
def test_el_iva_a_otra_tasa_es_una_nota_y_no_cambia_el_veredicto(e, pe412, tomas, iva, nota):
    codo = pz('Codo PVC 2" 90 grados', "40", "18.90", iva=iva)
    factura = e.factura("BV-2005", servicio("FLETE", "850.00"), codo, emitida=en_la_app(6))

    _, comparado = _conceptos(_de(pe412, [factura], tomas), factura)

    assert (comparado.iva_a_otra_tasa, comparado.veredicto) == (nota, AZUL)


# El número de consultas no crece con las marcadas.


def test_con_2_y_con_6_marcadas_en_las_mismas_consultas(e, pe412, tomas):
    marcadas = _facturas(e, "BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005", "BV-2006")

    def consultas(cuantas: int) -> int:
        with CaptureQueriesContext(connection) as hechas:
            comparacion = comparacion_por_linea.de(pe412, marcadas[:cuantas], ve_costos=True)
        assert len(comparacion.se_suman) == cuantas
        assert comparacion.se_suman[-1].conceptos[-1].casillas is not None
        return len(hechas)

    assert consultas(2) == consultas(6)


# Lo que dice el veredicto (`Casillas.texto`, ticket #157): los casos del ticket van, con los datos
# comunes, en `test_barra_desplegada`; aquí, los bordes que esos datos no tocan.

SKU_IGUAL = Casilla(COINCIDE, "MALLA-66", "MALLA-66", "el mismo (MALLA-66)")
SIN_SKU = Casilla(SIN_DATO, "PEG-1L", "", "el pedido no tiene SKU", "el pedido no tiene SKU")
OTRO_SKU = Casilla(DISTINTO, "Y-PVC-04", "YEE-4", "Y-PVC-04 contra YEE-4")
DOS_CANTIDADES = Casilla(
    PARCIAL,
    "100 m2",
    "5 rollo",
    "dos cantidades (100 m2 contra 5 rollo)",
    "las cantidades van en otra unidad",
)
PARCIAL_DE_LA_CANTIDAD = Casilla(
    PARCIAL, "50 tramo", "60 tramo", "50 de 60 tramo que quedan", "la cantidad es parcial"
)
REBASA = Casilla(DISTINTO, "40 tramo", "0 tramo", "40 y ya no queda nada: rebasa por 40")
PRECIO_EN_OTRA_UNIDAD = Casilla(
    PARCIAL,
    "$92.50 el m2",
    "$1,850.00 el rollo",
    "en otra unidad ($92.50 el m2 contra $1,850.00 el rollo)",
    "las cantidades van en otra unidad",
)
OTRO_PRECIO = Casilla(DISTINTO, "$392.00", "$385.00", "$392.00 contra $385.00")


def test_lo_que_falta_por_la_unidad_se_dice_una_vez():
    casillas = Casillas(SKU_IGUAL, DOS_CANTIDADES, PRECIO_EN_OTRA_UNIDAD)
    assert (casillas.veredicto, casillas.texto) == (
        AZUL,
        "Coincide el SKU; las cantidades van en otra unidad",
    )


def test_sin_la_casilla_de_precio_la_cantidad_dice_lo_de_la_unidad_y_el_precio_no_lo_ves():
    casillas = Casillas(SKU_IGUAL, DOS_CANTIDADES, None)
    assert casillas.texto == (
        "Coincide el SKU; las cantidades van en otra unidad; el precio no lo ves"
    )


def test_lo_que_falta_va_en_el_orden_de_las_casillas():
    casillas = Casillas(SIN_SKU, PARCIAL_DE_LA_CANTIDAD, PRECIO_EN_OTRA_UNIDAD)
    # Ninguna coincide: el azul dice solo lo que falta (decisión 1 de #163).
    assert (casillas.veredicto, casillas.texto) == (
        AZUL,
        "El pedido no tiene SKU; la cantidad es parcial; las cantidades van en otra unidad",
    )
    # Control: con el precio igual, lo que falta va del SKU a la cantidad.
    con_el_precio = Casillas(SIN_SKU, PARCIAL_DE_LA_CANTIDAD, Casilla(COINCIDE, "$1", "$1", "x"))
    assert con_el_precio.texto == (
        "Coincide el precio; el pedido no tiene SKU; la cantidad es parcial"
    )


def test_sin_la_casilla_de_precio_y_sin_ninguna_que_coincida_dice_solo_lo_que_falta():
    no_se_sabe = Casilla(
        PARCIAL, "20 pza", "", "no se sabe cuánto queda", "no se sabe cuánto queda"
    )
    casillas = Casillas(SIN_SKU, no_se_sabe, None)
    # El azul no dice «No coincide nada» (decisión 1 de #163).
    assert (casillas.veredicto, casillas.texto) == (
        AZUL,
        "El pedido no tiene SKU; no se sabe cuánto queda; el precio no lo ves",
    )


def test_ambar_sin_ninguna_que_coincida_no_coincide_nada():
    casillas = Casillas(OTRO_SKU, REBASA, OTRO_PRECIO)
    assert (casillas.veredicto, casillas.texto) == (
        AMBAR,
        "No coincide nada: no asegura que sea la misma",
    )
    # Control: con el SKU igual, solo coincide él.
    assert Casillas(SKU_IGUAL, REBASA, OTRO_PRECIO).texto == (
        "Solo coincide el SKU: no asegura que sea la misma"
    )


def test_el_ambar_no_dice_lo_que_falta():
    casillas = Casillas(SIN_SKU, REBASA, Casilla(COINCIDE, "$210.00", "$210.00", "el mismo"))
    assert casillas.texto == "Solo coincide el precio: no asegura que sea la misma"
