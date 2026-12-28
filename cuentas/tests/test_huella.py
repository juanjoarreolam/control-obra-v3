"""La huella de lo que una pantalla mostraba al abrirla (`cuentas.huella`, spec #186): igual para lo
mismo, otra si algo cambia, y sin dejar leer lo que lleva."""

import datetime
import re
from decimal import Decimal as D

import pytest

from cuentas import huella

SAL = "pruebas.huella"
DIA = datetime.date(2026, 10, 9)


def test_la_misma_vista_da_la_misma_huella_y_otra_vista_otra():
    vista = ("Material", 3, D("7800.00"), DIA, None, [("Muros", 25, 50)])

    assert huella.de(SAL, vista) == huella.de(SAL, list(vista))
    for otra in (
        ("Renta de equipo", *vista[1:]),
        (*vista[:3], DIA + datetime.timedelta(days=1), *vista[4:]),
        (*vista[:4], "", vista[5]),  # vacío no es lo mismo que sin dato
        (*vista[:5], [("Muros", 25, 75)]),
        (*vista[:5], [("Muros", 25), 50]),  # los mismos datos, agrupados de otra forma
    ):
        assert huella.de(SAL, otra) != huella.de(SAL, vista), otra


@pytest.mark.parametrize("igual", [80000, D("80000"), D("80000.0000"), D("8E+4")])
def test_una_cifra_vale_lo_mismo_con_los_decimales_que_traiga(igual):
    assert huella.de(SAL, [igual]) == huella.de(SAL, [D("80000.00")])
    # Control: un centavo más es otra cifra, y un texto no es una cifra.
    assert huella.de(SAL, [igual]) != huella.de(SAL, [D("80000.01")])
    assert huella.de(SAL, [igual]) != huella.de(SAL, ["80000"])


def test_una_fecha_no_es_el_texto_que_la_escribe():
    assert huella.de(SAL, [DIA]) != huella.de(SAL, ["2026-10-09"])
    # Control: la misma fecha, leída otra vez, sí es la misma.
    assert huella.de(SAL, [DIA]) == huella.de(SAL, [datetime.date.fromisoformat("2026-10-09")])


def test_el_cero_no_tiene_signo():
    assert huella.de(SAL, [D("-0.00")]) == huella.de(SAL, [0])


@pytest.mark.parametrize(
    "ajeno",
    [object(), 1.5, True, {"monto": 1}, {1}, D("NaN"), datetime.datetime(2026, 10, 9, 12)],
    ids=["objeto", "flotante", "booleano", "diccionario", "conjunto", "sin-numero", "con-hora"],
)
def test_lo_que_no_es_un_dato_simple_falla(ajeno):
    with pytest.raises(TypeError):
        huella.de(SAL, ["Material", [ajeno]])


def test_lleva_clave_y_sal_y_no_dice_lo_que_lleva(settings):
    suya = huella.de(SAL, [D("80000.00")])

    assert re.fullmatch("[0-9a-f]{64}", suya)
    assert huella.de("pruebas.otra", [D("80000.00")]) != suya
    # Sin la clave de la app no se puede probar cifra por cifra hasta dar con ella.
    settings.SECRET_KEY = "otra-clave"
    assert huella.de(SAL, [D("80000.00")]) != suya


def test_con_clave_firma_el_texto_tal_cual(settings):
    """La huella de una pantalla abierta antes de una versión sigue valiendo después."""
    settings.SECRET_KEY = "clave-de-la-prueba"

    assert huella.con_clave("compras.facturado_de_mas", "7|12:150.00") == (
        "e1c35ace000842394474bd2afec88901d5978ae999da68046656412661fe10ad"
    )
