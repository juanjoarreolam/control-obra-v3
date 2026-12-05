"""Las deducciones en el PDF de «Por pagar a contratistas» (spec #909, #915): la columna
«Deducciones», entre «IVA» y «Líquido», en las tablas de la semana y de «Pendiente de semanas
anteriores»; el subtotal y el total siguen siendo de lo por pagar. Hoy es el jueves 3 de
diciembre de 2026."""

import pytest
from django.urls import reverse

from reportes.tests.utiles_por_pagar import (
    autorizada,
    contrato,
    deducir,
    lineas_del_pdf,
    momento,
    pagar,
    renglon,
)

pytestmark = pytest.mark.django_db

ROTULOS = (
    "Contratista Tipo Folio Periodo Importe Amortización Retención Devoluciones IVA Deducciones "
    "Líquido Pagado Por pagar"
)
ANTERIORES = "Pendiente de semanas anteriores"


def _lineas(client, usuario) -> list[str]:
    client.force_login(usuario)
    respuesta = client.get(reverse("reportes:por_pagar_pdf"))
    assert respuesta.status_code == 200
    return lineas_del_pdf(respuesta.content)


def test_las_deducciones_van_entre_el_iva_y_el_liquido_y_el_subtotal_es_lo_por_pagar(
    client, bosques, admin, director
):
    elegida = autorizada(
        contrato(bosques, "Ramírez", admin),
        admin,
        1,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1360",
        liquido="9060",
    )
    deducir(elegida, "300")
    pagar(elegida, admin, "3000")

    lineas = _lineas(client, director)

    ramirez = renglon(lineas, "Ramírez")
    assert lineas[ramirez - 1] == ROTULOS
    assert lineas[ramirez] == (
        "Ramírez Destajo C-1 · E-1 23/11/2026 al 29/11/2026 $10,000.00 $1,500.00 $500.00 "
        "$0.00 $1,360.00 $300.00 $9,060.00 $3,000.00 $6,060.00"
    )
    assert lineas[ramirez + 1 :] == ["Subtotal de Bosques $6,060.00", "Total general $6,060.00"]


def test_dos_deducciones_salen_sumadas_y_sin_deducciones_sale_cero(
    client, bosques, admin, director
):
    deducir(
        autorizada(contrato(bosques, "Ramírez", admin), admin, 1, importe="9180", liquido="8780"),
        "300",
        "200",
    )
    autorizada(contrato(bosques, "Alvarado", admin), admin, 1, liquido="4640")

    lineas = _lineas(client, director)

    assert lineas[renglon(lineas, "Ramírez")].endswith("$200.00 $500.00 $8,780.00 $0.00 $8,780.00")
    assert lineas[renglon(lineas, "Alvarado")].endswith("$200.00 $0.00 $4,640.00 $0.00 $4,640.00")


def test_la_columna_sale_tambien_en_pendiente_de_semanas_anteriores(
    client, bosques, admin, director
):
    deducir(
        autorizada(contrato(bosques, "Alvarado", admin), admin, 1, importe="6180", liquido="6080"),
        "200",
    )
    deducir(
        autorizada(
            contrato(bosques, "Ramírez", admin),
            admin,
            1,
            importe="1000",
            amortizacion="0",
            retencion="50",
            iva="210",
            liquido="1010",
            autorizada_en=momento(18, 11),
        ),
        "150",
    )

    lineas = _lineas(client, director)

    seccion, ramirez = lineas.index(ANTERIORES), renglon(lineas, "Ramírez")
    assert [linea for linea in lineas if linea.startswith("Contratista")] == [ROTULOS, ROTULOS]
    assert lineas[seccion + 1] == ROTULOS
    assert ramirez == seccion + 2
    assert lineas[ramirez] == (
        "Ramírez Destajo C-2 · E-1 23/11/2026 al 29/11/2026 $1,000.00 $0.00 $50.00 "
        "$0.00 $210.00 $150.00 $1,010.00 $0.00 $1,010.00"
    )
    # El control: la de la semana, arriba de la sección, con su propia deducción.
    assert renglon(lineas, "Alvarado") < seccion
    assert lineas[renglon(lineas, "Alvarado")].endswith("$200.00 $200.00 $6,080.00 $0.00 $6,080.00")
