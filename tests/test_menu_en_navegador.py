"""La navegación completa se anuncia como navegación, en Chromium (fixture `navegador`). En el
celular es la hoja del menú, que abre el botón «Menú» de la barra de abajo: un `nav` que se llama
«Menú»; cerrada no se anuncia. En el escritorio es el riel, «Principal». Nunca las dos a la vez,
ni con el mismo nombre que la barra de abajo («Accesos»)."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.navegador import CELULAR, ESCRITORIO, abrir, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_la_hoja_del_menu_es_navegacion_con_nombre_en_el_celular_y_el_riel_en_el_escritorio(
    navegador,
):
    residente = crear_usuario("residente")
    asignar(residente, "residente", crear_obra())
    pagina = abrir(navegador, residente, reverse("inicio"), CELULAR)
    menu = pagina.get_by_role("navigation", name="Menú", exact=True)
    riel = pagina.get_by_role("navigation", name="Principal", exact=True)
    accesos = pagina.get_by_role("navigation", name="Accesos", exact=True)

    # En el celular, con la hoja cerrada: solo la barra de abajo.
    expect(accesos).to_be_visible()
    expect(menu).to_have_count(0)
    expect(riel).to_have_count(0)

    accesos.get_by_role("button", name="Menú").click()

    # La hoja abierta es la navegación «Menú», con la obra y sus módulos dentro.
    expect(menu).to_be_visible()
    expect(menu).to_have_id("menu")
    expect(menu.get_by_role("link", name="Bosques Arboleda")).to_be_visible()
    expect(riel).to_have_count(0)
    menu.get_by_role("button", name="Cerrar").click()
    expect(menu).to_have_count(0)

    # En el escritorio la navegación es el riel: ni la hoja ni la barra de abajo se anuncian.
    pagina.set_viewport_size({"width": ESCRITORIO, "height": 900})
    expect(riel).to_be_visible()
    expect(riel.get_by_role("link", name="Bosques Arboleda")).to_be_visible()
    expect(menu).to_have_count(0)
    expect(accesos).to_have_count(0)


def test_con_la_letra_agrandada_el_nombre_de_la_obra_no_se_encima_con_la_marca(navegador):
    """A 150 % de letra (24 px de base) en un celular, la marca conserva su ancho y es el nombre de
    la obra el que se corta."""
    residente = crear_usuario("residente")
    obra = crear_obra("Fraccionamiento Residencial Los Fresnos")
    asignar(residente, "residente", obra)
    pagina = abrir(navegador, residente, reverse("obras:obra", args=[obra.pk]), CELULAR)

    pagina.evaluate("document.documentElement.style.fontSize = '24px'")

    marca = pagina.locator("header.barra .marca").bounding_box()
    texto_de_la_marca = pagina.evaluate(
        """() => {
          const rango = document.createRange();
          rango.selectNodeContents(document.querySelector('header.barra .marca'));
          return rango.getBoundingClientRect().right;
        }"""
    )
    nombre = pagina.locator("[data-obra-de-la-barra]")
    assert texto_de_la_marca <= marca["x"] + marca["width"] + 0.5
    assert texto_de_la_marca <= nombre.bounding_box()["x"]
    assert se_desborda(nombre)  # control: el que se corta es el nombre, que sigue a la vista
