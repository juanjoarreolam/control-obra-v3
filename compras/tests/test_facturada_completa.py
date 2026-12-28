"""Lo que dice al lado «facturada completa» (spec #187, ticket #203): las piezas que quedan o que
sobran de la línea que las ligadas ya cubrieron en pesos, a quien ve costos.

El PE-440 de cada caso tiene dos líneas: la 1, «Tornillo» (TOR-1), 100 PZA a $10.00, y la 2,
«Cemento gris» (CEM-50), 20 bulto a $200.00. Las ligadas son del 1 de diciembre y traen TOR-1; está
marcada BV-3009, con el cemento, que no toca la 1. Lo que se vigila es lo que dice la línea 1 en
«Ver la línea que no viene en estas facturas». Tomás ve costos; Inés es administradora sin rol en
la obra y no los ve."""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.utils import timezone

from compras import comparacion_por_linea
from compras.models import SituacionDeLaFactura
from compras.tests.ligar_en_facturas import (
    Concepto,
    Encinal,
    Linea,
    abrir_la_pestana,
    en_diciembre,
    encinal,
    pares_de_la_barra,
    pedir_las_marcadas,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

TORNILLO = Linea("Tornillo", "100", "PZA", "10.00", "TOR-1")
CEMENTO = Linea("Cemento gris", "20", "bulto", "200.00", "CEM-50")


def tor_1(cantidad: str, importe: str, unidad="PZA", descripcion="TORNILLO") -> Concepto:
    """`cantidad` de TOR-1 por `importe` sin IVA: su precio, a seis decimales, da ese importe."""
    precio = (D(importe) / D(cantidad)).quantize(D("0.000001"))
    concepto = Concepto("TOR-1", descripcion, cantidad, unidad, str(precio))
    assert concepto.importe == D(importe)
    return concepto


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _pe440(e, *ligadas: Concepto, lineas=(TORNILLO, CEMENTO)) -> None:
    """El PE-440 con `lineas`, una factura ligada por cada concepto de `ligadas`, en su orden, y
    BV-3009, la que se marca."""
    pedido = e.pedido("PE-440", e.torre_arce, lineas)
    for n, concepto in enumerate(ligadas, start=1):
        e.factura(f"BV-300{n}", en_diciembre(1, 11 + n), concepto, pedido=pedido)
    cemento = Concepto("CEM-50", "CEMENTO GRIS", "20", "bulto", "200.00")
    e.factura("BV-3009", en_diciembre(9), cemento)


def _dice(client, quien, e, numero=1, *, folio="PE-440", marcada="BV-3009") -> str:
    """Lo que dice la línea `numero`, a la que `marcada` no toca, en la barra desplegada."""
    respuesta = pedir_las_marcadas(client, quien, e, marcada, folio=folio, barra="desplegada")
    no_vienen = elemento(pares_de_la_barra(respuesta.content.decode()), "[data-no-vienen]")
    linea = elemento(no_vienen, f"[data-linea-de-la-barra={numero}]")
    return texto(elemento(linea, "[data-como-queda]"))


def _tiene(client, quien, e) -> str:
    """Lo que queda de la línea 1 en «Lo que tiene el pedido»."""
    html = elemento(abrir_la_pestana(client, quien, e, folio="PE-440"), "[data-lo-que-tiene]")
    return texto(elementos(html, "[data-de-linea=queda]")[0])


# Lo que queda o lo que sobra, al lado.


@pytest.mark.parametrize(
    ("ligadas", "dice", "tiene"),
    [
        ([("95", "1000.00")], "facturada completa · quedan 5 PZA", "queda 5 PZA"),
        ([("99", "1000.00")], "facturada completa · quedan 1 PZA", "queda 1 PZA"),
        ([("105", "1000.00")], "facturada completa · rebasa por 5 PZA", "rebasa por 5 PZA"),
        ([("100", "1000.00")], "facturada completa", "queda 0 PZA"),
        (
            [("60", "600.00"), ("35", "400.00")],
            "facturada completa · quedan 5 PZA",
            "queda 5 PZA",
        ),
    ],
)
def test_facturada_completa_dice_las_piezas_que_quedan_o_que_sobran(
    client, e, ligadas, dice, tiene
):
    _pe440(e, *(tor_1(*ligada) for ligada in ligadas))

    assert _dice(client, e.tomas, e) == dice
    assert _tiene(client, e.tomas, e) == tiene


# Si no se sabe cuánto queda, lo dice; el empate va antes.

DOS_CANTIDADES = "facturada completa · no se sabe cuánto queda: dos cantidades"
GALVANIZADO = Linea("Tornillo galvanizado", "100", "PZA", "10.00", "TOR-1")


def _con_el_galvanizado(e) -> None:
    """Con «Tornillo galvanizado» de línea 2, que recibió 5 CAJA, y «Tornillo» con sus 100 PZA."""
    _pe440(
        e,
        tor_1("5", "500.00", "CAJA", "TORNILLO GALVANIZADO"),
        tor_1("100", "1000.00"),
        lineas=(TORNILLO, GALVANIZADO, CEMENTO),
    )


def test_si_recibio_otra_unidad_dice_que_no_se_sabe_cuanto_queda(client, e):
    _pe440(e, tor_1("5", "1000.00", "CAJA"))

    assert _dice(client, e.tomas, e) == DOS_CANTIDADES


def test_si_otra_con_su_sku_recibio_otra_unidad_tampoco_se_sabe(client, e):
    _con_el_galvanizado(e)

    assert _dice(client, e.tomas, e) == DOS_CANTIDADES
    # Control: las cajas cayeron en la 2, que solo tiene cubiertos $500.00 de $1,000.00.
    assert _dice(client, e.tomas, e, 2) == "no viene en esta factura"


def test_en_el_empate_no_se_sabe_a_secas_aunque_este_cubierta_en_pesos(client, e):
    """La línea 8 del PE-412, 20 pza a $35.00, es del empate de BV-1991; BV-2006 la cubre."""
    bv2006 = e["BV-2006"]
    bv2006.pedido, bv2006.situacion = e["PE-412"], SituacionDeLaFactura.LIGADA
    bv2006.decidida_por, bv2006.decidida_en = e.admin, timezone.now()
    bv2006.save()
    pe412 = comparacion_por_linea.de(e["PE-412"], ve_costos=True)
    [linea_8] = [n for n in pe412.lineas if n.numero == 8]
    assert (linea_8.ya_facturado.importe, linea_8.queda.importe) == (D("700.00"), D(0))

    dice = _dice(client, e.tomas, e, 8, folio="PE-412", marcada="BV-2001")

    assert dice == "no se sabe cuánto queda"


# Lo completo se mide en pesos, con $1 de tolerancia; una diferencia mínima de piezas no se dice.


@pytest.mark.parametrize(
    ("cantidad", "importe", "dice"),
    [
        ("95", "999.00", "facturada completa · quedan 5 PZA"),
        ("95", "998.99", "no viene en esta factura queda 5 PZA"),
        ("105", "1001.00", "facturada completa · rebasa por 5 PZA"),
        ("105", "1001.01", "no viene en esta factura rebasa por 5 PZA"),
    ],
)
def test_lo_completo_se_mide_en_pesos_con_un_peso_de_tolerancia(client, e, cantidad, importe, dice):
    _pe440(e, tor_1(cantidad, importe))

    assert _dice(client, e.tomas, e) == dice


@pytest.mark.parametrize(
    ("cantidad", "dice"),
    [
        ("99.99995", "facturada completa"),
        ("99.99994", "facturada completa · quedan 0.0001 PZA"),
        ("100.00005", "facturada completa"),
        ("100.00006", "facturada completa · rebasa por 0.0001 PZA"),
    ],
)
def test_una_diferencia_minima_de_piezas_no_se_dice(client, e, cantidad, dice):
    _pe440(e, tor_1(cantidad, "1000.00"))

    assert _dice(client, e.tomas, e) == dice


# Las piezas van contra lo que sigue pedido y en la unidad de la línea.


def test_no_cuenta_lo_que_se_cancelo_del_pedido(client, e):
    _pe440(e, tor_1("95", "1000.00"), lineas=(replace(TORNILLO, emitida="120"), CEMENTO))

    assert _dice(client, e.tomas, e) == "facturada completa · quedan 5 PZA"


def test_los_kg_de_una_linea_en_ton_se_dicen_en_ton(client, e):
    varilla = Linea("Varilla", "2", "ton", "21500.00", "VAR-38")
    kg = Concepto("VAR-38", "VARILLA", "1900", "kg", "22.631579", clave_unidad="KGM")
    assert kg.importe == D("43000.00")
    _pe440(e, kg, lineas=(varilla, CEMENTO))

    assert _dice(client, e.tomas, e) == "facturada completa · quedan 0.1 ton"


# Quien no ve costos nunca ve piezas al lado, y lo que ve no depende de un importe.


@pytest.mark.parametrize(
    ("cantidad", "importe", "a_ines", "a_tomas"),
    [
        ("100", "900.00", "facturada completa", "no viene en esta factura queda 0 PZA"),
        (
            "95",
            "1000.00",
            "sin pareja en esta factura queda 5 PZA",
            "facturada completa · quedan 5 PZA",
        ),
    ],
)
def test_a_quien_no_ve_costos_lo_completo_se_le_mide_por_piezas(
    client, e, cantidad, importe, a_ines, a_tomas
):
    _pe440(e, tor_1(cantidad, importe))

    assert _dice(client, e.ines, e) == a_ines
    assert _dice(client, e.tomas, e) == a_tomas


def test_a_quien_no_ve_costos_no_se_le_dice_que_no_se_sabe_cuanto_queda(client, e):
    _con_el_galvanizado(e)

    assert _dice(client, e.ines, e) == "facturada completa"
    # Control: la 2, que solo recibió las cajas, no lo está; a quien ve costos sí se le dice.
    assert _dice(client, e.ines, e, 2) == "sin pareja en esta factura"
    assert _dice(client, e.tomas, e) == DOS_CANTIDADES
