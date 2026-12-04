"""Las cifras derivadas de la carátula (#301; ADR 0012): el % acumulado, el monto por vivienda y
las notas al pie salen de `cobro.caratula`, redondeados una sola vez con la regla de cobro
(half-up), y el PDF y las páginas dicen lo mismo."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, caratula, contratos, pdf
from cobro.models import TipoDeRenglon
from cobro.tests.imagenes import paginas
from cobro.tests.utiles import a_mano, contrato, emitir
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

SIN_NOTAS = "Sin liberaciones, deducciones, penalizaciones ni sobrescrituras."
MENOS = "\N{MINUS SIGN}"


def _contrato(obra, control, **datos):
    """Un contrato con un concepto a mano de P.A. 1 (el volumen es el importe)."""
    elegido = contrato(obra, "INF-0301", quien=control, **datos)
    return elegido, a_mano(elegido, control, precio=D("1"), cantidad=D("100000000"))


def _estimacion(control, elegido, concepto, importe):
    borrador = borradores.crear(control, elegido)
    borradores.a_mano(borrador, concepto, volumen=importe, renglones=[("Calle Pino", importe)])
    return borrador


def _hoja_de_la_caratula(estimacion) -> str:
    (hoja,) = [h for h in paginas(pdf.de_la_estimacion(estimacion)) if "Carátula" in h]
    return hoja


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# El % acumulado.


def test_12_250_sobre_un_millon_es_1_23_por_ciento_en_la_caratula_y_en_el_pdf(obra, control):
    elegido, concepto = _contrato(obra, control, monto_original=D("1000000"))
    # Dos filas de 6 125 (0.6125 %: 0.61 cada una); el acumulado, 1.225 %, es 1.23 y no 1.22.
    emitir(_estimacion(control, elegido, concepto, D("6125")))
    borrador = _estimacion(control, elegido, concepto, D("6125"))

    la_caratula = caratula.de(borrador)

    assert [f.porcentaje for f in la_caratula.filas] == [D("0.61"), D("0.61")]
    assert la_caratula.porcentaje_acumulado == D("1.23")
    assert "Total $12,250.00 1.23 %" in _hoja_de_la_caratula(borrador)


# El monto por vivienda.


def test_1_234_567_25_entre_2_viviendas_es_617_283_63_en_la_caratula_el_pdf_y_la_pagina(
    client, obra, control
):
    elegido, concepto = _contrato(obra, control, monto_original=D("1234567.25"), viviendas=2)
    borrador = _estimacion(control, elegido, concepto, D("1000"))
    client.force_login(control)

    html = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text

    assert caratula.de(borrador).monto_por_vivienda == D("617283.63")
    assert "Monto por vivienda: $617,283.63" in _hoja_de_la_caratula(borrador)
    assert "$617,283.63" in elemento(html, "[data-monto-por-vivienda]")


def test_sin_viviendas_no_hay_monto_por_vivienda(client, obra, control):
    elegido, concepto = _contrato(obra, control, monto_original=D("1234567.25"), viviendas=0)
    borrador = _estimacion(control, elegido, concepto, D("1000"))
    client.force_login(control)

    html = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text

    assert caratula.de(borrador).monto_por_vivienda is None
    assert "data-monto-por-vivienda" not in html
    assert "por vivienda" not in html
    # Control: la misma página sí dice las viviendas contractuales.
    assert _texto(elemento(html, "[data-viviendas-contractuales]")) == "Viviendas contractuales 0"


# Las notas al pie.


@pytest.fixture
def con_anticipo(obra, control):
    elegido, concepto = _contrato(obra, control, monto_original=D("1000000"), retencion=D("5"))
    contratos.agregar_anticipo(
        elegido, numero="A-1", fecha=datetime.date(2026, 10, 1), monto=D("300000")
    )
    return elegido, concepto


def test_las_notas_al_pie_de_tres_estimaciones_son_las_mismas_en_el_pdf_y_en_la_vista_previa(
    client, control, con_anticipo
):
    elegido, concepto = con_anticipo
    anticipo = elegido.anticipos.get()
    # Cada una de 100 000: amortiza 30 000 y retiene 5 000.
    primera = _estimacion(control, elegido, concepto, D("100000"))
    borradores.sobrescribir_retencion(primera, monto=D("0"), motivo="No aplica esta quincena")
    emitir(primera)
    segunda = _estimacion(control, elegido, concepto, D("100000"))
    borradores.agregar_renglon(segunda, TipoDeRenglon.DEDUCCION, texto="Agua", monto=D("500"))
    emitir(segunda)
    tercera = _estimacion(control, elegido, concepto, D("100000"))
    borradores.agregar_renglon(
        tercera, TipoDeRenglon.LIBERACION, texto="Libera la retención de la 1", monto=D("250")
    )
    borradores.sobrescribir_amortizacion(
        tercera, anticipo, monto=D("20000"), motivo="Acuerdo con el cliente"
    )
    client.force_login(control)

    notas = caratula.de(tercera).notas_al_pie
    hoja = _hoja_de_la_caratula(tercera)
    html = client.get(reverse("cobro:caratula", args=[tercera.pk])).text

    # Dentro de cada estimación: amortizaciones, retención y luego las notas.
    assert [(n.numero, n.texto, n.monto) for n in notas] == [
        (1, "retención: $0.00 en lugar de $5,000.00 calculados. No aplica esta quincena", None),
        (2, "Deducción: Agua", D("500.00")),
        (
            3,
            "amortización del anticipo a-1: $20,000.00 en lugar de $30,000.00 calculados. "
            "Acuerdo con el cliente",
            None,
        ),
        (3, "Liberación de retención: Libera la retención de la 1", D("-250.00")),
    ]
    pagina = _texto(elemento(html, "[data-notas-al-pie]"))
    assert pagina.startswith("Notas al pie ")
    for en_el_pdf, en_la_pagina in [
        (
            "Estimación 1 · retención: $0.00 en lugar de $5,000.00 calculados. No aplica esta "
            "quincena",
        )
        * 2,
        ("Estimación 2 · Deducción: Agua ($500.00)", "Estimación 2 · Deducción: Agua $500.00"),
        (
            "Estimación 3 · amortización del anticipo a-1: $20,000.00 en lugar de $30,000.00 "
            "calculados. Acuerdo con el cliente",
        )
        * 2,
        (
            # El signo menos tipográfico, también en el PDF: con Helvetica, ReportLab lo toma de
            # la fuente Symbol y el texto que se saca de la hoja lo trae.
            f"Estimación 3 · Liberación de retención: Libera la retención de la 1 ({MENOS}$250.00)",
            f"Estimación 3 · Liberación de retención: Libera la retención de la 1 {MENOS}$250.00",
        ),
    ]:
        assert en_el_pdf in " ".join(hoja.split()), en_el_pdf
        assert en_la_pagina in pagina, en_la_pagina
    assert SIN_NOTAS not in hoja and SIN_NOTAS not in pagina


def test_con_solo_una_amortizacion_sobrescrita_no_dice_sin_notas_y_dice_la_amortizacion(
    client, control, con_anticipo
):
    elegido, concepto = con_anticipo
    borrador = _estimacion(control, elegido, concepto, D("100000"))
    borradores.sobrescribir_amortizacion(
        borrador, elegido.anticipos.get(), monto=D("20000"), motivo="Acuerdo con el cliente"
    )
    client.force_login(control)

    hoja = " ".join(_hoja_de_la_caratula(borrador).split())
    html = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text
    pagina = _texto(elemento(html, "[data-notas-al-pie]"))

    nota = (
        "Estimación 1 · amortización del anticipo a-1: $20,000.00 en lugar de $30,000.00 "
        "calculados. Acuerdo con el cliente"
    )
    assert nota in hoja and nota in pagina
    assert "Sin liberaciones" not in hoja
    assert "Sin liberaciones" not in html


def test_sin_ninguna_nota_el_pdf_y_las_tres_paginas_dicen_lo_mismo(client, control, con_anticipo):
    elegido, concepto = con_anticipo
    borrador = _estimacion(control, elegido, concepto, D("100000"))
    client.force_login(control)

    assert caratula.de(borrador).notas_al_pie == []
    assert SIN_NOTAS in " ".join(_hoja_de_la_caratula(borrador).split())
    for url in [
        reverse("cobro:estimacion", args=[borrador.pk]),
        reverse("cobro:caratula", args=[borrador.pk]),
        reverse("cobro:estimaciones", args=[elegido.pk]),
    ]:
        html = client.get(url).text
        assert _texto(elemento(html, "[data-notas-al-pie]")) == f"Notas al pie {SIN_NOTAS}", url


def test_en_una_estimacion_van_la_amortizacion_la_retencion_y_luego_las_notas(
    client, control, con_anticipo
):
    elegido, concepto = con_anticipo
    borrador = _estimacion(control, elegido, concepto, D("100000"))
    borradores.agregar_renglon(borrador, TipoDeRenglon.DEDUCCION, texto="Agua", monto=D("500"))
    borradores.sobrescribir_retencion(borrador, monto=D("1000"), motivo="Retiene menos")
    borradores.sobrescribir_amortizacion(
        borrador, elegido.anticipos.get(), monto=D("20000"), motivo="Acuerdo con el cliente"
    )
    borrador.refresh_from_db()
    client.force_login(control)

    amortizacion = (
        "Estimación 1 · amortización del anticipo a-1: $20,000.00 en lugar de $30,000.00 "
        "calculados. Acuerdo con el cliente"
    )
    retencion = (
        "Estimación 1 · retención: $1,000.00 en lugar de $5,000.00 calculados. Retiene menos"
    )
    deduccion = "Estimación 1 · Deducción: Agua"
    assert [n.texto.split(":")[0] for n in caratula.de(borrador).notas_al_pie] == [
        "amortización del anticipo a-1",
        "retención",
        "Deducción",
    ]
    hoja = " ".join(_hoja_de_la_caratula(borrador).split())
    html = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text
    pagina = _texto(elemento(html, "[data-notas-al-pie]"))
    for donde in (hoja, pagina):
        posiciones = [donde.find(nota) for nota in (amortizacion, retencion, deduccion)]
        assert -1 not in posiciones, (posiciones, donde)
        assert posiciones == sorted(posiciones), (posiciones, donde)
