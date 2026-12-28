"""Cuánto queda de una línea cuando le llega algo en dos unidades (spec #187, ticket #202): lo que
contesta `compras.comparacion_por_linea` (`LineaComparada.cuanto_queda` y la casilla de cantidad de
cada concepto) y lo que pintan de ello la barra desplegada y «Lo que tiene el pedido».

Los datos son los de `compras.tests.ligar_en_facturas`, más el PE-430 de cada caso: por omisión,
una sola línea «Malla electrosoldada 6-6/10-10» de 5 rollo a $1,850.00, SKU MALLA-66. Las ligadas
son del 1 de diciembre; las que se marcan, del 2 en adelante. Tomás ve costos; Inés es
administradora sin rol en la obra y no los ve."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from cfdi import estatus
from compras import comparacion_por_linea, tabla_de_la_comparacion
from compras.comparacion_por_linea import CuantoQueda, Estado, Veredicto
from compras.tests.ligar_en_facturas import (
    Concepto,
    Encinal,
    Linea,
    casilla_del_par,
    en_diciembre,
    encinal,
    linea_de_la_barra,
    lo_que_dice_la_que_no_viene,
    lo_que_queda_por_linea,
    par_de_la_barra,
    pares_de_la_barra,
    pedir_las_marcadas,
)
from cuentas.acciones import Accion
from cuentas.permisos import puede
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

DOS_CANTIDADES = "no se sabe cuánto queda: dos cantidades"
SIN_JUZGAR = (Estado.PARCIAL, DOS_CANTIDADES)

MALLA = Linea("Malla electrosoldada 6-6/10-10", "5", "rollo", "1850.00", "MALLA-66")


def rollo(cantidad: str, descripcion="MALLA", numero="MALLA-66") -> Concepto:
    return Concepto(numero, descripcion, cantidad, "rollo", "1850.00")


def m2(cantidad: str, descripcion="MALLA ELECTROSOLDADA", numero="MALLA-66") -> Concepto:
    return Concepto(numero, descripcion, cantidad, "m2", "92.50", clave_unidad="MTK")


@pytest.fixture
def e() -> Encinal:
    return encinal()


@pytest.fixture
def pe430(e):
    return e.pedido("PE-430", e.torre_arce, (MALLA,))


def _ligar(e, pedido, folio: str, *conceptos: Concepto):
    return e.factura(folio, en_diciembre(1, 12), *conceptos, pedido=pedido)


def _comparar(pedido, quien, *marcadas):
    ve_costos = puede(quien, Accion.VER_COSTOS, pedido.obra)
    return comparacion_por_linea.de(pedido, marcadas, ve_costos=ve_costos)


def _cantidades(comparacion, factura) -> list[tuple[Estado, str]]:
    """El estado y el texto de la casilla de cantidad de cada concepto de `factura`."""
    casillas = [c.casillas.cantidad for c in comparacion.factura(factura.pk).conceptos]
    return [(casilla.estado, casilla.texto) for casilla in casillas]


def _lo_que_queda(cuanto: str) -> tuple[Estado, str]:
    return Estado.COINCIDE, f"lo que queda ({cuanto})"


# Si la línea ya recibió algo en otra unidad, la cantidad no se juzga.


def test_con_40_m2_ya_ligados_los_5_rollo_no_se_juzgan(e, pe430):
    _ligar(e, pe430, "BV-3001", m2("40"))
    factura = e.factura("BV-3002", en_diciembre(2), rollo("5"))

    comparacion = _comparar(pe430, e.tomas, factura)

    [malla] = comparacion.factura(factura.pk).conceptos
    assert _cantidades(comparacion, factura) == [SIN_JUZGAR]
    assert malla.casillas.sku.texto == "el mismo (MALLA-66)"
    assert malla.casillas.precio.texto == "el mismo ($1,850.00)"
    assert malla.veredicto == Veredicto.AZUL
    assert malla.texto == f"Coinciden el SKU y el precio; {DOS_CANTIDADES}"
    resumen = tabla_de_la_comparacion.pares(comparacion, ve_costos=True).resumen
    assert resumen == "1 concepto: 1 sin asegurar"


def test_control_sin_los_40_m2_los_5_rollo_son_lo_que_queda(e, pe430):
    factura = e.factura("BV-3002", en_diciembre(2), rollo("5"))

    comparacion = _comparar(pe430, e.tomas, factura)

    assert _cantidades(comparacion, factura) == [_lo_que_queda("5 rollo")]
    assert comparacion.factura(factura.pk).conceptos[0].veredicto == Veredicto.VERDE
    resumen = tabla_de_la_comparacion.pares(comparacion, ve_costos=True).resumen
    assert resumen == "1 concepto: 1 coincide en todo"


@pytest.mark.parametrize("concepto", [rollo("6"), rollo("2"), m2("100")])
def test_con_40_m2_ya_ligados_no_dice_rebasa_ni_cuanto_falta(e, pe430, concepto):
    _ligar(e, pe430, "BV-3001", m2("40"))
    factura = e.factura("BV-3002", en_diciembre(2), concepto)

    assert _cantidades(_comparar(pe430, e.tomas, factura), factura) == [SIN_JUZGAR]


# Cada factura marcada se juzga contra lo que había antes de ella, por su fecha.


def test_la_del_2_con_rollo_se_juzga_sin_los_m2_de_la_del_3(e, pe430):
    del_2 = e.factura("BV-3002", en_diciembre(2), rollo("5"))
    del_3 = e.factura("BV-3003", en_diciembre(3), m2("40"))

    comparacion = _comparar(pe430, e.tomas, del_3, del_2)

    assert _cantidades(comparacion, del_2) == [_lo_que_queda("5 rollo")]
    assert comparacion.factura(del_2.pk).conceptos[0].veredicto == Veredicto.VERDE
    assert _cantidades(comparacion, del_3) == [
        (Estado.PARCIAL, "dos cantidades (40 m2 contra 0 rollo)")
    ]


def test_al_reves_la_del_3_con_rollo_no_se_juzga(e, pe430):
    del_2 = e.factura("BV-3002", en_diciembre(2), m2("40"))
    del_3 = e.factura("BV-3003", en_diciembre(3), rollo("5"))

    comparacion = _comparar(pe430, e.tomas, del_3, del_2)

    assert _cantidades(comparacion, del_2) == [
        (Estado.PARCIAL, "dos cantidades (40 m2 contra 5 rollo)")
    ]
    assert _cantidades(comparacion, del_3) == [SIN_JUZGAR]


def test_la_ligada_cancelada_en_el_sat_no_cuenta(e, pe430):
    ligada = _ligar(e, pe430, "BV-3001", m2("40"))
    factura = e.factura("BV-3002", en_diciembre(2), rollo("5"))
    # Control: mientras sigue vigente, la cantidad no se juzga.
    assert _cantidades(_comparar(pe430, e.tomas, factura), factura) == [SIN_JUZGAR]

    ligada.estado = estatus.CANCELADO
    ligada.save(update_fields=["estado"])

    comparacion = _comparar(pe430, e.tomas, factura)
    assert _cantidades(comparacion, factura) == [_lo_que_queda("5 rollo")]
    assert comparacion.factura(factura.pk).conceptos[0].veredicto == Veredicto.VERDE


# Cuenta lo que trae la misma factura; si solo trae otra unidad, se dicen las cifras.


@pytest.mark.parametrize("conceptos", [(rollo("5"), m2("40")), (m2("40"), rollo("5"))])
def test_una_factura_con_rollo_y_m2_no_se_juzga_en_ninguno(e, pe430, conceptos):
    factura = e.factura("BV-3002", en_diciembre(2), *conceptos)

    assert _cantidades(_comparar(pe430, e.tomas, factura), factura) == [SIN_JUZGAR, SIN_JUZGAR]


@pytest.mark.parametrize(
    ("ligados", "conceptos", "textos"),
    [
        ((), (m2("100"),), ["dos cantidades (100 m2 contra 5 rollo)"]),
        (
            (),
            (m2("60"), m2("40")),
            ["dos cantidades (60 m2 contra 5 rollo)", "dos cantidades (40 m2 contra 5 rollo)"],
        ),
        ((rollo("2"),), (m2("60"),), ["dos cantidades (60 m2 contra 3 rollo)"]),
    ],
)
def test_si_solo_trae_otra_unidad_dice_las_cifras(e, pe430, ligados, conceptos, textos):
    if ligados:
        _ligar(e, pe430, "BV-3001", *ligados)
    factura = e.factura("BV-3002", en_diciembre(2), *conceptos)

    assert _cantidades(_comparar(pe430, e.tomas, factura), factura) == [
        (Estado.PARCIAL, texto) for texto in textos
    ]


# Sin SKU ni precio igual, los m2 solo caen en la línea si su importe es lo que le queda: 100 m2
# valen los 5 rollo, y 60 m2, los 3 que quedan tras 2.
@pytest.mark.parametrize(
    "conceptos",
    [
        (m2("100", numero=""), rollo("5", numero="")),
        (rollo("2", numero=""), m2("60", numero="")),
    ],
)
def test_sin_sku_una_factura_con_m2_y_rollo_tampoco_se_juzga_en_ninguno(e, conceptos):
    pedido = e.pedido("PE-430", e.torre_arce, (replace(MALLA, sku=""),))
    factura = e.factura("BV-3002", en_diciembre(2), *conceptos)

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == [[1], [1]]
    assert _cantidades(comparacion, factura) == [SIN_JUZGAR, SIN_JUZGAR]


def test_sin_sku_lo_que_la_factura_trae_a_otra_linea_no_cuenta(e):
    cemento = Linea("Cemento gris", "20", "bulto", "200.00")
    pedido = e.pedido("PE-430", e.torre_arce, (replace(MALLA, sku=""), cemento))
    factura = e.factura(
        "BV-3002",
        en_diciembre(2),
        m2("100", numero=""),
        Concepto("", "CEMENTO GRIS", "20", "bulto", "200.00"),
    )

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == [[1], [2]]
    assert _cantidades(comparacion, factura) == [
        (Estado.PARCIAL, "dos cantidades (100 m2 contra 5 rollo)"),
        _lo_que_queda("20 bulto"),
    ]


# En un grupo con el mismo SKU, si una línea recibió algo en otra unidad, de ninguna se sabe.

GALVANIZADA = Linea("Malla galvanizada 6-6/10-10", "5", "rollo", "1850.00", "MALLA-66")
FLETE = Concepto("", "FLETE", "1", "servicio", "850.00", clave_unidad="E48")


def _de_dos_lineas(e, *, skus=("MALLA-66", "MALLA-66"), ligada=None):
    """El PE-430 con la electrosoldada (1) y la galvanizada (2) y sus SKU, y `ligada` a él (los 40
    m2 de la electrosoldada, por omisión), que cae en la 1."""
    lineas = tuple(
        replace(linea, sku=sku) for linea, sku in zip((MALLA, GALVANIZADA), skus, strict=True)
    )
    pedido = e.pedido("PE-430", e.torre_arce, lineas)
    _ligar(e, pedido, "BV-3001", ligada or m2("40"))
    return pedido


def _en_que_lineas(comparacion, factura) -> list[list[int]]:
    return [[n.numero for n in c.lineas] for c in comparacion.factura(factura.pk).conceptos]


def _quedan(comparacion) -> list[CuantoQueda]:
    return [linea.cuanto_queda for linea in comparacion.lineas]


@pytest.mark.parametrize("sku_de_la_2", ["MALLA-66", "malla 66"])
@pytest.mark.parametrize(
    ("concepto", "cae_en"),
    [(rollo("10"), [1, 2]), (rollo("5", "MALLA GALVANIZADA"), [2])],
)
def test_con_el_mismo_sku_no_se_juzga_en_ninguna(e, sku_de_la_2, concepto, cae_en):
    pedido = _de_dos_lineas(e, skus=("MALLA-66", sku_de_la_2))
    factura = e.factura("BV-3002", en_diciembre(2), concepto)

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == [cae_en]
    assert _cantidades(comparacion, factura) == [SIN_JUZGAR]
    assert _quedan(comparacion) == [CuantoQueda(None, DOS_CANTIDADES)] * 2


def test_control_con_otro_sku_la_2_si_se_juzga(e):
    pedido = _de_dos_lineas(e, skus=("MALLA-66", "MALLA-G"))
    assert _quedan(_comparar(pedido, e.tomas)) == [
        CuantoQueda(None, DOS_CANTIDADES),
        CuantoQueda(D(5)),
    ]
    factura = e.factura(
        "BV-3002", en_diciembre(2), rollo("5", "MALLA GALVANIZADA", numero="MALLA-G")
    )

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == [[2]]
    assert _cantidades(comparacion, factura) == [_lo_que_queda("5 rollo")]


def test_con_el_mismo_sku_una_factura_que_trae_a_cada_linea_una_unidad_no_se_juzga(e):
    pedido = e.pedido("PE-430", e.torre_arce, (MALLA, GALVANIZADA))
    factura = e.factura("BV-3002", en_diciembre(2), m2("40"), rollo("5", "MALLA GALVANIZADA"))

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == [[1], [2]]
    assert _cantidades(comparacion, factura) == [SIN_JUZGAR, SIN_JUZGAR]


# En un grupo por mismo precio y unidad, sin SKU, la casilla no se juzga y la otra línea no cambia.


def test_sin_sku_el_grupo_no_se_juzga_y_la_otra_linea_no_cambia(e):
    ligada = m2("100", numero="")
    pedido = _de_dos_lineas(e, skus=("", ""), ligada=ligada)
    en_las_dos = e.factura("BV-3002", en_diciembre(2), rollo("10", numero=""))
    solo_en_la_2 = e.factura("BV-3003", en_diciembre(3), rollo("5", "MALLA GALVANIZADA", numero=""))

    assert _quedan(_comparar(pedido, e.tomas)) == [
        CuantoQueda(None, DOS_CANTIDADES),
        CuantoQueda(D(5)),
    ]
    del_grupo = _comparar(pedido, e.tomas, en_las_dos)
    assert _en_que_lineas(del_grupo, en_las_dos) == [[1, 2]]
    assert _cantidades(del_grupo, en_las_dos) == [SIN_JUZGAR]
    # Control: la que cae solo en la 2 sí se juzga.
    de_la_2 = _comparar(pedido, e.tomas, solo_en_la_2)
    assert _en_que_lineas(de_la_2, solo_en_la_2) == [[2]]
    assert _cantidades(de_la_2, solo_en_la_2) == [_lo_que_queda("5 rollo")]


@pytest.mark.parametrize(
    ("conceptos", "caen_en"),
    [
        ((m2("100", "MALLA GALVANIZADA", numero=""), rollo("10", numero="")), [[2], [1, 2]]),
        ((rollo("5", numero=""), m2("100", "MALLA GALVANIZADA", numero="")), [[1, 2], [2]]),
    ],
)
def test_sin_sku_lo_que_la_factura_trae_a_una_del_grupo_cuenta_para_el_grupo(e, conceptos, caen_en):
    lineas = (replace(MALLA, sku=""), replace(GALVANIZADA, sku=""))
    pedido = e.pedido("PE-430", e.torre_arce, lineas)
    factura = e.factura("BV-3002", en_diciembre(2), *conceptos)

    comparacion = _comparar(pedido, e.tomas, factura)

    assert _en_que_lineas(comparacion, factura) == caen_en
    assert _cantidades(comparacion, factura) == [SIN_JUZGAR, SIN_JUZGAR]


# El empate, las unidades que se convierten y quien no ve costos siguen con su regla.


@pytest.mark.parametrize("con_el_lote", [False, True])
def test_en_el_empate_no_se_sabe_a_secas(client, e, con_el_lote):
    pedido = e["PE-412"]
    if con_el_lote:
        lote = Concepto("", "ABRAZADERA 4 PULG", "1", "lote", "700.00", clave_unidad="XLT")
        ligada = _ligar(e, pedido, "BV-3001", lote)
        assert _en_que_lineas(_comparar(pedido, e.tomas), ligada) == [[8]]

    comparacion = _comparar(pedido, e.tomas, e["BV-2006"])

    assert _en_que_lineas(comparacion, e["BV-2006"]) == [[8]]
    assert _cantidades(comparacion, e["BV-2006"]) == [(Estado.PARCIAL, "no se sabe cuánto queda")]
    linea_8 = linea_de_la_barra(_pares(client, e.tomas, e, "BV-2006", folio="PE-412"), 8)
    assert texto(elemento(linea_8, "[data-de-la-linea=con-estas]")) == (
        "con estas 20 · no se sabe cuánto queda"
    )


def test_los_kg_de_una_linea_en_ton_se_convierten_y_se_juzgan(e):
    varilla = Linea('Varilla corrugada 3/8"', "2", "ton", "21500.00", "VAR-38")
    pedido = e.pedido("PE-430", e.torre_arce, (varilla,))

    def kg(cantidad):
        return Concepto("VAR-38", "VARILLA", cantidad, "kg", "21.50", clave_unidad="KGM")

    _ligar(e, pedido, "BV-3001", kg("500"))
    factura = e.factura("BV-3002", en_diciembre(2), kg("1500"))

    assert _cantidades(_comparar(pedido, e.tomas, factura), factura) == [_lo_que_queda("1.5 ton")]


def test_a_ines_tampoco_se_le_juzga_con_dos_cantidades(e, pe430):
    factura = e.factura("BV-3002", en_diciembre(2), rollo("5"))
    # Control: sin los 40 m2, sí.
    assert _cantidades(_comparar(pe430, e.ines, factura), factura) == [_lo_que_queda("5 rollo")]

    _ligar(e, pe430, "BV-3001", m2("40"))

    assert _cantidades(_comparar(pe430, e.ines, factura), factura) == [SIN_JUZGAR]


def test_el_precio_igual_vuelve_segura_la_unidad_solo_a_quien_ve_costos(e, pe430):
    _ligar(e, pe430, "BV-3001", Concepto("MALLA-66", "MALLA", "2", "viaje", "1850.00"))
    factura = e.factura("BV-3002", en_diciembre(2), rollo("3"))

    assert _cantidades(_comparar(pe430, e.tomas, factura), factura) == [_lo_que_queda("3 rollo")]
    assert _cantidades(_comparar(pe430, e.ines, factura), factura) == [SIN_JUZGAR]


# Las pantallas pintan lo que contesta la comparación.


def _pares(client, quien, e, *marcadas: str, folio="PE-430") -> str:
    respuesta = pedir_las_marcadas(client, quien, e, *marcadas, folio=folio, barra="desplegada")
    return pares_de_la_barra(respuesta.content.decode())


def _que_no_viene(client, quien, e, numero: int) -> str:
    """Lo que dice la línea `numero` del PE-430, a la que BV-3009 no toca."""
    return lo_que_dice_la_que_no_viene(client, quien, e, numero, folio="PE-430", marcada="BV-3009")


def test_la_columna_suma_las_dos_marcadas(client, e, pe430):
    e.factura("BV-3002", en_diciembre(2), rollo("5"))
    e.factura("BV-3003", en_diciembre(3), m2("40"))

    pares = _pares(client, e.tomas, e, "BV-3002", "BV-3003")

    assert texto(elemento(linea_de_la_barra(pares, 1), "[data-de-la-linea=con-estas]")) == (
        f"con estas 5 y 40 m2 · {DOS_CANTIDADES}"
    )
    assert casilla_del_par(par_de_la_barra(pares, 1, "BV-3002"), "cantidad") == (
        "Cantidad: lo que queda (5 rollo)"
    )


@pytest.mark.parametrize("sku_de_la_2", ["MALLA-66", "malla 66"])
def test_con_el_mismo_sku_lo_que_tiene_el_pedido_no_lo_sabe_de_ninguna(client, e, sku_de_la_2):
    _de_dos_lineas(e, skus=("MALLA-66", sku_de_la_2))

    assert lo_que_queda_por_linea(client, e.tomas, e, "PE-430") == [DOS_CANTIDADES, DOS_CANTIDADES]


def test_sin_sku_lo_que_tiene_el_pedido_solo_no_lo_sabe_de_la_1(client, e):
    _de_dos_lineas(e, skus=("", ""), ligada=m2("100", numero=""))

    assert lo_que_queda_por_linea(client, e.tomas, e, "PE-430") == [DOS_CANTIDADES, "queda 5 rollo"]


def test_la_que_no_toca_la_factura_ya_no_dice_cuanto_queda(client, e):
    _de_dos_lineas(e)
    e.factura("BV-3009", en_diciembre(9), FLETE)

    assert _que_no_viene(client, e.tomas, e, 2) == "no viene en esta factura"
    assert _que_no_viene(client, e.ines, e, 2) == "sin pareja en esta factura"


def test_control_con_otro_sku_la_que_no_toca_la_factura_dice_cuanto_queda(client, e):
    _de_dos_lineas(e, skus=("MALLA-66", "MALLA-G"))
    e.factura("BV-3009", en_diciembre(9), FLETE)

    assert _que_no_viene(client, e.tomas, e, 2) == "no viene en esta factura queda 5 rollo"
    assert lo_que_queda_por_linea(client, e.tomas, e, "PE-430") == [DOS_CANTIDADES, "queda 5 rollo"]


def test_a_ines_la_linea_con_sus_piezas_exactas_le_dice_facturada_completa(client, e):
    pedido = _de_dos_lineas(e)
    _ligar(e, pedido, "BV-3004", rollo("5", "MALLA GALVANIZADA"))
    e.factura("BV-3009", en_diciembre(9), FLETE)

    assert _que_no_viene(client, e.ines, e, 2) == "facturada completa"
    # Control: la 1, que solo recibió m2, no lo está.
    assert _que_no_viene(client, e.ines, e, 1) == "sin pareja en esta factura"
