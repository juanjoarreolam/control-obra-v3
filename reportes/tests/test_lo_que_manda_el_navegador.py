"""La fecha que pide la dirección de un reporte (`reportes.views.fecha_pedida`): va de 2000 a 2100
y, fuera de ahí, contesta 404, como una que no es fecha. Hoy es el jueves 3/12/2026."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from reportes.tests.utiles_por_pagar import HOY
from tests.elementos import elemento, etiqueta
from tests.enviados import FECHAS_FUERA

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("fuera", FECHAS_FUERA)
def test_una_fecha_fuera_de_2000_a_2100_no_existe(client, time_machine, fuera):
    time_machine.move_to(HOY, tick=False)
    g = arboleda()
    client.force_login(g.direccion)
    costo = reverse("reportes:obra", args=[g.obra.pk])
    por_pagar = reverse("reportes:por_pagar_pdf")

    assert client.get(costo, {"al": fuera}).status_code == 404
    assert client.get(por_pagar, {"semana": fuera}).status_code == 404
    # Control: el primer día que cabe y uno futuro, que se toma como hoy.
    primero = client.get(costo, {"al": "2000-01-01"})
    assert "al 01/01/2000" in elemento(primero.text, "#contenido")
    futuro = client.get(costo, {"al": "2100-12-31"})
    assert "al 03/12/2026" in elemento(futuro.text, "#contenido")
    assert client.get(por_pagar, {"semana": "2026-10-19"}).status_code == 200


def test_el_calendario_empieza_en_2000_y_termina_donde_el_reporte(client, time_machine):
    """El costo y la bolsa, hoy; lo por pagar, el domingo de la semana en curso."""
    time_machine.move_to(HOY, tick=False)
    g = arboleda()
    client.force_login(g.direccion)
    de_la_obra = [reverse(f"reportes:{v}", args=[g.obra.pk]) for v in ("obra", "bolsa")]

    for url, campo, hasta in (
        *((url, "#al", "2026-12-03") for url in de_la_obra),
        (reverse("reportes:por_pagar"), "#semana", "2026-12-06"),
    ):
        entrada = etiqueta(client.get(url).text, campo)
        assert f'min="2000-01-01" max="{hasta}"' in entrada, url
