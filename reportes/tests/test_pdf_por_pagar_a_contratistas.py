"""El PDF de «Por pagar a contratistas» (spec #909, #910), con el cliente de Django: la liga en
General, el 403, el nombre del archivo y lo que trae: el encabezado, cada obra con sus renglones y
su subtotal, y el total general. Hoy es el jueves 3 de diciembre de 2026 a las 10:15."""

import pytest
from django.urls import reverse

from obras.tests.utiles import con_rol, crear_obra, crear_usuario
from reportes.tests.utiles_por_pagar import (
    autorizada,
    contrato,
    lineas_del_pdf,
    menu,
    pagar,
    renglon,
)
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

URL = reverse("reportes:por_pagar_pdf")
PANTALLA = reverse("reportes:por_pagar")
ROTULOS = (
    "Contratista Tipo Folio Periodo Importe Amortización Retención Devoluciones IVA Deducciones "
    "Líquido Pagado Por pagar"
)
NADA_POR_PAGAR = (
    "No hay nada por pagar a contratistas en esta semana ni pendiente de semanas anteriores."
)


def _descarga(client, usuario):
    client.force_login(usuario)
    respuesta = client.get(URL)
    assert respuesta.status_code == 200
    return respuesta


def test_responde_un_pdf_que_se_descarga_con_el_lunes_en_el_nombre(client, director, de_la_semana):
    respuesta = _descarga(client, director)

    assert respuesta["Content-Type"] == "application/pdf"
    assert respuesta["Content-Disposition"] == (
        'attachment; filename="por-pagar-a-contratistas-2026-11-30.pdf"'
    )
    assert respuesta.content.startswith(b"%PDF")


def test_el_encabezado_dice_la_semana_y_cuando_se_genero(client, director, de_la_semana):
    lineas = lineas_del_pdf(_descarga(client, director).content)

    assert lineas[:3] == [
        "Por pagar a contratistas",
        "Semana del 30/11/2026 al 06/12/2026",
        "Generado el 03/12/2026 10:15",
    ]


def test_cada_obra_lleva_sus_renglones_su_subtotal_y_al_final_el_total(
    client, director, de_la_semana
):
    lineas = lineas_del_pdf(_descarga(client, director).content)

    bosques, cerro = lineas.index("Bosques"), lineas.index("Cerro")
    alvarado = renglon(lineas, "Alvarado")
    ramirez = renglon(lineas, "Ramírez")
    zuniga = renglon(lineas, "Zúñiga")
    assert lineas[ramirez] == (
        "Ramírez Destajo C-1 · E-2 23/11/2026 al 29/11/2026 $10,000.00 $1,500.00 $500.00 "
        "$0.00 $1,280.00 $0.00 $9,280.00 $3,000.00 $6,280.00"
    )
    assert lineas[alvarado].endswith("$4,640.00 $0.00 $4,640.00")
    assert lineas[zuniga].endswith("$2,320.00 $0.00 $2,320.00")
    subtotal_de_bosques = lineas.index("Subtotal de Bosques $10,920.00")
    subtotal_de_cerro = lineas.index("Subtotal de Cerro $2,320.00")
    total = lineas.index("Total general $13,240.00")
    assert bosques < alvarado < ramirez < subtotal_de_bosques < cerro < zuniga < subtotal_de_cerro
    assert subtotal_de_cerro < total == len(lineas) - 1


def test_cada_dato_del_renglon_va_bajo_su_rotulo(client, director, de_la_semana):
    lineas = lineas_del_pdf(_descarga(client, director).content)

    ramirez = renglon(lineas, "Ramírez")
    # Una tabla por obra, cada una con sus rótulos en el orden de los datos del renglón.
    assert [linea for linea in lineas if linea.startswith("Contratista")] == [ROTULOS, ROTULOS]
    assert lineas[lineas.index("Bosques") + 1] == ROTULOS
    assert lineas[ramirez] == (
        "Ramírez Destajo C-1 · E-2 23/11/2026 al 29/11/2026 $10,000.00 $1,500.00 $500.00 "
        "$0.00 $1,280.00 $0.00 $9,280.00 $3,000.00 $6,280.00"
    )


