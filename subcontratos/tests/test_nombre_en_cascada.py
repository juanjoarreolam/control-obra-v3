"""«Elige la posición» pinta el nombre de cada posición en cascada (spec #824, ticket #825): el
agrupador en su columna, una sola vez sobre sus partidas seguidas dentro de cada banda, y cada
partida con lo suyo, ligada a su renglón; el lector de pantalla oye el nombre entero.

Los datos son el caso base de la spec (`subcontratos.tests.utiles.muro_n1_y_escaleras`, fixture
`muro_n1`): tres edificios, con lotes «Entrega de Edificio 1», «2» y «3». En la rama modelo, el
agrupador «MURO N1» con sus conceptos «Fierro», «Molde» y «Colado» elegidos como partidas de
control, y el agrupador «Escaleras» elegido como partida. El destajo D-1 (`d1`) tiene «Fierro» en
los Edificios 1 y 3."""

import re
from html import unescape

import pytest
from django.urls import reverse

from presupuesto import partidas
from subcontratos.tests.utiles import COLADO, ESCALERAS, FIERRO, MOLDE
from tests.elementos import a_la_vista, abarca, columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db

MURO_N1 = (FIERRO, MOLDE, COLADO)


def _pantalla(client, control, elegido) -> str:
    client.force_login(control)
    html = client.get(reverse("subcontratos:alcance", args=[elegido.pk])).text
    return elemento(html, "#contenido")


def _fila(html: str, posicion) -> str:
    return elemento(html, f"[data-posicion={posicion.clave}]")


def test_el_agrupador_sale_una_vez_sobre_sus_tres_partidas(client, control, muro_n1, d1):
    presupuesto = muro_n1[FIERRO].presupuesto

    html = _pantalla(client, control, d1)

    tabla = elemento(html, f"[data-presupuesto={presupuesto.pk}]")
    assert columnas(tabla) == ["Agrupador", "Partida", "Lotes"]
    fierro, molde, colado = (_fila(html, muro_n1[n]) for n in MURO_N1)
    agrupador = elemento(fierro, "[data-agrupador]")
    assert (texto(agrupador), abarca(agrupador)) == ("MURO N1", 3)
    assert "data-agrupador" not in molde and "data-agrupador" not in colado
    assert [a_la_vista(elemento(f, "[data-partida]")) for f in (fierro, molde, colado)] == [
        "Fierro",
        "Molde",
        "Colado",
    ]
    assert len(elementos(html, "[data-agrupador]")) == 1
    assert "MURO N1 › Fierro" not in a_la_vista(tabla)
    # La banda abarca una columna más: la del agrupador.
    bandas = elementos(tabla, "[data-banda]")
    assert bandas and all('colspan="3"' in b for b in bandas)


def test_el_lector_de_pantalla_oye_el_nombre_entero(client, control, muro_n1, d1):
    fierro = muro_n1[FIERRO]

    html = _pantalla(client, control, d1)

    celda = elemento(_fila(html, fierro), "[data-partida]")
    assert texto(celda) == "MURO N1 › Fierro" == fierro.nombre
    assert a_la_vista(celda) == "Fierro"
    # La celda del agrupador no se lee: el nombre entero ya está en la de la partida.
    assert 'aria-hidden="true"' in elemento(_fila(html, fierro), "[data-agrupador]")


def test_la_partida_que_es_agrupador_ocupa_las_dos_columnas(client, control, muro_n1, d1):
    html = _pantalla(client, control, d1)

    fila = _fila(html, muro_n1[ESCALERAS])
    celda = elemento(fila, "[data-partida]")
    assert "data-agrupador" not in fila
    assert 'colspan="2"' in celda
    assert texto(celda) == a_la_vista(celda) == "Escaleras"
    # Control: la de un concepto no ocupa las dos.
    molde = _fila(html, muro_n1[MOLDE])
    assert 'colspan="2"' not in elemento(molde, "[data-partida]")


def test_el_agrupador_sale_al_principio_de_cada_banda(client, control, muro_n1, d1):
    presupuesto = muro_n1[FIERRO].presupuesto
    fierro, molde, colado = (muro_n1[n] for n in MURO_N1)
    partidas.etiquetar(control, presupuesto, {fierro.manda: "PB", molde.manda: "N1"})

    html = _pantalla(client, control, d1)

    por_banda = {
        texto(elemento(g, "[data-banda]")).rsplit(" ", 1)[0]: g
        for g in elementos(html, "[data-grupo]")
    }
    # «Colado» sigue en «N1», la que toma de su agrupador; «Escaleras», en todo el edificio.
    assert {
        banda: [texto(elemento(f, "[data-partida]")) for f in elementos(g, "[data-posicion]")]
        for banda, g in por_banda.items()
    } == {
        "PB": ["MURO N1 › Fierro"],
        "N1": ["MURO N1 › Molde", "MURO N1 › Colado"],
        "Todo el edificio": ["Escaleras"],
    }
    for banda, primera, cuantas in (("PB", fierro, 1), ("N1", molde, 2)):
        grupo = por_banda[banda]
        (agrupador,) = elementos(grupo, "[data-agrupador]")
        assert (texto(agrupador), abarca(agrupador)) == ("MURO N1", cuantas)
        assert agrupador in _fila(grupo, primera)
    assert "data-agrupador" not in _fila(por_banda["N1"], colado)
    # Control: «Escaleras», que es agrupador, no lleva celda de agrupador en su banda.
    assert elementos(por_banda["Todo el edificio"], "[data-agrupador]") == []


def test_tocar_la_partida_abre_su_renglon_que_sigue_con_el_nombre_entero(
    client, control, muro_n1, d1
):
    fierro = muro_n1[FIERRO]

    html = _pantalla(client, control, d1)

    celda = elemento(_fila(html, fierro), "[data-partida]")
    liga = unescape(re.search(r'href="([^"]+)"', celda)[1])
    assert liga == reverse("subcontratos:renglon", args=[d1.pk, fierro.clave])
    renglon = elemento(client.get(liga).text, "#contenido")
    assert texto(re.search(r"<h1[^>]*>.*?</h1>", renglon, re.S)[0]) == "MURO N1 › Fierro"
    # Control: el detalle del contrato también sigue con el nombre entero.
    detalle = client.get(reverse("subcontratos:contrato", args=[d1.pk])).text
    (en_el_detalle,) = elementos(elemento(detalle, "[data-alcance]"), "[data-posicion]")
    assert texto(en_el_detalle) == "MURO N1 › Fierro"
    # Una liga por partida: el agrupador no abre nada.
    tabla = elemento(html, f"[data-presupuesto={fierro.presupuesto.pk}]")
    assert len(re.findall(r"<a ", tabla)) == 4


def test_la_columna_de_lotes_y_el_resaltado_no_cambian(client, control, muro_n1, d1):
    html = _pantalla(client, control, d1)

    fierro = _fila(html, muro_n1[FIERRO])
    molde = _fila(html, muro_n1[MOLDE])
    assert texto(elemento(fierro, "[data-lotes]")) == "en el contrato · 2 lotes"
    assert "posicion--en-el-contrato" in fierro.split(">", 1)[0]
    # Control: la que no está en el contrato cuenta sus lotes, sin resaltar.
    assert texto(elemento(molde, "[data-lotes]")) == "3 lotes"
    assert "posicion--en-el-contrato" not in molde.split(">", 1)[0]
