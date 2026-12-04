"""El Reporte de costo sin JavaScript (spec #654, ticket #660): en «Por partida», el formulario de
«Acumulado al» con sus selectores (tipo, presupuesto y lote) llega marcado para
`static/js/recargar-al-elegir.js`, con «Ver» dentro y sin ocultar, porque la fecha lo sigue
pidiendo. Por obra, por semana y el de la bolsa solo traen la fecha: no se marcan. Con
JavaScript, elegir un lote recarga con la fecha puesta: lo vigila
`test_por_partida_al_elegir_en_navegador.py`."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from tests.elementos import elemento
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_por_partida_trae_ver_dentro_del_formulario_de_sus_selectores_sin_ocultar(client, g):
    client.force_login(g.direccion)
    edificio_2 = g.muros(2).lote

    html = client.get(
        reverse("reportes:partidas", args=[g.obra.pk]), {"al": "2026-10-15", "lote": edificio_2.pk}
    ).text

    del_selector = elemento(html, f"[{MARCA}]")
    assert 'name="al" value="2026-10-15"' in del_selector
    assert f'<option value="{edificio_2.pk}" selected>' in elemento(del_selector, "#lote")
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)


@pytest.mark.parametrize("vista", ["reportes:obra", "reportes:semanas", "reportes:bolsa"])
def test_con_solo_la_fecha_el_formulario_no_se_marca(client, g, vista):
    client.force_login(g.direccion)

    html = client.get(reverse(vista, args=[g.obra.pk]), {"al": "2026-10-15"}).text

    assert MARCA not in html
    # Control: el formulario de la fecha sí está, con la fecha y su «Ver».
    formulario = elemento(html, "[data-filtros-del-reporte]")
    assert 'name="al" value="2026-10-15"' in formulario
    assert ">Ver</button>" in formulario
