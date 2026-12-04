"""«Ver en» de Existencias en Chromium (fixture `navegador`, spec #654, ticket #662): elegir
una unidad muestra la existencia en ella sin pulsar «Ver», que no se ve en ningún renglón; la
página regresa al renglón del selector y los demás siguen en lo suyo. Dar de alta una unidad en
«Otra unidad…» deja el renglón en ella sin pulsar nada. Sin JavaScript, el «Ver» de cada renglón
se ve y muestra la existencia como hoy.

Los datos son los de `test_ver_en_al_elegir.py`: el cemento con 2.5 ton y el saco de 0.05 ton; la
arena con 12 m³ y el camión de 6 m³."""

import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from almacen.tests.test_ver_en_al_elegir import existencias
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, elegir, sin_javascript

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def d():
    return existencias()


def _selector(insumo) -> str:
    return f"[data-existencia='{insumo.pk}'] select"


def _cantidades(pagina, insumo):
    return pagina.locator(f"[data-existencia='{insumo.pk}'] [data-cantidades]")


def _en_el_renglon(pagina, insumo) -> None:
    """La página quedó en el renglón del insumo: es el destino de la dirección."""
    assert urlsplit(pagina.url).fragment == f"insumo-{insumo.pk}"
    expect(pagina.locator(":target")).to_have_attribute("data-existencia", str(insumo.pk))


def _ver(pagina):
    # El rol no ve los ocultos: se buscan por su texto, que sigue en la página.
    return pagina.locator("[data-existencia] button", has_text=re.compile(r"^Ver$"))


def test_elegir_en_ver_en_muestra_la_existencia_en_ella_y_deja_la_pagina_en_su_renglon(
    navegador, d
):
    pagina = abrir(navegador, d.almacenista, d.url, ESCRITORIO)
    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton")

    elegir(pagina, _selector(d.cemento), valor=str(d.saco.pk))
    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton · 50 saco")
    _en_el_renglon(pagina, d.cemento)

    elegir(pagina, _selector(d.arena), valor=str(d.camion.pk))
    expect(_cantidades(pagina, d.arena)).to_have_text("12 m³ · 2 camión")
    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton · 50 saco")
    _en_el_renglon(pagina, d.arena)

    # De regreso a la de Opus: el cemento solo en ella, la arena sigue en camión.
    elegir(pagina, _selector(d.cemento), valor="")
    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton")
    expect(_cantidades(pagina, d.arena)).to_have_text("12 m³ · 2 camión")
    _en_el_renglon(pagina, d.cemento)


def test_con_javascript_ningun_ver_se_ve(navegador, d):
    pagina = abrir(navegador, d.almacenista, d.url, ESCRITORIO)

    assert _ver(pagina).count() == 2
    assert [_ver(pagina).nth(i).is_hidden() for i in range(2)] == [True, True]
    # Control: los selectores sí se ven.
    assert pagina.locator(_selector(d.cemento)).is_visible()
    assert pagina.locator(_selector(d.arena)).is_visible()


def test_dar_de_alta_otra_unidad_deja_el_renglon_en_ella_sin_pulsar_nada(navegador, d):
    pagina = abrir(navegador, d.almacenista, d.url, ESCRITORIO)
    pagina.locator(f"[data-existencia='{d.cemento.pk}'] [data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("tarima")
    ventana.locator("[data-ventana-factor]").fill("1.25")

    with pagina.expect_navigation(timeout=ESPERA):
        ventana.locator("[data-ventana-agregar]").click()

    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton · 2 tarima")
    _en_el_renglon(pagina, d.cemento)
    # Control: la arena sigue en su unidad de Opus.
    expect(_cantidades(pagina, d.arena)).to_have_text("12 m³")


def test_sin_javascript_el_ver_de_cada_renglon_se_ve_y_muestra_lo_elegido(navegador, d):
    """Lo que la prueba por HTTP no ve: que ni el CSS ni un contenedor oculto los esconden."""
    pagina = sin_javascript(abrir(navegador, d.almacenista, d.url, ESCRITORIO))
    assert [_ver(pagina).nth(i).is_visible() for i in range(2)] == [True, True]

    pagina.locator(_selector(d.cemento)).select_option(value=str(d.saco.pk))
    # Sin el script, elegir no recarga.
    pagina.wait_for_timeout(500)
    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton")
    ver = pagina.locator(f"[data-existencia='{d.cemento.pk}']").get_by_role(
        "button", name="Ver", exact=True
    )
    with pagina.expect_navigation(timeout=ESPERA):
        ver.click()

    expect(_cantidades(pagina, d.cemento)).to_have_text("2.5 ton · 50 saco")
    expect(_cantidades(pagina, d.arena)).to_have_text("12 m³")
    assert urlsplit(pagina.url).fragment == f"insumo-{d.cemento.pk}"
