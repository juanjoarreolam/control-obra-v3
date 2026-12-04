"""Reprogramación sugerida (#215): lo no cumplido la semana pasada, que no se volvió a programar,
se sugiere en la hoja del lote para la semana siguiente a la en curso, al mismo paso; se acepta de
golpe (con las reglas de captura) o se descarta hasta que se congele la semana siguiente.

Hoy es el martes 20/10/2026 (`conftest`): la semana pasada es la del 12/10, la en curso la del
19/10 y la siguiente, la primera editable, la del 26/10 (`utiles.semana(1)`)."""

import datetime

import pytest

from compras.tests.utiles import arboleda
from presupuesto import vigente
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico
from programa import sugerencia
from programa.tests.en_el_tiempo import DEL_12, DEL_19, capturado_el, el_dia, programada_antes
from programa.tests.utiles import programado, programar, semana

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _sugeridas(presupuesto, lote):
    propuesta = sugerencia.de(presupuesto, lote)
    return [(s.partida, s.paso) for s in propuesta.actividades] if propuesta else []


def test_lo_no_cumplido_la_semana_pasada_se_sugiere_para_la_siguiente_a_la_en_curso(
    time_machine, g, archivos_en_memoria
):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    programada_antes(time_machine, g.residente, g.obra, cimentacion, DEL_12, 25)
    capturado_el(
        time_machine,
        archivos_en_memoria,
        datetime.date(2026, 10, 14),
        g.residente,
        g.obra,
        [cimentacion],
        25,
    )

    propuesta = sugerencia.de(g.presupuesto, muros.lote)

    assert (propuesta.pasada.inicio, propuesta.para.inicio) == (DEL_12, semana(1))
    assert [(s.partida, s.paso, s.alcanzado) for s in propuesta.actividades] == [(muros, 50, 0)]


def test_aceptarla_crea_las_actividades_en_la_semana_siguiente_con_el_mismo_paso(time_machine, g):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    programada_antes(time_machine, g.residente, g.obra, cimentacion, DEL_12, 75)

    guardado = sugerencia.aceptar(g.residente, g.presupuesto, muros.lote)

    assert len(guardado.guardadas) == 2
    assert programado(muros) == {-1: 50, 1: 50}
    assert programado(cimentacion) == {-1: 75, 1: 75}
    assert sugerencia.de(g.presupuesto, muros.lote) is None


@pytest.mark.parametrize("n", [0, 1, 4])
def test_lo_ya_programado_despues_no_se_sugiere(time_machine, g, n):
    """En una semana editable (y en la en curso, que ya lo trae)."""
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    if n == 0:
        programada_antes(time_machine, g.residente, g.obra, muros, DEL_19, 75)
    else:
        programar(g.residente, g.obra, muros, n, 75)

    assert sugerencia.de(g.presupuesto, muros.lote) is None


def test_lo_que_ya_se_alcanzo_despues_de_la_semana_no_se_sugiere(
    time_machine, g, archivos_en_memoria
):
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    # el lunes siguiente
    capturado_el(time_machine, archivos_en_memoria, DEL_19, g.residente, g.obra, [muros], 50)

    assert sugerencia.de(g.presupuesto, muros.lote) is None


def test_lo_retirado_no_se_sugiere(time_machine, g):
    muros = g.muros(3)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)

    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    assert sugerencia.de(g.presupuesto, muros.lote) is None


def test_descartada_no_vuelve_en_ese_lote_hasta_que_se_congela_la_semana_siguiente(time_machine, g):
    muros_1, muros_2, cimentacion_1 = g.muros(1), g.muros(2), g.cimentacion(1)
    for partida in (muros_1, muros_2):
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_12, 50)
    programada_antes(time_machine, g.residente, g.obra, cimentacion_1, DEL_19, 25)

    sugerencia.descartar(g.residente, g.presupuesto, muros_1.lote)
    sugerencia.descartar(g.residente, g.presupuesto, muros_1.lote)  # dos veces, una sola

    assert sugerencia.de(g.presupuesto, muros_1.lote) is None
    assert _sugeridas(g.presupuesto, muros_2.lote) == [(muros_2, 50)]
    assert sugerencia.aceptar(g.residente, g.presupuesto, muros_1.lote).guardadas == []
    el_dia(
        time_machine, datetime.date(2026, 10, 27)
    )  # se congela la del 26: la pasada es la del 19
    assert _sugeridas(g.presupuesto, muros_1.lote) == [(cimentacion_1, 25)]


def test_en_urbanizacion_se_sugiere_en_el_presupuesto(time_machine):
    g = arboleda(nivel_de_lotificacion=None)
    edificio = vigente.partidas(g.presupuesto)[0]
    programada_antes(time_machine, g.residente, g.obra, edificio, DEL_12, 25, lote=None)

    assert _sugeridas(g.presupuesto, None) == [(edificio, 25)]
    sugerencia.aceptar(g.residente, g.presupuesto, None)
    assert programado(edificio, lote=None) == {-1: 25, 1: 25}
