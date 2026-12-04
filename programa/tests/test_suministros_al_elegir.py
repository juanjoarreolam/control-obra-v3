"""El Programa de suministros sin JavaScript (spec #654, ticket #660): su formulario de «Semana» y
búsqueda llega marcado para `static/js/recargar-al-elegir.js`, con «Ver» dentro y sin ocultar,
porque la búsqueda lo sigue pidiendo. Con JavaScript, elegir la semana recarga sola y lleva lo
escrito: lo vigila `test_suministros_al_elegir_en_navegador.py`."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from tests.elementos import elemento
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db


def test_la_semana_y_la_busqueda_traen_ver_dentro_de_su_formulario_sin_ocultar(client):
    g = arboleda()
    client.force_login(g.residente)

    html = client.get(reverse("programa:suministros", args=[g.obra.pk]), {"q": "cem"}).text

    del_selector = elemento(html, f"[{MARCA}]")
    assert 'name="semana" id="semana"' in del_selector
    assert 'name="q" value="cem"' in del_selector
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)
