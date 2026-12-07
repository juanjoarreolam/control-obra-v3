"""Cuántas veces la hoja de avance de un lote y Avance › partida arman el árbol del presupuesto y
leen todas sus partidas vigentes (`tests/consultas.py`), al abrir y al guardar una captura (spec
#581, ticket #582), para que nadie las suba sin darse cuenta.

La hoja lee solo las partidas de su lote (#585). Desde #602 los pesos del % físico
(`avance.porcentajes`) son solo los de las partidas del lote: abrir ya no arma el árbol. Desde
#605 la hoja, la captura y Avance › partida preguntan cada una qué partidas están pendientes
(`vigente.pendientes`, que lee lo que deciden las suyas): ninguna lee todas.

En la obra sintética (`compras.tests.utiles.arboleda`) el presupuesto tiene seis partidas, dos
por lote: leer las de un lote no es leerlas todas."""

import pytest
from django.urls import reverse

from avance import capturas
from avance.tests.rejilla import en_porcentaje
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url_del_lote(partida) -> str:
    return reverse("avance:lote", args=[partida.presupuesto_id, partida.lote_id])


def test_abrir_la_hoja_de_un_lote_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, g, archivos_en_memoria
):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.get(_url_del_lote(muros))

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    # Los mismos renglones que antes, en el orden del presupuesto y con su paso.
    renglones = elementos(respuesta.text, "[data-renglon]")
    assert [texto(elemento(r, "[data-nombre]")) for r in renglones] == ["Cimentación", "Muros"]
    assert [texto(elemento(r, "[data-paso]")) for r in renglones] == ["0 %", "25 %"]
    assert muros.lote.nombre == cimentacion.lote.nombre == "Entrega de Edificio 1"


def _captura_de_muros(g, archivos_en_memoria, **cambios) -> dict:
    """Muros del Edificio 1 al 50 % desde la hoja de su lote, con foto y maistro."""
    datos = en_porcentaje(
        [g.muros(1)],
        50,
        foto=[foto_de_avance(archivos_en_memoria, g.obra)],
        maistro=el_maistro(g.obra).pk,
    )
    return datos | cambios


def _captura_en_la_partida(g, archivos_en_memoria) -> dict:
    """Al 50 % desde Avance › partida, con foto y maistro."""
    return {
        "paso": "50",
        "foto": [foto_de_avance(archivos_en_memoria, g.obra)],
        "maistro": el_maistro(g.obra).pk,
    }


def test_guardar_una_captura_desde_la_hoja_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, g, archivos_en_memoria
):
    """Solo la petición que guarda, sin la hoja a la que vuelve."""
    muros = g.muros(1)
    client.force_login(g.residente)
    url = _url_del_lote(muros)
    datos = _captura_de_muros(g, archivos_en_memoria)

    with anotar_consultas() as consultas:
        respuesta = client.post(url, datos)

    assert respuesta.status_code == 302
    assert respuesta.url == url
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert capturas.pasos([muros])[(muros.pk, muros.lote_id)] == 50
    # Control: la otra partida del lote no se tocó.
    cimentacion = g.cimentacion(1)
    assert capturas.pasos([cimentacion])[(cimentacion.pk, cimentacion.lote_id)] == 0


def test_la_captura_rechazada_por_falta_de_foto_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, g, archivos_en_memoria
):
    """La que se rechaza vuelve a pintar la hoja, con su % físico: cuenta lo mismo que abrirla."""
    muros = g.muros(1)
    client.force_login(g.residente)
    datos = _captura_de_muros(g, archivos_en_memoria, foto=[])

    with anotar_consultas() as consultas:
        respuesta = client.post(_url_del_lote(muros), datos)

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "Subir el avance pide al menos una foto (hasta 5) de cómo quedó."
    )
    assert capturas.pasos([muros])[(muros.pk, muros.lote_id)] == 0


# Avance › partida


def test_abrir_la_partida_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, g, archivos_en_memoria
):
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)
    url = reverse("avance:partida", args=[muros.pk])

    with anotar_consultas() as consultas:
        respuesta = client.get(url)

    assert respuesta.status_code == 200
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    # Lo mismo que antes: su paso de hoy y la captura, que se puede.
    assert texto(elemento(respuesta.text, "[data-paso-de-hoy]")) == "75 % avance de hoy"
    assert elemento(respuesta.text, "[data-captura-de-avance]")


def test_guardar_desde_la_partida_no_arma_el_arbol_ni_lee_todas_las_partidas(
    client, g, archivos_en_memoria
):
    """Solo la petición que guarda, sin la partida a la que vuelve."""
    muros = g.muros(3)
    client.force_login(g.residente)
    url = reverse("avance:partida", args=[muros.pk])
    datos = _captura_en_la_partida(g, archivos_en_memoria)

    with anotar_consultas() as consultas:
        respuesta = client.post(url, datos)

    assert respuesta.status_code == 302
    assert respuesta.url == url
    assert contar(consultas) == Conteo(arboles=0, lecturas=0)
    assert capturas.pasos([muros])[(muros.pk, muros.lote_id)] == 50
    # Control: la de otro lote en la misma posición no se tocó.
    otra = g.muros(2)
    assert capturas.pasos([otra])[(otra.pk, otra.lote_id)] == 0
