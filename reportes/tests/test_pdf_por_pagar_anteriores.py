"""«Pendiente de semanas anteriores» en el PDF de «Por pagar a contratistas» (spec #909, #912):
bajo cada obra, después de los renglones de la semana, la sección con las estimaciones autorizadas
antes del lunes que siguen con saldo; el subtotal de la obra y el total general las suman. Hoy es
el jueves 3 de diciembre de 2026."""

import pytest
from django.urls import reverse

from reportes.tests.utiles_por_pagar import (
    autorizada,
    contrato,
    lineas_del_pdf,
    momento,
    pagar,
    renglon,
)

pytestmark = pytest.mark.django_db

ANTERIORES = "Pendiente de semanas anteriores"
ROTULOS = (
    "Contratista Tipo Folio Periodo Importe Amortización Retención Devoluciones IVA Deducciones "
    "Líquido Pagado Por pagar"
)


def _lineas(client, usuario) -> list[str]:
    client.force_login(usuario)
    respuesta = client.get(reverse("reportes:por_pagar_pdf"))
    assert respuesta.status_code == 200
    return lineas_del_pdf(respuesta.content)


def test_cada_obra_lleva_sus_anteriores_debajo_de_la_semana_y_los_suma(
    client, bosques, cerro, admin, director
):
    """Bosques: Ramírez con $6 280.00 de la semana y Alvarado con $1 160.00 del 18 de noviembre;
    Cerro: solo Zúñiga con $2 320.00 del 18 de noviembre."""
    pagar(autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280"), admin, "3000")
    autorizada(
        contrato(bosques, "Alvarado", admin, tipo="subcontrato"),
        admin,
        1,
        importe="1000",
        amortizacion="0",
        retencion="50",
        iva="210",
        liquido="1160",
        autorizada_en=momento(18, 11),
    )
    autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(18, 11)
    )

    lineas = _lineas(client, director)

    bosques, cerro = lineas.index("Bosques"), lineas.index("Cerro")
    ramirez, alvarado = renglon(lineas, "Ramírez"), renglon(lineas, "Alvarado")
    zuniga = renglon(lineas, "Zúñiga")
    de_bosques, de_cerro = [i for i, linea in enumerate(lineas) if linea == ANTERIORES]
    subtotal_de_bosques = lineas.index("Subtotal de Bosques $7,440.00")
    subtotal_de_cerro = lineas.index("Subtotal de Cerro $2,320.00")
    total = lineas.index("Total general $9,760.00")
    assert lineas[ramirez].endswith("$9,280.00 $3,000.00 $6,280.00")
    assert lineas[alvarado] == (
        "Alvarado Subcontrato C-2 · E-1 23/11/2026 al 29/11/2026 $1,000.00 $0.00 $50.00 "
        "$0.00 $210.00 $0.00 $1,160.00 $0.00 $1,160.00"
    )
    assert lineas[zuniga].endswith("$2,320.00 $0.00 $2,320.00")
    assert bosques < ramirez < de_bosques < alvarado < subtotal_de_bosques < cerro
    assert cerro < de_cerro < zuniga < subtotal_de_cerro < total == len(lineas) - 1


def test_una_obra_sin_anteriores_no_lleva_la_seccion(client, bosques, admin, director):
    autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="6280")

    lineas = _lineas(client, director)

    assert "Subtotal de Bosques $6,280.00" in lineas  # el control: la obra sí sale
    assert ANTERIORES not in lineas


def test_una_obra_con_solo_anteriores_no_lleva_renglones_de_la_semana(
    client, cerro, admin, director
):
    autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(18, 11)
    )

    lineas = _lineas(client, director)

    obra = lineas.index("Cerro")
    assert lineas[obra + 1] == ANTERIORES
    assert lineas[obra + 2] == ROTULOS
    assert lineas[obra + 3].startswith("Zúñiga")
    assert lineas[obra + 4 :] == ["Subtotal de Cerro $2,320.00", "Total general $2,320.00"]
