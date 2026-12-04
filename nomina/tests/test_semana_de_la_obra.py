"""La semana de la obra con nómina (#234): con una nómina semanal capturada la ficha ya no cambia
el día de inicio de semana; la nómina previa no lo fija."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from nomina import previa, semanal
from obras.tests.utiles import crear_administrador, crear_maistro, crear_obra, crear_usuario
from programa import semanas

pytestmark = pytest.mark.django_db

EN_JUEVES = {"domicilio": "", "inicio_de_semana": "3"}


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def rh():
    return crear_usuario("recursos-humanos")


def test_con_una_nomina_semanal_la_ficha_no_cambia_los_dias_de_la_semana(client, obra, rh):
    chuy = crear_maistro(obra, nombre="Chuy Ibarra")
    semanal.guardar(rh, obra, semanas.en_curso(obra).anterior(), {chuy: D("4500")})
    client.force_login(crear_administrador())

    respuesta = client.post(reverse("obras:ficha", args=[obra.pk]), EN_JUEVES)

    assert respuesta.status_code == 200
    assert "la obra ya tiene nóminas semanales" in respuesta.text
    obra.refresh_from_db()
    assert obra.inicio_de_semana == 0


def test_con_solo_la_nomina_previa_la_ficha_si_cambia_los_dias(client, obra, rh):
    previa.guardar(rh, obra, datetime.date(2026, 10, 1), D("187500.00"))
    client.force_login(crear_administrador())

    respuesta = client.post(reverse("obras:ficha", args=[obra.pk]), EN_JUEVES)

    assert respuesta.status_code == 302
    obra.refresh_from_db()
    assert obra.inicio_de_semana == 3
