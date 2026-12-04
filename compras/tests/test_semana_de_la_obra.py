"""La semana de la obra con requisición propuesta (#409): con una propuesta viva la ficha ya no
cambia el día de inicio de semana, porque la propuesta guarda el inicio de la suya. Enviada o
descartada ya no lo fija, ni un borrador común, que no sale de ninguna semana."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda
from obras import ficha
from obras.models import DiaDeLaSemana
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

LUNES_DE_LA_PROPUESTA = datetime.date(2026, 11, 9)


@pytest.fixture
def como_administrador(client):
    client.force_login(crear_administrador())
    return client


@pytest.fixture
def con_actividades():
    """Doble de `programa`, que está arriba de `compras`: el conjunto de pk de las obras con
    actividades programadas."""
    obras: set[int] = set()
    real = ficha.registrar_usos_de_la_semana(
        "actividades programadas", lambda obra: obra.pk in obras
    )
    yield obras
    ficha.registrar_usos_de_la_semana("actividades programadas", real)


def _propuesta(g):
    return propuestas.crear(
        g.obra,
        LUNES_DE_LA_PROPUESTA,
        [Propuesto(g.insumo("MAT-CEM"), g.muros(1), D("4"))],
        necesidades={},
    )


def _al_jueves(client, obra):
    """Pide en la ficha que la semana de la obra empiece en jueves."""
    return client.post(
        reverse("obras:ficha", args=[obra.pk]),
        {"domicilio": "", "inicio_de_semana": DiaDeLaSemana.JUEVES},
    )


def _el_dia(obra):
    obra.refresh_from_db()
    return obra.inicio_de_semana


def _lo_que_lo_impide(respuesta):
    return elemento(respuesta.text, "#id_inicio_de_semana_error")


def test_con_una_propuesta_viva_la_ficha_no_cambia_el_dia_y_la_nombra(como_administrador):
    g = arboleda()
    _propuesta(g)

    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 200
    assert "la obra ya tiene una requisición propuesta." in _lo_que_lo_impide(respuesta)
    assert _el_dia(g.obra) == DiaDeLaSemana.LUNES


def test_sin_propuesta_ni_otros_usos_la_ficha_cambia_el_dia(como_administrador):
    g = arboleda()

    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 302
    assert _el_dia(g.obra) == DiaDeLaSemana.JUEVES


def test_enviada_la_propuesta_la_ficha_ya_cambia_el_dia(como_administrador):
    g = arboleda()
    propuesta = _propuesta(g)
    assert _al_jueves(como_administrador, g.obra).status_code == 200  # viva, lo impide

    requisiciones.enviar(g.residente, propuesta)
    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 302
    assert _el_dia(g.obra) == DiaDeLaSemana.JUEVES
    propuesta.refresh_from_db()
    assert propuesta.semana == LUNES_DE_LA_PROPUESTA  # la enviada guarda su semana como origen


def test_descartada_la_propuesta_la_ficha_ya_cambia_el_dia(como_administrador):
    g = arboleda()
    propuesta = _propuesta(g)
    assert _al_jueves(como_administrador, g.obra).status_code == 200  # viva, lo impide

    requisiciones.descartar(g.residente, propuesta)
    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 302
    assert _el_dia(g.obra) == DiaDeLaSemana.JUEVES


def test_un_borrador_comun_no_impide_cambiar_el_dia(como_administrador):
    g = arboleda()
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-ARE"), D("0.5"))

    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 302
    assert _el_dia(g.obra) == DiaDeLaSemana.JUEVES


def test_la_propuesta_de_otra_obra_no_impide_cambiar_el_dia(como_administrador):
    g = arboleda()
    otra = arboleda(obra="Real del Valle", sufijo="-real")
    _propuesta(otra)

    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 302
    assert _el_dia(g.obra) == DiaDeLaSemana.JUEVES
    assert _al_jueves(como_administrador, otra.obra).status_code == 200  # a la suya sí se lo impide


def test_con_actividades_y_la_propuesta_enviada_el_rechazo_no_nombra_la_propuesta(
    como_administrador, con_actividades
):
    g = arboleda()
    requisiciones.enviar(g.residente, _propuesta(g))
    con_actividades.add(g.obra.pk)

    respuesta = _al_jueves(como_administrador, g.obra)

    assert respuesta.status_code == 200
    assert "la obra ya tiene actividades programadas." in _lo_que_lo_impide(respuesta)
    assert "requisición propuesta" not in respuesta.text
    assert _el_dia(g.obra) == DiaDeLaSemana.LUNES


def test_con_actividades_y_propuesta_viva_el_rechazo_nombra_las_dos(
    como_administrador, con_actividades
):
    g = arboleda()
    _propuesta(g)
    con_actividades.add(g.obra.pk)

    respuesta = _al_jueves(como_administrador, g.obra)

    assert (
        "la obra ya tiene actividades programadas y una requisición propuesta."
        in _lo_que_lo_impide(respuesta)
    )
    assert _el_dia(g.obra) == DiaDeLaSemana.LUNES
