"""«Por pagar a contratistas» y las devoluciones de retención (spec #3, ticket #12): en «Retención»,
la suma de las retenciones aplicadas de la estimación, y en «Devoluciones», la de sus devoluciones,
en el reporte y en su PDF; el líquido es el congelado.

Los datos, hechos directo en la base como en las demás pruebas del reporte (`utiles_por_pagar`),
son los comunes de la spec: subcontrato con IVA 16 %, «Fondo de garantía» 5 % (la «Retención» del
contrato hace de él) y «Vicios ocultos» 2 %; importe $12,345.67, amortización $1,234.57, IVA
$1,777.78 y una deducción de $150.00; Fondo retiene $617.28 y Vicios $246.91. Con la devolución
de $1,000.00 de Fondo, el líquido es $12,874.69. Hoy es el jueves 3 de diciembre de 2026."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, deducir, lineas_del_pdf, renglon
from subcontratos.contratos import RETENCION
from subcontratos.models import DevolucionDeRetencion, RetencionDeLaEstimacion, RetencionDelContrato

pytestmark = pytest.mark.django_db

DATOS_COMUNES = {
    "importe": "12345.67",
    "amortizacion": "1234.57",
    "retencion": "617.28",
    "iva": "1777.78",
}


@pytest.fixture
def con_la_devolucion(bosques, admin):
    """La Estimación 1 del C-1 de Ramírez con los datos comunes y la devolución de $1,000.00; la 1
    del C-2 de Alvarado, sin devoluciones, con un líquido de $4,640.00."""
    elegido = contrato(bosques, "Ramírez", admin, tipo="subcontrato")
    vicios = RetencionDelContrato.objects.create(
        contrato=elegido, nombre="Vicios ocultos", porcentaje=D("2")
    )
    devuelve = autorizada(elegido, admin, 1, liquido="12874.69", **DATOS_COMUNES)
    RetencionDeLaEstimacion.objects.create(
        estimacion=devuelve, retencion=vicios, calculada=D("246.91")
    )
    DevolucionDeRetencion.objects.create(
        estimacion=devuelve, retencion=elegido.retenciones.get(nombre=RETENCION), monto=D("1000")
    )
    deducir(devuelve, "150")
    autorizada(contrato(bosques, "Alvarado", admin), admin, 1, liquido="4640")


def test_el_renglon_da_la_retencion_y_las_devoluciones_aparte(director, con_la_devolucion):
    (obra,) = por_pagar.reporte(director).obras

    assert [
        (r.contratista, r.retencion, r.devoluciones, r.deducciones, r.liquido)
        for r in obra.renglones
    ] == [
        ("Alvarado", D("100.00"), D("0.00"), D("0.00"), D("4640.00")),
        ("Ramírez", D("864.19"), D("1000.00"), D("150.00"), D("12874.69")),
    ]


def test_el_pdf_lleva_la_columna_devoluciones_despues_de_la_retencion(
    client, director, con_la_devolucion
):
    client.force_login(director)
    lineas = lineas_del_pdf(client.get(reverse("reportes:por_pagar_pdf")).content)

    ramirez = renglon(lineas, "Ramírez")
    assert lineas[ramirez - 2] == (
        "Contratista Tipo Folio Periodo Importe Amortización Retención Devoluciones IVA "
        "Deducciones Líquido Pagado Por pagar"
    )
    assert lineas[ramirez] == (
        "Ramírez Subcontrato C-1 · E-1 23/11/2026 al 29/11/2026 $12,345.67 $1,234.57 $864.19 "
        "$1,000.00 $1,777.78 $150.00 $12,874.69 $0.00 $12,874.69"
    )
    # Control: sin devoluciones, la columna sale en cero.
    assert " $100.00 $0.00 $200.00 $0.00 $4,640.00 " in lineas[renglon(lineas, "Alvarado")]
