"""Los pasos de la partida y del lote de una salida del almacén, agrupados: las posiciones por
etiqueta de ubicación y los lotes por etapa o manzana (spec #329)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from almacen.tests.test_salidas import Almacen, obra_con_almacen
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import publicar_sintetico, renglon_de_opus
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _nueva(g, consulta) -> str:
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + consulta


def _bandas(html):
    return [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", banda)).strip()
        for banda in elementos(html, "[data-banda]")
    ]


def _control(g):
    return get_user_model().objects.get(username=f"control-{g.obra.pk}")


def test_la_partida_sale_agrupada_por_etiqueta_con_todo_el_edificio_al_final(client, g):
    cemento = g.entra("MAT-CEM", "10")
    partidas.etiquetar(_control(g), g.presupuesto, {g.cimentacion(1): "PB"})
    client.force_login(g.almacenista)

    html = client.get(_nueva(g, f"?insumo={cemento.pk}")).text

    assert _bandas(html) == ["PB 1", "Todo el edificio 1"]
    pb = elemento(html, "[data-grupo=PB]")
    # Cada liga manda lo mismo que antes: la posición, para elegir después el lote.
    assert f'href="?insumo={cemento.pk}&amp;posicion={g.cimentacion(1).pk}">Cimentación<' in pb
    assert "Muros" not in pb
    todo = elemento(html, '[data-grupo="Todo el edificio"]')
    assert f'href="?insumo={cemento.pk}&amp;posicion={g.muros(1).pk}">Muros<' in todo
    assert "3 lotes" in todo


def _con_manzanas_y_etapas(g):
    """Edificio 1 en la manzana «10» y la etapa «Primera»; Edificio 2 en la «2», sin etapa;
    Edificio 3 sin manzana, en «Primera» (no consecutivo con el 1)."""
    dos = ficha_del_lote.nueva_manzana(g.obra, "2")
    diez = ficha_del_lote.nueva_manzana(g.obra, "10")
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera")
    ficha_del_lote.cambiar(g.muros(1).lote, manzana=diez, etapa=primera)
    ficha_del_lote.cambiar(g.muros(2).lote, manzana=dos, etapa=None)
    ficha_del_lote.cambiar(g.muros(3).lote, manzana=None, etapa=primera)


def _elegidas(html, insumo):
    return re.findall(rf'href="\?insumo={insumo.pk}&amp;p=(\d+)"', html)


def test_el_lote_sale_agrupado_por_etapa_y_cada_liga_manda_lo_mismo(client, g):
    cemento = g.entra("MAT-CEM", "10")
    _con_manzanas_y_etapas(g)
    client.force_login(g.almacenista)

    html = client.get(_nueva(g, f"?insumo={cemento.pk}&posicion={g.muros(1).pk}")).text

    assert _bandas(html) == ["Primera 2", "Sin etapa 1"]
    primera = elemento(html, "[data-grupo=Primera]")
    assert _elegidas(primera, cemento) == [str(g.muros(1).pk), str(g.muros(3).pk)]
    sin_etapa = elemento(html, '[data-grupo="Sin etapa"]')
    assert _elegidas(sin_etapa, cemento) == [str(g.muros(2).pk)]


def test_el_lote_sale_agrupado_por_manzana_en_orden_natural(client, g):
    cemento = g.entra("MAT-CEM", "10")
    _con_manzanas_y_etapas(g)
    client.force_login(g.almacenista)
    paso = f"?insumo={cemento.pk}&posicion={g.muros(1).pk}&agrupar=manzana"

    html = client.get(_nueva(g, paso)).text

    assert _bandas(html) == ["2 1", "10 1", "Sin manzana 1"]
    assert _elegidas(elemento(html, "[data-grupo=10]"), cemento) == [str(g.muros(1).pk)]
    assert _elegidas(elemento(html, "[data-grupo=2]"), cemento) == [str(g.muros(2).pk)]


def test_con_ninguno_el_lote_sale_plano_y_el_selector_conserva_el_paso(client, g):
    cemento = g.entra("MAT-CEM", "10")
    _con_manzanas_y_etapas(g)
    client.force_login(g.almacenista)
    paso = f"?insumo={cemento.pk}&posicion={g.muros(1).pk}&agrupar=ninguno"

    html = client.get(_nueva(g, paso)).text

    assert "data-banda" not in html
    lotes = elemento(html, "[data-lotes]")
    assert _elegidas(lotes, cemento) == [str(g.muros(n).pk) for n in (1, 2, 3)]
    selector = elemento(html, "[data-agrupar-lotes]")
    assert 'name="agrupar"' in selector
    assert 'name="etapa"' not in selector and 'name="manzana"' not in selector
    ocultos = re.findall(r'<input type="hidden" name="(\w+)" value="(\w+)"', selector)
    assert ocultos == [("insumo", str(cemento.pk)), ("posicion", str(g.muros(1).pk))]


def test_sin_manzanas_ni_etapas_el_lote_no_ofrece_agrupar(client, g):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)

    html = client.get(_nueva(g, f"?insumo={cemento.pk}&posicion={g.muros(1).pk}")).text

    assert 'name="agrupar"' not in html
    assert "data-banda" not in html
    lotes = elemento(html, "[data-lotes]")
    assert _elegidas(lotes, cemento) == [str(g.muros(n).pk) for n in (1, 2, 3)]


def test_sin_lotes_la_partida_sale_agrupada_con_lo_sin_area_al_final(client):
    """En un presupuesto sin lotes el rótulo de lo sin etiqueta es «Sin área», no «Todo el
    edificio»: Edificio 1 y 3 en «Norte», Edificio 2 sin etiqueta."""
    obra = crear_obra("Urbanización del Valle")
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=None).presupuesto
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (10, 20, 30)])
    uno, dos, tres = (p.partidas[0] for p in vigente.posiciones(presupuesto))
    partidas.etiquetar(control, presupuesto, {uno: "Norte", dos: "", tres: "Norte"})
    almacenista = crear_usuario(f"almacenista-{obra.pk}")
    asignar(almacenista, "almacenista", obra)
    cemento = Almacen(obra, presupuesto, almacenista).entra("MAT-CEM", "10")
    client.force_login(almacenista)

    html = client.get(reverse("almacen:nueva_salida", args=[obra.pk]) + f"?insumo={cemento.pk}")

    assert _bandas(html.text) == ["Norte 2", "Sin área 1"]
    assert "Todo el edificio" not in html.text
    assert f'p={dos.pk}"' in elemento(html.text, '[data-grupo="Sin área"]')
