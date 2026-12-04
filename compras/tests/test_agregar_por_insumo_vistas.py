"""«Por agrupador | Cada partida» en el paso de cantidades de «Agregar por insumo» (#644), como en
la requisición sin enviar: «Cada partida», sin nada en la dirección, muestra las celdas; «Por
agrupador» (`vista=agrupador`) suma lo que les falta por agrupador, en «Todos los lotes» o en el
lote elegido, y ahí no se captura. Con JavaScript la vista cambia en la página
(`test_agregar_por_insumo_ayudas_en_navegador.py`).

La obra de `test_requisicion_por_agrupador.py`: «MURO N1» trae dos partidas, «Malla» y
«Concreto», de 4 bulto de cemento por lote cada una; «Cimentación» es su propio agrupador, con
61.20204 bulto por lote. El borrador ya lleva 1 bulto en «Concreto» del Edificio 2, para que las
dos partidas del agrupador no sumen lo mismo."""

import re
from decimal import Decimal as D
from urllib.parse import parse_qs

import pytest
from django.urls import reverse

from compras import requisiciones
from compras.tests.test_requisicion_por_agrupador import Obra
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def o():
    return Obra()


@pytest.fixture
def cemento(o):
    return o.g.insumo("MAT-CEM")


@pytest.fixture
def borrador(o, cemento):
    borrador = requisiciones.crear(o.g.residente, o.g.obra)
    requisiciones.agregar(borrador, [o.partida("MURO N1 › Concreto", 2)], cemento, D("1"))
    return borrador


def _lote(o, edificio: int):
    return o.partida("Cimentación", edificio).lote


def _pantalla(client, o, borrador, cemento, **mas) -> str:
    client.force_login(o.g.residente)
    consulta = {
        "insumo": [cemento.pk],
        "lote": [_lote(o, n).pk for n in (1, 2, 3)],
        "cantidades": "1",
        **mas,
    }
    respuesta = client.get(reverse("compras:agregar_por_insumo", args=[borrador.pk]), consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _escondido(html: str) -> bool:
    return re.match(r"<[^>]*\bhidden\b", html) is not None


def _agrupadores(html: str, cemento, de: str) -> list[str]:
    seccion = elemento(html, f"[data-de-insumo={cemento.pk}]")
    tbody = elemento(seccion, f"[data-agrupadores-de={de}]")
    return [texto(fila) for fila in elementos(tbody, "[data-agrupador]")]


def _vista_elegida(html: str) -> str:
    vistas = elemento(html, "[data-vistas]")
    (elegida,) = re.findall(r'data-vista="(\w+)" aria-current="page"', vistas)
    return elegida


def test_sin_nada_en_la_direccion_es_cada_partida_y_los_agrupadores_no_se_ven(
    client, o, borrador, cemento
):
    html = _pantalla(client, o, borrador, cemento)

    assert _vista_elegida(html) == "partida"
    seccion = elemento(html, f"[data-de-insumo={cemento.pk}]")
    assert not _escondido(elemento(seccion, "[data-si-lote=todos]"))
    assert _escondido(elemento(seccion, "[data-agrupadores-de=todos]"))


def test_por_agrupador_suma_lo_que_falta_por_agrupador_en_todos_los_lotes(
    client, o, borrador, cemento
):
    html = _pantalla(client, o, borrador, cemento, vista="agrupador")

    assert _vista_elegida(html) == "agrupador"
    seccion = elemento(html, f"[data-de-insumo={cemento.pk}]")
    assert _escondido(elemento(seccion, "[data-si-lote=todos]"))
    assert not _escondido(elemento(seccion, "[data-agrupadores-de=todos]"))
    assert _agrupadores(html, cemento, "todos") == [
        "Cimentación · 1 partida faltan 183.6061 bulto",
        "MURO N1 · 2 partidas faltan 23 bulto",
    ]


def test_por_agrupador_en_un_lote_suma_sus_celdas_y_las_celdas_siguen_en_el_formulario(
    client, o, borrador, cemento
):
    lote = _lote(o, 2)

    html = _pantalla(client, o, borrador, cemento, vista="agrupador", ver=cemento.pk, en=lote.pk)

    seccion = elemento(html, f"[data-de-insumo={cemento.pk}]")
    assert not _escondido(elemento(seccion, f"[data-agrupadores-de={lote.pk}]"))
    assert _escondido(elemento(seccion, f"[data-si-lote={lote.pk}]"))
    assert _agrupadores(html, cemento, str(lote.pk)) == [
        "Cimentación · 1 partida faltan 61.202 bulto",
        "MURO N1 · 2 partidas faltan 7 bulto",
    ]
    # Escondidas, sus celdas siguen en el formulario.
    malla = o.partida("MURO N1 › Malla", 2)
    assert f'name="q-{cemento.pk}-{malla.pk}"' in elemento(seccion, f"[data-si-lote={lote.pk}]")


def test_las_ligas_de_lotes_e_insumos_conservan_la_vista_y_la_otra_vista_la_quita(
    client, o, borrador, cemento
):
    lote = _lote(o, 2)

    html = _pantalla(client, o, borrador, cemento, vista="agrupador", ver=cemento.pk, en=lote.pk)

    seccion = elemento(html, f"[data-de-insumo={cemento.pk}]")
    liga = re.search(r'href="\?([^"]*)"', elemento(seccion, f"[data-lote={lote.pk}]"))[1]
    assert parse_qs(liga.replace("&amp;", "&"))["vista"] == ["agrupador"]
    vistas = elemento(html, "[data-vistas]")
    a_cada_partida = re.search(r'href="\?([^"]*)" data-vista="partida"', vistas)[1]
    consulta = parse_qs(a_cada_partida.replace("&amp;", "&"))
    assert "vista" not in consulta
    # Con el insumo y el lote que se ven.
    assert (consulta["ver"], consulta["en"]) == ([str(cemento.pk)], [str(lote.pk)])
    a_agrupador = re.search(r'href="\?([^"]*)" data-vista="agrupador"', vistas)[1]
    assert parse_qs(a_agrupador.replace("&amp;", "&"))["vista"] == ["agrupador"]
