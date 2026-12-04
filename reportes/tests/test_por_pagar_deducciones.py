"""Las deducciones en «Por pagar a contratistas» (spec #909, #915): cada renglón lleva la suma de
las deducciones de su estimación, como las cuenta la carátula (líquido = subtotal + IVA - retención
- deducciones), en la semana y en «Pendiente de semanas anteriores»; el subtotal y el total siguen
siendo de lo por pagar. Hoy es el jueves 3 de diciembre de 2026."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import crear_obra
from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, deducir, momento, pagar

pytestmark = pytest.mark.django_db


def _con_deduccion(obra, quien, *, de="Ramírez", autorizada_en=None):
    """Importe $10,000.00, amortización $1,500.00, retención $500.00, IVA $1,360.00 y líquido
    $9,060.00: el que deja una deducción de $300.00."""
    return autorizada(
        contrato(obra, de, quien),
        quien,
        1,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1360",
        liquido="9060",
        autorizada_en=autorizada_en,
    )


def test_el_renglon_lleva_sus_deducciones_y_cuadra_con_su_liquido(bosques, admin, director):
    deducir(_con_deduccion(bosques, admin), "300")

    [renglon] = por_pagar.reporte(director).obras[0].renglones

    assert (
        renglon.importe,
        renglon.amortizacion,
        renglon.retencion,
        renglon.iva,
        renglon.deducciones,
        renglon.liquido,
    ) == (D("10000.00"), D("1500.00"), D("500.00"), D("1360.00"), D("300.00"), D("9060.00"))
    subtotal = renglon.importe - renglon.amortizacion
    assert subtotal + renglon.iva - renglon.retencion - renglon.deducciones == renglon.liquido


def test_dos_deducciones_se_suman(bosques, admin, director):
    deducir(
        autorizada(contrato(bosques, "Ramírez", admin), admin, 1, importe="9180", liquido="8780"),
        "300",
        "200",
    )
    # El control: sin deducciones, la de Alvarado lleva cero en el mismo reporte.
    autorizada(contrato(bosques, "Alvarado", admin), admin, 1, liquido="4640")

    [de_bosques] = por_pagar.reporte(director).obras

    assert [(r.contratista, r.deducciones) for r in de_bosques.renglones] == [
        ("Alvarado", D("0.00")),
        ("Ramírez", D("500.00")),
    ]


def test_sin_deducciones_lleva_cero(bosques, admin, director):
    autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")

    [renglon] = por_pagar.reporte(director).obras[0].renglones

    assert renglon.deducciones == D("0.00")


def test_la_de_anteriores_lleva_sus_deducciones(bosques, admin, director):
    deducir(
        autorizada(
            contrato(bosques, "Ramírez", admin),
            admin,
            1,
            importe="1060",
            liquido="1010",
            autorizada_en=momento(18, 11),
        ),
        "150",
    )
    # El control: la de la semana, de la misma obra, con otra deducción.
    deducir(
        autorizada(contrato(bosques, "Alvarado", admin), admin, 1, importe="6180", liquido="6080"),
        "200",
    )

    [de_bosques] = por_pagar.reporte(director).obras

    assert [(r.contratista, r.deducciones) for r in de_bosques.anteriores] == [
        ("Ramírez", D("150.00"))
    ]
    assert [(r.contratista, r.deducciones) for r in de_bosques.renglones] == [
        ("Alvarado", D("200.00"))
    ]


def test_el_subtotal_y_el_total_siguen_siendo_de_lo_por_pagar(bosques, admin, director):
    elegida = _con_deduccion(bosques, admin)
    deducir(elegida, "300")
    pagar(elegida, admin, "3000")

    reporte = por_pagar.reporte(director)

    [de_bosques] = reporte.obras
    [renglon] = de_bosques.renglones
    assert (renglon.por_pagar, de_bosques.subtotal, reporte.total) == (
        D("6060.00"),
        D("6060.00"),
        D("6060.00"),
    )


def _consultas(usuario) -> tuple[int, D]:
    """Las consultas del reporte y la suma de las deducciones de sus renglones."""
    with CaptureQueriesContext(connection) as consultas:
        reporte = por_pagar.reporte(usuario)
        deducciones = sum(
            (r.deducciones for o in reporte.obras for r in [*o.renglones, *o.anteriores]), D("0")
        )
    return len(consultas), deducciones


def test_el_numero_de_consultas_no_crece_con_las_estimaciones_ni_con_sus_deducciones(
    bosques, admin, director
):
    def con_dos(obra) -> list:
        return [
            autorizada(contrato(obra, "Ramírez", admin), admin, 1, liquido="9280"),
            autorizada(contrato(obra, "Alvarado", admin), admin, 1, liquido="4640"),
        ]

    de_bosques = con_dos(bosques)
    for una in de_bosques:
        deducir(una, "100")
    con_una, deducciones = _consultas(director)
    assert deducciones == D("200.00")  # el control: las lee
    for una in de_bosques:
        deducir(una, "50")
    for obra in (crear_obra("Lomas"), crear_obra("Valle")):
        for una in con_dos(obra):
            deducir(una, "100", "50")

    assert len(por_pagar.reporte(director).obras) == 3
    assert _consultas(director) == (con_una, D("900.00"))
