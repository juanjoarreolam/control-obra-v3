"""La hoja de Excel común (`presupuesto.hoja_de_excel`): un texto sale siempre como texto, diga lo
que diga, y los números y las fechas, como tales."""

import datetime
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from presupuesto.hoja_de_excel import Cantidad, Hoja, PorCiento


def _celdas(hoja: Hoja):
    """Las celdas de la primera fila del libro, leído de vuelta."""
    return next(load_workbook(io.BytesIO(hoja.bytes())).active.iter_rows())


@pytest.mark.parametrize("texto", ["=1+1", "=", "#N/A", "Cemento gris"])
def test_un_texto_sale_como_texto_tal_cual(texto):
    hoja = Hoja("Artículos")
    hoja.fila("Folio", texto)

    celda = _celdas(hoja)[1]

    assert (celda.data_type, celda.value) == ("s", texto)


def test_junto_a_un_texto_los_numeros_y_las_fechas_siguen_como_tales():
    hoja = Hoja("Artículos")
    hoja.fila("=1+1", D("10.255"), Cantidad(D("2.125")), 7, datetime.date(2026, 10, 14))

    celdas = _celdas(hoja)

    assert [c.data_type for c in celdas] == ["s", "n", "n", "n", "d"]
    assert [c.value for c in celdas] == [
        "=1+1",
        10.26,
        2.125,
        7,
        datetime.datetime(2026, 10, 14),
    ]


@pytest.mark.parametrize(
    ("porcentaje", "se_lee"),
    [
        ("6.25", "6.3"),  # la mitad, hacia arriba
        ("-6.25", "-6.3"),
        ("-0.05", "-0.1"),
        ("-0.04", "0"),  # sin «-0.0»
        ("0.04", "0"),
    ],
)
def test_un_porcentaje_sale_a_una_decima_y_sin_signo_si_redondea_a_cero(porcentaje, se_lee):
    hoja = Hoja("Desviación")
    hoja.fila("Materiales", PorCiento(None), PorCiento(D(porcentaje)))

    _, sin_porcentaje, con_porcentaje = _celdas(hoja)

    assert (con_porcentaje.data_type, str(con_porcentaje.value)) == ("n", se_lee)
    assert sin_porcentaje.value is None
