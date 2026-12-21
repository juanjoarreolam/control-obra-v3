"""El día que pide la dirección del reporte de pagos (`cuentas.enviados.fecha`): va de 2000 a 2100
y, fuera de ahí, contesta 404, como uno que no es fecha."""

import pytest
from django.urls import reverse

from pagos.tests.casos_del_reporte import Reporte
from tests.elementos import elemento, etiqueta, texto
from tests.enviados import FECHAS_FUERA

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    return Reporte(archivos_en_memoria, time_machine)


@pytest.mark.parametrize("periodo", ["semana", "quincena"])
@pytest.mark.parametrize("dia", FECHAS_FUERA)
def test_un_dia_fuera_de_2000_a_2100_no_existe(client, c, periodo, dia):
    client.force_login(c.contabilidad)

    for url in (reverse("pagos:reporte"), reverse("pagos:reporte_excel")):
        assert client.get(url, {"periodo": periodo, "dia": dia}).status_code == 404, url


@pytest.mark.parametrize(
    ("dia", "dice"),
    [
        ("2000-01-01", "Semana del 27/12/1999 al 02/01/2000"),
        ("2100-12-31", "Semana del 27/12/2100 al 02/01/2101"),
    ],
)
def test_el_primer_y_el_ultimo_dia_si_se_consultan(client, c, dia, dice):
    client.force_login(c.contabilidad)

    html = client.get(reverse("pagos:reporte"), {"periodo": "semana", "dia": dia}).text

    assert texto(elemento(html, "[data-periodo]")) == dice


def test_el_calendario_del_dia_va_de_2000_a_2100(client, c):
    client.force_login(c.contabilidad)

    html = client.get(reverse("pagos:reporte")).text

    assert 'min="2000-01-01" max="2100-12-31"' in etiqueta(html, "[data-filtro-del-dia]")
