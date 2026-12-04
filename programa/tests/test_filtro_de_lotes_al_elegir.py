"""El filtro de las listas de lotes sin JavaScript (spec #654, ticket #658): `_filtro_de_lotes.html`
llega marcado para `static/js/recargar-al-elegir.js`, con «Ver» dentro y sin ocultar, en una
lista (Programa semanal › el presupuesto, con etapa, manzana y «Agrupar por») y en «Programar en
varios lotes» (solo el «Agrupar por»). Con JavaScript, cada selector se envía solo: lo vigila
`test_filtro_de_lotes_al_elegir_en_navegador.py`. Que «Ver» filtre por HTTP como hoy lo siguen
vigilando `test_pantallas_agrupadas.py` y `test_resumen_al_guardar.py`, sin cambiar.

Los lotes, clasificados con `utiles.clasificar`."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from programa.tests.utiles import clasificar
from tests.elementos import elemento
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    return g


def test_en_la_lista_el_filtro_trae_ver_dentro_y_sin_ocultar(client, g):
    client.force_login(g.residente)

    html = client.get(reverse("programa:presupuesto", args=[g.presupuesto.pk])).text

    del_filtro = elemento(html, f"[{MARCA}]")
    for campo in ('name="etapa"', 'name="manzana"', 'name="agrupar"'):
        assert campo in del_filtro
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)


def test_en_programar_en_varios_lotes_el_agrupar_por_trae_ver_dentro_y_sin_ocultar(client, g):
    client.force_login(g.residente)

    html = client.get(reverse("programa:en_masa", args=[g.presupuesto.pk])).text

    del_filtro = elemento(elemento(html, "[data-agrupar-lotes]"), f"[{MARCA}]")
    assert 'name="agrupar"' in del_filtro and 'name="manzana"' not in del_filtro
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    # Control: el formulario que programa no lleva la marca y su botón sigue ahí.
    assert MARCA not in elemento(html, "[data-programar]")
    assert carga_el_script(html)
