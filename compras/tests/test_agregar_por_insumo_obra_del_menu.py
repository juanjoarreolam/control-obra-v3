"""Los tres pasos de «Agregar por insumo» dicen en el menú y la barra la obra de su requisición
(spec #688, 688D), aunque la última obra abierta en la sesión sea otra: también cuando un paso se
pinta de nuevo, y las ligas del menú son las de esa obra.

Caso base: el borrador del residente es de Bosques Arboleda y el mismo residente lo es también de
Real de Minas; antes de cada paso abre la casa de Real de Minas."""

import re
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def real_de_minas(g):
    obra = crear_obra("Real de Minas")
    asignar(g.residente, "residente", obra)
    return obra


def obra_del_menu(html: str) -> str:
    return elemento(elemento(html, "#menu"), "[data-obra-del-menu]")


def obra_de_la_barra(html: str) -> str:
    return elemento(html, "[data-obra-de-la-barra]")


def _dice(html: str, obra: str, otra: str | None = "Real de Minas") -> None:
    for lugar in (obra_del_menu(html), obra_de_la_barra(html)):
        assert obra in lugar
        if otra:
            assert otra not in lugar


def _a_requisiciones(html: str, obra) -> bool:
    return f'href="{reverse("compras:requisiciones", args=[obra.pk])}"' in elemento(html, "#menu")


def _url(borrador) -> str:
    return reverse("compras:agregar_por_insumo", args=[borrador.pk])


def _abre_la_casa(client, obra) -> str:
    respuesta = client.get(reverse("obras:obra", args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _lotes(g):
    return [g.muros(n).lote for n in (1, 2, 3)]


def _a_las_cantidades(g):
    return {
        "insumo": [g.insumo("MAT-CEM").pk],
        "lote": [lote.pk for lote in _lotes(g)],
        "cantidades": "1",
    }


@pytest.fixture
def borrador(client, g, real_de_minas):
    client.force_login(g.residente)
    return requisiciones.crear(g.residente, g.obra)


def test_la_casa_de_real_de_minas_dice_real_de_minas(client, g, real_de_minas, borrador):
    html = _abre_la_casa(client, real_de_minas)

    _dice(html, "Real de Minas", otra="Bosques Arboleda")


def test_el_paso_1_dice_bosques_arboleda(client, g, real_de_minas, borrador):
    _abre_la_casa(client, real_de_minas)

    respuesta = client.get(_url(borrador))

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Qué insumos?"
    _dice(respuesta.text, "Bosques Arboleda")


def test_el_paso_2_con_el_cemento_dice_bosques_arboleda(client, g, real_de_minas, borrador):
    _abre_la_casa(client, real_de_minas)

    respuesta = client.get(_url(borrador), {"insumo": [g.insumo("MAT-CEM").pk], "lotes": "1"})

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    _dice(respuesta.text, "Bosques Arboleda")


def test_el_paso_3_con_el_cemento_y_los_tres_lotes_dice_bosques_arboleda(
    client, g, real_de_minas, borrador
):
    _abre_la_casa(client, real_de_minas)

    respuesta = client.get(_url(borrador), _a_las_cantidades(g))

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "Las cantidades"
    _dice(respuesta.text, "Bosques Arboleda")


# Un paso que se pinta de nuevo.


def test_las_cantidades_sin_ninguna_cantidad_dicen_bosques_arboleda(
    client, g, real_de_minas, borrador
):
    url = f"{_url(borrador)}?{urlencode(_a_las_cantidades(g), doseq=True)}"
    abierto = client.get(url).text
    campos = re.findall(r'name="(q-\d+-\d+)"', elemento(abierto, "[data-captura-por-insumo]"))
    assert campos  # control: el paso trae celdas que mandar vacías
    _abre_la_casa(client, real_de_minas)

    respuesta = client.post(url, {campo: "" for campo in campos})

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        "Escribe la cantidad de al menos un insumo."
    )
    _dice(respuesta.text, "Bosques Arboleda")
    assert not borrador.renglones.exists()


def test_continuar_del_paso_2_sin_lotes_dice_bosques_arboleda(client, g, real_de_minas, borrador):
    _abre_la_casa(client, real_de_minas)

    respuesta = client.get(_url(borrador), {"insumo": [g.insumo("MAT-CEM").pk], "cantidades": "1"})

    assert texto(elemento(respuesta.text, "[data-mensajes]")) == "Marca al menos un lote."
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    _dice(respuesta.text, "Bosques Arboleda")


def test_continuar_del_paso_1_sin_insumos_dice_bosques_arboleda(client, g, real_de_minas, borrador):
    _abre_la_casa(client, real_de_minas)

    respuesta = client.get(_url(borrador), {"lotes": "1"})

    assert texto(elemento(respuesta.text, "[data-mensajes]")) == "Marca al menos un insumo."
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Qué insumos?"
    _dice(respuesta.text, "Bosques Arboleda")


# Las ligas del menú.


def test_requisiciones_del_menu_del_paso_1_lleva_a_las_de_bosques_arboleda(
    client, g, real_de_minas, borrador
):
    _abre_la_casa(client, real_de_minas)

    html = client.get(_url(borrador)).text

    assert _a_requisiciones(html, g.obra)
    assert not _a_requisiciones(html, real_de_minas)


def test_requisiciones_del_menu_del_paso_3_lleva_a_las_de_bosques_arboleda(
    client, g, real_de_minas, borrador
):
    _abre_la_casa(client, real_de_minas)

    html = client.get(_url(borrador), _a_las_cantidades(g)).text

    assert _a_requisiciones(html, g.obra)
    assert not _a_requisiciones(html, real_de_minas)


def test_con_una_sola_obra_el_paso_1_dice_bosques_arboleda_y_sus_requisiciones(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_url(borrador)).text

    _dice(html, "Bosques Arboleda", otra=None)
    assert _a_requisiciones(html, g.obra)
