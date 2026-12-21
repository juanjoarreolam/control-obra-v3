"""La semana y el mes que pide la dirección en la nómina (`cuentas.enviados.fecha`): van de 2000 a
2100 y, fuera de ahí, contestan 404, como lo que no es una semana o un mes. Hoy es el martes 20 de
octubre de 2026 (`conftest`)."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def rh(obra):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", obra)
    return usuario


# El 1 ene del año 1 y el 27 dic 1999 son lunes: inicios de una semana de la obra.
@pytest.mark.parametrize("semana", ["0001-01-01", "1999-12-27", "2101-01-03", "9999-12-31"])
def test_una_semana_fuera_de_2000_a_2100_no_existe(client, obra, rh, semana):
    client.force_login(rh)
    url = reverse("nomina:semanal", args=[obra.pk])

    assert client.get(url, {"semana": semana}).status_code == 404
    assert client.post(f"{url}?semana={semana}", {}).status_code == 404


def test_la_primera_semana_de_2000_si_se_abre(client, obra, rh):
    client.force_login(rh)

    respuesta = client.get(reverse("nomina:semanal", args=[obra.pk]), {"semana": "2000-01-03"})

    assert respuesta.status_code == 200
    assert "semana=2000-01-10" in elemento(respuesta.text, "[data-semanas]")


@pytest.mark.parametrize("mes", ["0001-01", "1999-12", "2101-01", "9999-12"])
def test_un_mes_fuera_de_2000_a_2100_no_existe(client, obra, rh, mes):
    client.force_login(rh)
    url = reverse("nomina:cuotas", args=[obra.pk])

    assert client.get(url, {"mes": mes}).status_code == 404
    assert client.post(f"{url}?mes={mes}", {}).status_code == 404


def test_enero_de_2000_si_se_abre(client, obra, rh):
    client.force_login(rh)

    respuesta = client.get(reverse("nomina:cuotas", args=[obra.pk]), {"mes": "2000-01"})

    assert respuesta.status_code == 200
    assert "mes=2000-02" in elemento(respuesta.text, "[data-meses]")


@pytest.mark.parametrize("semana", ["0001-01-01", "9999-12-31"])
def test_la_comparacion_contesta_igual(client, obra, semana):
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)
    client.force_login(direccion)
    url = reverse("nomina:comparacion", args=[obra.pk])

    assert client.get(url, {"semana": semana}).status_code == 404
    assert client.get(url).status_code == 200  # control
