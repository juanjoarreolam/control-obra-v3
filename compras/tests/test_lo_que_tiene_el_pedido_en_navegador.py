"""«Lo que tiene el pedido» en Chromium (fixture `navegador`, ticket #154 de la spec #150): desde
64rem va abierto a un lado de las facturas por ligar y se queda a la vista al recorrerlas; por
debajo, en el celular, va plegado arriba de ellas y al tocarlo salen sus líneas. Los datos son los
comunes de la spec (`compras.tests.ligar_en_facturas`): Tomás, en la pestaña de Constructora
Encinal, con el PE-412 elegido, de 10 líneas y doce facturas por ligar."""

import pytest
from django.urls import reverse

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _pestana(navegador, ancho: int):
    e = encinal()
    ruta = (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )
    pagina = abrir(navegador, e.tomas, ruta, ancho)
    return (
        e,
        pagina,
        pagina.locator("[data-lo-que-tiene]"),
        pagina.locator("[data-facturas-por-ligar]"),
    )


def _visibles(localizador) -> int:
    return sum(1 for uno in localizador.all() if uno.is_visible())


def test_en_la_laptop_va_a_un_lado_de_las_facturas_y_sigue_a_la_vista_al_bajar(navegador):
    e, pagina, lo_que_tiene, por_ligar = _pestana(navegador, LAPTOP)
    caja, de_las_facturas = lo_que_tiene.bounding_box(), por_ligar.bounding_box()

    assert caja["x"] + caja["width"] <= de_las_facturas["x"]
    assert abs(caja["y"] - de_las_facturas["y"]) < 1
    assert _visibles(lo_que_tiene.locator("[data-linea]")) > 0

    pagina.locator(f"[data-candidata='{e['BV-2014'].pk}']").scroll_into_view_if_needed()
    alto = pagina.viewport_size["height"]
    caja = lo_que_tiene.bounding_box()

    # El control: sí se bajó, y el encabezado del pedido ya no se ve.
    assert pagina.evaluate("window.scrollY") > 0
    encabezado = pagina.locator("[data-pedido-elegido] [data-encabezado]").bounding_box()
    assert encabezado["y"] + encabezado["height"] <= 0
    assert 0 <= caja["y"] < alto
    assert lo_que_tiene.locator("[data-rotulo]").is_visible()
    assert ancho_de_la_pagina(pagina) == LAPTOP


def test_en_la_laptop_su_rotulo_no_lo_pliega(navegador):
    _, _, lo_que_tiene, _ = _pestana(navegador, LAPTOP)

    lo_que_tiene.locator("[data-rotulo]").click()

    assert lo_que_tiene.evaluate("e => e.open")
    assert _visibles(lo_que_tiene.locator("[data-linea]")) == 10


def test_en_la_laptop_sin_javascript_tambien_salen_sus_10_lineas(navegador):
    e = encinal()
    ruta = (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )
    pagina = abrir(navegador, e.tomas, ruta, LAPTOP, javascript=False)
    lo_que_tiene = pagina.locator("[data-lo-que-tiene]")

    assert _visibles(lo_que_tiene.locator("[data-linea]")) == 10
    # Sin la flecha de plegar: en la laptop no se pliega.
    flecha = lo_que_tiene.locator("[data-rotulo]").evaluate(
        "r => getComputedStyle(r, '::before').content"
    )
    assert flecha == "none"
    # Control: sí va a un lado de las facturas, y sin JavaScript sigue cerrado: lo abre el CSS.
    caja = lo_que_tiene.bounding_box()
    assert (
        caja["x"] + caja["width"] <= pagina.locator("[data-facturas-por-ligar]").bounding_box()["x"]
    )
    assert not lo_que_tiene.evaluate("e => e.open")


def test_en_el_celular_va_plegado_arriba_de_las_facturas_y_al_tocarlo_salen_las_10_lineas(
    navegador,
):
    _, pagina, lo_que_tiene, por_ligar = _pestana(navegador, CELULAR)
    rotulo = lo_que_tiene.locator("[data-rotulo]")
    caja, de_las_facturas = lo_que_tiene.bounding_box(), por_ligar.bounding_box()

    assert rotulo.inner_text() == "Lo que tiene el pedido (10 líneas)"
    assert caja["y"] + caja["height"] <= de_las_facturas["y"]
    assert _visibles(lo_que_tiene.locator("[data-linea]")) == 0

    rotulo.click()

    assert _visibles(lo_que_tiene.locator("[data-linea]")) == 10
    assert ancho_de_la_pagina(pagina) == CELULAR
