"""El importe de Opus de la obra (spec #36, ticket #50): la suma del de sus presupuestos vigentes,
vivienda y urbanización juntos, con la bolsa de la obra o sin ella. Es el de cada concepto, el que
el visor y Avance muestran, y no la explosión: el sintético da $53,317.3332 sin la bolsa y
$53,690.40 con ella, y su explosión con la bolsa, $53,691.73608."""

from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_obra
from presupuesto import vigente
from presupuesto.tests.utiles import obra_con_edificios_y_urbanizacion, publicar_sintetico

pytestmark = pytest.mark.django_db


def test_arboleda_con_el_sintetico_como_vivienda():
    arboleda = crear_obra()
    publicar_sintetico(arboleda, nivel_de_lotificacion=2)

    assert vigente.importe_de_opus(arboleda, con_bolsa=False) == D("53317.3332")
    assert vigente.importe_de_opus(arboleda, con_bolsa=True) == D("53690.40")


def test_cumbres_suma_la_vivienda_y_la_urbanizacion():
    cumbres = obra_con_edificios_y_urbanizacion()

    assert vigente.importe_de_opus(cumbres, con_bolsa=False) == D("106634.6664")
    assert vigente.importe_de_opus(cumbres, con_bolsa=True) == D("107380.80")


def test_una_obra_sin_presupuestos_vigentes_da_cero():
    sin_presupuestos = crear_obra("Los Fresnos")
    con_uno = crear_obra()
    publicar_sintetico(con_uno, nivel_de_lotificacion=2)

    assert vigente.importe_de_opus(sin_presupuestos, con_bolsa=False) == 0
    assert vigente.importe_de_opus(sin_presupuestos, con_bolsa=True) == 0
    # Control: la otra obra sí suma el suyo; no se mezclan.
    assert vigente.importe_de_opus(con_uno, con_bolsa=False) == D("53317.3332")
