"""Con el cursor en un campo de número, ni la rueda del ratón ni las flechas cambian la cifra
(`static/js/rueda-y-flechas.js`, que `templates/base.html` carga en todas las páginas), en
Chromium (fixture `navegador`) y en «Capturar cotización»."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import bolsa
from compras.tests.utiles import arboleda
from tests.navegador import ALTO_DEL_PISO, LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def pagina(navegador):
    """«Capturar cotización» con seis artículos de la bolsa: más alta que la ventana."""
    g = arboleda()
    for n in range(6):
        bolsa.pedir(g.residente, g.obra, f"Guantes de carnaza {n}", "par", D("12"))
    ruta = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    return abrir(navegador, g.compras, ruta, LAPTOP, ALTO_DEL_PISO)


def _precio(pagina, n: int):
    return pagina.locator("[data-renglon] input[type=number]").nth(n)


def test_la_rueda_recorre_la_pagina_y_deja_el_precio_como_se_escribio(pagina):
    precio = _precio(pagina, 0)
    precio.click()
    pagina.keyboard.type("23150")
    antes = pagina.evaluate("scrollY")

    precio.hover()
    pagina.mouse.wheel(0, 100)
    pagina.wait_for_function("y => scrollY > y", arg=antes)

    expect(precio).to_have_value("23150")
    expect(precio).not_to_be_focused()


def test_con_la_rueda_fuera_del_campo_el_cursor_sigue_en_el(pagina):
    precio = _precio(pagina, 0)
    precio.click()
    pagina.keyboard.type("23150")
    antes = pagina.evaluate("scrollY")

    pagina.get_by_role("heading", level=1).hover()
    pagina.mouse.wheel(0, 100)
    pagina.wait_for_function("y => scrollY !== y", arg=antes)

    expect(precio).to_be_focused()
    expect(precio).to_have_value("23150")


def test_las_flechas_no_cambian_el_precio_y_escribir_si(pagina):
    precio = _precio(pagina, 0)
    precio.click()
    pagina.keyboard.type("23150")

    for tecla in ("ArrowDown", "ArrowDown", "ArrowUp"):
        pagina.keyboard.press(tecla)
    expect(precio).to_have_value("23150")

    pagina.keyboard.press("End")
    pagina.keyboard.type(".5")
    expect(precio).to_have_value("23150.5")
