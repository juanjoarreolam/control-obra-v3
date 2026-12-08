"""«Por pagar a contratistas» toma su semana de la capa común (`cuentas.periodos`, spec #35,
#37): la de lunes a domingo, aunque la obra empiece la suya en otro día. Hoy es el jueves 3 de
diciembre de 2026."""

import datetime

import pytest

from obras.models import DiaDeLaSemana
from programa import semanas
from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, momento

pytestmark = pytest.mark.django_db

MIERCOLES_4 = datetime.date(2026, 11, 4)


def test_pedido_para_el_miercoles_4_es_la_semana_del_2_al_8_aunque_la_obra_empiece_en_jueves(
    bosques, admin, director
):
    bosques.inicio_de_semana = DiaDeLaSemana.JUEVES
    bosques.save()
    autorizada(  # el domingo 1 a las 23:59: de la semana anterior
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="4640",
        autorizada_en=momento(1, 11, 23, 59),
    )
    autorizada(  # el lunes 2 a las 0:00
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280", autorizada_en=momento(2, 11)
    )
    autorizada(  # el domingo 8 a las 23:59
        contrato(bosques, "Zúñiga", admin),
        admin,
        1,
        liquido="2320",
        autorizada_en=momento(8, 11, 23, 59),
    )
    autorizada(  # el lunes 9 a las 0:00: ya de la siguiente
        contrato(bosques, "Lozano", admin), admin, 1, liquido="1160", autorizada_en=momento(9, 11)
    )

    reporte = por_pagar.reporte(director, MIERCOLES_4)

    assert (reporte.semana.inicio, reporte.semana.fin) == (
        datetime.date(2026, 11, 2),
        datetime.date(2026, 11, 8),
    )
    [de_bosques] = reporte.obras
    assert [r.contratista for r in de_bosques.renglones] == ["Ramírez", "Zúñiga"]
    assert [r.contratista for r in de_bosques.anteriores] == ["Alvarado"]
    # La semana de la obra del programa es otra cosa y no cambia: del jueves al miércoles.
    de_la_obra = semanas.de(bosques, MIERCOLES_4)
    assert (de_la_obra.inicio, de_la_obra.fin) == (
        datetime.date(2026, 10, 29),
        datetime.date(2026, 11, 4),
    )
