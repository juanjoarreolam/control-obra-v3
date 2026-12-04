"""Los pasos de la partida y de los lotes de la captura de una requisición, agrupados: las
posiciones por etiqueta de ubicación y los lotes por etapa o manzana (spec #329)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import ficha_del_lote, partidas, vigente
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


def _agregar(requisicion, consulta=""):
    return reverse("compras:agregar", args=[requisicion.pk]) + consulta


def _bandas(html):
    return [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", banda)).strip()
        for banda in elementos(html, "[data-banda]")
    ]


def _control():
    return get_user_model().objects.get(username="control")


def test_la_partida_sale_agrupada_por_etiqueta_con_su_cuenta_y_lo_sin_area_al_final(client):
    # Sin lotes, tres posiciones: Edificio 1 y 3 en «Norte» (no consecutivas), Edificio 2 sin
    # etiqueta.
    g = arboleda(nivel_de_lotificacion=None)
    uno, dos, tres = (p.partidas[0] for p in vigente.posiciones(g.presupuesto))
    partidas.etiquetar(_control(), g.presupuesto, {uno: "Norte", dos: "", tres: "Norte"})
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text

    assert _bandas(html) == ["Norte 2", "Sin área 1"]
    norte = elemento(html, "[data-grupo=Norte]")
    assert re.findall(r'href="\?p=(\d+)"', norte) == [str(uno.pk), str(tres.pk)]
    sin_area = elemento(html, '[data-grupo="Sin área"]')
    assert re.findall(r'href="\?p=(\d+)"', sin_area) == [str(dos.pk)]


def test_con_lotes_lo_sin_etiqueta_es_todo_el_edificio_y_la_liga_sigue_a_los_lotes(client):
    g = arboleda()
    partidas.etiquetar(_control(), g.presupuesto, {g.cimentacion(1): "PB"})
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text

    assert _bandas(html) == ["PB 1", "Todo el edificio 1"]
    pb = elemento(html, "[data-grupo=PB]")
    assert f'href="?p={g.cimentacion(1).pk}&amp;lotes=1">Cimentación<' in pb
    assert "Muros" not in pb
    todo = elemento(html, '[data-grupo="Todo el edificio"]')
    assert f'href="?p={g.muros(1).pk}&amp;lotes=1">Muros<' in todo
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


def _casillas(html):
    return re.findall(r'<input type="checkbox" name="p" value="(\d+)"', html)


def test_los_lotes_se_agrupan_por_etapa_si_la_obra_tiene_etapas(client):
    g = arboleda()
    _con_manzanas_y_etapas(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion, f"?p={g.muros(1).pk}&lotes=1")).text

    assert _bandas(html) == ["Primera 2", "Sin etapa 1"]
    primera = elemento(html, "[data-grupo=Primera]")
    assert _casillas(primera) == [str(g.muros(1).pk), str(g.muros(3).pk)]
    assert _casillas(elemento(html, '[data-grupo="Sin etapa"]')) == [str(g.muros(2).pk)]
    # Las casillas van en el formulario de siempre: mandan `p` y nada más.
    lotes = elemento(html, "[data-lotes]")
    assert sorted(_casillas(lotes)) == sorted(str(g.muros(n).pk) for n in (1, 2, 3))
    assert 'name="agrupar"' not in lotes


def test_los_lotes_se_agrupan_por_manzana_en_orden_natural(client):
    g = arboleda()
    _con_manzanas_y_etapas(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion, f"?p={g.muros(1).pk}&lotes=1&agrupar=manzana")).text

    assert _bandas(html) == ["2 1", "10 1", "Sin manzana 1"]
    assert _casillas(elemento(html, "[data-grupo=10]")) == [str(g.muros(1).pk)]
    assert _casillas(elemento(html, "[data-grupo=2]")) == [str(g.muros(2).pk)]


def test_con_ninguno_los_lotes_salen_planos_y_el_selector_conserva_el_paso(client):
    g = arboleda()
    _con_manzanas_y_etapas(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    paso = f"?p={g.muros(1).pk}&p={g.muros(3).pk}&lotes=1"

    html = client.get(_agregar(requisicion, paso + "&agrupar=ninguno")).text

    assert "data-banda" not in html
    assert _casillas(elemento(html, "[data-lotes]")) == [str(g.muros(n).pk) for n in (1, 2, 3)]
    # El «Agrupar por» vuelve al mismo paso, con los lotes que ya venían marcados.
    selector = elemento(html, "[data-agrupar-lotes]")
    assert 'name="agrupar"' in selector
    assert 'name="etapa"' not in selector and 'name="manzana"' not in selector
    ocultos = re.findall(r'<input type="hidden" name="(\w+)" value="(\w+)"', selector)
    assert ocultos == [("p", str(g.muros(1).pk)), ("p", str(g.muros(3).pk)), ("lotes", "1")]


def test_sin_manzanas_ni_etapas_no_sale_el_agrupar_por(client):
    g = arboleda()
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion, f"?p={g.muros(1).pk}&lotes=1")).text

    assert 'name="agrupar"' not in html
    assert "data-banda" not in html
    assert _casillas(elemento(html, "[data-lotes]")) == [str(g.muros(n).pk) for n in (1, 2, 3)]
