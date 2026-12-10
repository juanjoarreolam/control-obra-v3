"""La bolsa de indirectos de una obra (spec #36, #53): su total (el de #50), lo cargado (por ahora,
los gastos indirectos de la obra), lo disponible (el total menos lo cargado) y si está rebasada,
con lo disponible negativo.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: Arboleda al 6.03 %, con el total
de su bolsa en $3,215.04, y Cumbres al 0 %.
"""

from decimal import Decimal as D

import pytest

from pagos import bolsa_de_indirectos, gastos_indirectos
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, VIGILANCIA, Gastos, dia

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _cifras(bolsa) -> tuple:
    return bolsa.total, bolsa.cargado, bolsa.disponible, bolsa.rebasada


def test_arboleda_con_la_renta_y_la_vigilancia(c):
    assert _cifras(bolsa_de_indirectos.de(c.arboleda)) == (
        D("3215.04"),
        D("2050.50"),
        D("1164.54"),
        False,
    )


def test_con_papeleria_de_1164_54_queda_en_cero_sin_rebasar(c):
    c.capturar(c.c1, c.arboleda, "Papelería", dia(10, 20), "1164.54")

    bolsa = bolsa_de_indirectos.de(c.arboleda)
    assert (bolsa.disponible, bolsa.rebasada) == (D("0.00"), False)


def test_con_papeleria_de_1164_55_queda_en_menos_un_centavo_y_rebasada(c):
    c.capturar(c.c1, c.arboleda, "Papelería", dia(10, 20), "1164.55")

    bolsa = bolsa_de_indirectos.de(c.arboleda)
    assert (bolsa.disponible, bolsa.rebasada) == (D("-0.01"), True)


def test_cumbres_al_cero_con_la_topografia_queda_rebasada(c):
    """Que con el % en cero no avise lo prueba #55: la lectura sí la da por rebasada."""
    assert _cifras(bolsa_de_indirectos.de(c.cumbres)) == (
        D("0.00"),
        D("500.00"),
        D("-500.00"),
        True,
    )


def test_la_topografia_no_carga_arboleda(c):
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2050.50")
    # Control: corregirla sí cambia lo cargado de Cumbres, y no el de Arboleda.
    gastos_indirectos.corregir(c.c1, c.topografia, "Topografía", dia(10, 8), D("650.00"))
    assert bolsa_de_indirectos.de(c.cumbres).cargado == D("650.00")
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2050.50")


def test_al_quitar_la_vigilancia_lo_cargado_de_arboleda_baja_de_2050_50_a_1200(c):
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2050.50")

    gastos_indirectos.quitar(c.c1, c.vigilancia)

    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("1200.00")


def test_al_corregir_la_renta_a_1300_lo_cargado_sube_a_2150_50(c):
    gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00"))

    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2150.50")


def test_la_bolsa_lleva_sus_gastos_por_fecha(c):
    c.capturar(c.c1, c.arboleda, "Papelería", dia(10, 1), "99.00")

    assert [(g.concepto, g.fecha) for g in bolsa_de_indirectos.de(c.arboleda).gastos] == [
        ("Papelería", dia(10, 1)),
        (RENTA, dia(10, 5)),
        (VIGILANCIA, dia(10, 14)),
    ]


def test_una_obra_al_cero_y_sin_gastos_da_cero_en_todo(time_machine):
    c = Gastos(time_machine, con_gastos=False)

    assert _cifras(bolsa_de_indirectos.de(c.cumbres)) == (
        D("0.00"),
        D("0.00"),
        D("0.00"),
        False,
    )
    assert bolsa_de_indirectos.de(c.cumbres).gastos == []