def test_los_nombres_con_signos_salen_como_se_escribieron(client, admin, director):
    lomas = crear_obra("Lomas & Valle <2>")
    autorizada(contrato(lomas, "Pérez & Hijos <Sur>", admin), admin, 1, liquido="9280")

    lineas = lineas_del_pdf(_descarga(client, director).content)

    assert lineas[3] == "Lomas & Valle <2>"
    assert lineas[renglon(lineas, "Pérez")].startswith("Pérez & Hijos <Sur> Destajo C-1 · E-1 ")
    assert lineas[-2:] == ["Subtotal de Lomas & Valle <2> $9,280.00", "Total general $9,280.00"]


def test_con_algo_por_pagar_no_dice_que_no_hay_nada(client, director, de_la_semana):
    lineas = lineas_del_pdf(_descarga(client, director).content)

    assert "Total general $13,240.00" in lineas  # el control: el PDF trae lo por pagar
    assert NADA_POR_PAGAR not in lineas


def test_una_obra_sin_nada_por_pagar_no_sale_en_el_pdf(client, bosques, cerro, admin, director):
    autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")
    pagar(autorizada(contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320"), admin, "2320")

    lineas = lineas_del_pdf(_descarga(client, director).content)

    assert "Bosques" in lineas
    assert not [linea for linea in lineas if "Cerro" in linea or "Zúñiga" in linea]


def test_sin_nada_por_pagar_lo_dice_y_no_lleva_total(client, bosques, admin, director):
    pagar(autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280"), admin, "9280")

    lineas = lineas_del_pdf(_descarga(client, director).content)

    assert lineas[3:] == [NADA_POR_PAGAR]
    assert not [linea for linea in lineas if "Total" in linea or "Bosques" in linea]


def test_quien_no_ve_costos_en_ninguna_obra_no_tiene_la_liga_y_recibe_403(
    client, bosques, cerro, admin, de_la_semana
):
    usuario = con_rol(admin, crear_usuario("pagos-sin-costos"), bosques, "pagos.ver")
    con_rol(admin, usuario, cerro, "pagos.ver")

    de_bosques = menu(client, usuario, bosques)
    assert bosques.nombre in elemento(de_bosques, "[data-obra-del-menu]")  # el control: es el suyo
    assert PANTALLA not in de_bosques
    assert client.get(PANTALLA).status_code == 403
    assert client.get(URL).status_code == 403

    # El control: con «ver costos» en Bosques ve la liga, también en el menú de Cerro, abre la
    # pantalla y descarga el PDF, solo de Bosques.
    con_rol(admin, usuario, bosques, "costos.ver")
    assert PANTALLA in menu(client, usuario, cerro)
    assert client.get(PANTALLA).status_code == 200
    lineas = lineas_del_pdf(_descarga(client, usuario).content)
    assert "Total general $10,920.00" in lineas


def test_nadie_le_envia_nada(client, director, de_la_semana):
    client.force_login(director)

    assert client.get(URL).status_code == 200  # el control: el director sí lo descarga
    assert client.post(URL).status_code == 403


def test_lo_por_pagar_es_el_saldo_de_la_pantalla_de_pagos_del_contrato(
    client, bosques, admin, director
):
    del_contrato = contrato(bosques, "Ramírez", admin)
    pagar(autorizada(del_contrato, admin, 1, liquido="9280"), admin, "1000", "2000")

    lineas = lineas_del_pdf(_descarga(client, director).content)
    pantalla = client.get(reverse("subcontratos:pagos", args=[del_contrato.pk])).text

    assert lineas[renglon(lineas, "Ramírez")].endswith("$9,280.00 $3,000.00 $6,280.00")
    [documento] = elementos(elemento(pantalla, "[data-que-se-le-debe]"), "[data-documento]")
    assert "$6,280.00" in elemento(documento, "[data-etiqueta=Saldo]")
