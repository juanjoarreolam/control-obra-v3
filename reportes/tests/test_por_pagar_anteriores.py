"""«Pendiente de semanas anteriores» en «Por pagar a contratistas» (spec #909, #912): en
cada obra, las estimaciones autorizadas antes del lunes de la semana elegida (hora de Ciudad de
México) que siguen con saldo hoy; entran en el subtotal de la obra y en el total general. Hoy es el
jueves 3 de diciembre de 2026: la semana en curso va del lunes 30 de noviembre al domingo 6 de
diciembre."""

import datetime
from decimal import Decimal as D

import pytest

from obras.tests.utiles import con_rol, crear_usuario
from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, momento, pagar

pytestmark = pytest.mark.django_db


def _secciones(reporte) -> dict[str, tuple[list[tuple[str, D]], list[tuple[str, D]]]]:
    """Por obra, el folio y lo por pagar de los renglones de la semana y de los anteriores."""
    return {
        o.obra.nombre: (
            [(r.folio, r.por_pagar) for r in o.renglones],
            [(r.folio, r.por_pagar) for r in o.anteriores],
        )
        for o in reporte.obras
    }


def test_autorizada_antes_del_lunes_y_con_saldo_va_en_anteriores(bosques, admin, director):
    del_18 = autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="1160", autorizada_en=momento(18, 11)
    )

    assert _secciones(por_pagar.reporte(director)) == {
        "Bosques": ([], [(del_18.folio, D("1160.00"))])
    }


def test_la_de_anteriores_pagada_por_completo_no_aparece(bosques, admin, director):
    pagar(
        autorizada(
            contrato(bosques, "Ramírez", admin),
            admin,
            1,
            liquido="1160",
            autorizada_en=momento(18, 11),
        ),
        admin,
        "1160",
    )
    # El control: la de la semana de la misma obra sí sale.
    de_la_semana = autorizada(contrato(bosques, "Alvarado", admin), admin, 1, liquido="6280")

    assert _secciones(por_pagar.reporte(director)) == {
        "Bosques": ([(de_la_semana.folio, D("6280.00"))], [])
    }


def test_el_lunes_a_las_0_00_separa_las_dos_secciones(bosques, admin, director):
    del_domingo = autorizada(
        contrato(bosques, "Ramírez", admin),
        admin,
        1,
        liquido="1160",
        autorizada_en=momento(29, 11, 23, 59),
    )
    del_lunes = autorizada(
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="6280",
        autorizada_en=momento(30, 11),
    )

    assert _secciones(por_pagar.reporte(director)) == {
        "Bosques": ([(del_lunes.folio, D("6280.00"))], [(del_domingo.folio, D("1160.00"))])
    }


def test_el_subtotal_y_el_total_suman_las_dos_secciones(bosques, cerro, admin, director):
    de_la_semana = autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")
    pagar(de_la_semana, admin, "3000")
    autorizada(
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="1160",
        autorizada_en=momento(18, 11),
    )
    autorizada(contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320")

    reporte = por_pagar.reporte(director)

    assert [(o.obra.nombre, o.subtotal) for o in reporte.obras] == [
        ("Bosques", D("7440.00")),
        ("Cerro", D("2320.00")),
    ]
    assert reporte.total == D("9760.00")


def test_una_obra_que_solo_tiene_anteriores_si_aparece(bosques, cerro, admin, director):
    de_la_semana = autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="6280")
    anterior = autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(18, 11)
    )

    reporte = por_pagar.reporte(director)

    assert _secciones(reporte) == {
        "Bosques": ([(de_la_semana.folio, D("6280.00"))], []),
        "Cerro": ([], [(anterior.folio, D("2320.00"))]),
    }
    assert [o.subtotal for o in reporte.obras] == [D("6280.00"), D("2320.00")]


def test_con_una_semana_pasada_anteriores_es_lo_de_antes_de_ese_lunes(bosques, admin, director):
    del_18 = autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="1160", autorizada_en=momento(18, 11)
    )
    de_esa_semana = autorizada(
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="6280",
        autorizada_en=momento(24, 11),
    )
    autorizada(
        contrato(bosques, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(1, 12)
    )

    reporte = por_pagar.reporte(director, datetime.date(2026, 11, 23))

    assert reporte.semana.inicio == datetime.date(2026, 11, 23)
    assert _secciones(reporte) == {
        "Bosques": ([(de_esa_semana.folio, D("6280.00"))], [(del_18.folio, D("1160.00"))])
    }
    assert reporte.total == D("7440.00")


def test_los_anteriores_van_por_contratista_y_folio(bosques, admin, director):
    ramirez = contrato(bosques, "Ramírez", admin)
    alvarado = contrato(bosques, "Alvarado", admin)
    autorizada(ramirez, admin, 2, liquido="5800", autorizada_en=momento(20, 11))
    autorizada(alvarado, admin, 1, liquido="4640", autorizada_en=momento(25, 11))
    autorizada(ramirez, admin, 1, liquido="9280", autorizada_en=momento(10, 11))

    [de_la_obra] = por_pagar.reporte(director).obras

    assert [(r.contratista, r.folio) for r in de_la_obra.anteriores] == [
        ("Alvarado", "C-2 · E-1"),
        ("Ramírez", "C-1 · E-1"),
        ("Ramírez", "C-1 · E-2"),
    ]


def test_los_anteriores_solo_son_de_las_obras_donde_abre_los_pagos_y_ve_costos(
    bosques, cerro, admin
):
    del_18 = autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="1160", autorizada_en=momento(18, 11)
    )
    autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(18, 11)
    )
    usuario = con_rol(admin, crear_usuario("pagos-en-bosques"), bosques, "pagos.ver", "costos.ver")
    con_rol(admin, usuario, cerro, "pagos.ver")

    assert _secciones(por_pagar.reporte(usuario)) == {
        "Bosques": ([], [(del_18.folio, D("1160.00"))])
    }
