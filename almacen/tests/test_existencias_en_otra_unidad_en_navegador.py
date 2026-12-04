"""La ventana «Otra unidad…» en las existencias, en Chromium (fixture `navegador`): dar de alta
una unidad la deja elegida en «Ver en» del renglón desde el que se dio de alta, sin tocar lo
elegido en los demás, y la página se recarga sola con cada renglón en la suya (elegir en «Ver en»
basta, spec #654: `test_ver_en_al_elegir_en_navegador.py`).

La arena MAT-ARE tiene 1.5 m3 y ninguna unidad de compra: en PZA de 0.00672 m3 son
223.2142857142|857…, que se ven como 223.2143."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import salidas, unidades
from almacen.tests.test_salidas import obra_con_almacen
from tests.recargar_al_elegir import ESPERA, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return obra_con_almacen()


def test_dar_de_alta_en_un_renglon_no_cambia_lo_elegido_en_los_demas(navegador, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), unidad=kilo, recibe="Don Chuy")
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:existencias", args=[g.obra.pk]))
    del_cemento = pagina.locator(f"[data-existencia='{cemento.pk}']")
    de_la_arena = pagina.locator(f"[data-existencia='{arena.pk}']")
    expect(del_cemento.locator("[data-cantidades]")).to_have_text("9.92 bulto · 496 kilo")
    # El cemento se elige en la de Opus: la página se recarga con él ahí.
    elegir(pagina, f"[data-existencia='{cemento.pk}'] select", valor="")
    expect(del_cemento.locator("[data-cantidades]")).to_have_text("9.92 bulto")

    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    # Sin pulsar «Ver»: dar de alta recarga la página con la arena en la nueva.
    with pagina.expect_navigation(timeout=ESPERA):
        ventana.locator("[data-ventana-agregar]").click()

    (pza,) = unidades.de(arena)
    expect(del_cemento.locator(f"option[value='{pza.pk}']")).to_have_count(0)
    expect(de_la_arena.locator("[data-cantidades]")).to_have_text("1.5 m3 · 223.2143 PZA")
    expect(del_cemento.locator("[data-cantidades]")).to_have_text("9.92 bulto")
    expect(de_la_arena.locator("select")).to_have_value(str(pza.pk))
    expect(del_cemento.locator("select")).to_have_value("")
