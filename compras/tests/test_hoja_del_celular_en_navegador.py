"""La barra desplegada en el celular, en Chromium (fixture `navegador`, ticket #158): por debajo
de 64rem es una hoja que va desde abajo de la barra de arriba hasta la navegación inferior, con
cada par apilado a todo el ancho (la línea, cómo se emparejan y el concepto) y sin nada que se
recorra de lado. Plegada, sigue en dos renglones: el resumen por veredicto sale al desplegarla; en
la laptop, sale ya plegada. Los datos son los comunes de la spec #150
(`compras.tests.ligar_en_facturas`): Tomás, con el PE-412 elegido."""

from itertools import pairwise

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import CELULAR, LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ALTO = 844  # el del celular del caso: 390 × 844


def _ruta(e) -> str:
    return (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )


def _marca_bv2001(pagina, e) -> None:
    pagina.locator(f"[data-candidata='{e['BV-2001'].pk}'] [data-casilla]").check()
    expect(pagina.locator("[data-barra]")).to_be_visible()


def test_en_el_celular_la_hoja_va_desde_arriba_hasta_la_navegacion_inferior(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), CELULAR, ALTO)
    _marca_bv2001(pagina, e)
    barra = pagina.locator("[data-barra]")

    barra.locator("[data-ver-comparacion]").click()

    pares = barra.locator("[data-pares]")
    expect(pares).to_be_visible()
    arriba = pagina.locator("header.barra").bounding_box()
    navinf = pagina.get_by_role("navigation", name="Accesos", exact=True).bounding_box()
    hoja, caja = pares.bounding_box(), barra.bounding_box()
    # Desde abajo de la barra de arriba (a medio rem)...
    assert hoja["y"] == pytest.approx(arriba["y"] + arriba["height"] + 8, abs=2)
    # ...hasta la barra, que sigue sobre la navegación inferior (a medio rem).
    assert hoja["y"] + hoja["height"] == pytest.approx(caja["y"], abs=2)
    assert caja["y"] + caja["height"] == pytest.approx(navinf["y"] - 8, abs=2)
    # Control: es más que el 70 % del alto que mide en la laptop.
    assert caja["y"] + caja["height"] - hoja["y"] > ALTO * 0.7


def test_en_la_hoja_el_par_de_la_linea_1_se_apila_a_todo_el_ancho(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), CELULAR, ALTO)
    _marca_bv2001(pagina, e)
    pagina.locator("[data-barra] [data-ver-comparacion]").click()
    par = pagina.locator("[data-barra] [data-linea-de-la-barra='1'] [data-par='BV-2001']")
    expect(par).to_be_visible()

    caja = par.bounding_box()
    columnas = [
        par.locator(f":scope > .{clase}").bounding_box()
        for clase in ("par__linea", "par__medio", "par__concepto")
    ]
    # La línea, luego cómo se emparejan y al final el concepto, uno debajo de otro...
    for de_arriba, de_abajo in pairwise(columnas):
        assert de_abajo["y"] >= de_arriba["y"] + de_arriba["height"] - 1
    # ...cada uno a todo el ancho del par.
    for columna in columnas:
        assert columna["x"] == pytest.approx(caja["x"], abs=1)
        assert columna["width"] == pytest.approx(caja["width"], abs=1)
    # Control: lo que dicen es lo de la línea 1 y lo del tubo de BV-2001.
    expect(par.locator(".par__linea")).to_contain_text('1. Tubo PVC 4" sanitario')
    expect(par.locator(".par__concepto")).to_contain_text("TUBO PVC 4 SANITARIO")


def test_en_la_hoja_nada_se_recorre_de_lado(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), CELULAR, ALTO)
    _marca_bv2001(pagina, e)
    pagina.locator("[data-barra] [data-ver-comparacion]").click()
    pares = pagina.locator("[data-barra] [data-pares]")
    expect(pares).to_be_visible()
    pares.locator("[data-ver-las-que-no-vienen]").click()

    de_lado = pares.evaluate(
        """hoja => [hoja, ...hoja.querySelectorAll('*')]
            .filter(e => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0)
            .map(e => e.outerHTML.slice(0, 80))"""
    )
    assert de_lado == []
    assert pagina.evaluate("document.documentElement.scrollWidth") <= CELULAR
    # Control: la hoja sí tiene qué recorrer, hacia abajo.
    assert pares.evaluate("e => e.scrollHeight > 0 && e.clientWidth > 0")


def test_en_el_celular_el_resumen_sale_al_desplegar_y_en_la_laptop_ya_plegada(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), CELULAR, ALTO)
    _marca_bv2001(pagina, e)
    resumen = pagina.locator("[data-barra] [data-resumen]")
    expect(resumen).to_be_hidden()

    pagina.locator("[data-barra] [data-ver-comparacion]").click()

    expect(resumen).to_be_visible()
    expect(resumen).to_have_text("2 conceptos: 1 coincide en todo · 1 con diferencias")

    laptop = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    _marca_bv2001(laptop, e)
    expect(laptop.locator("[data-barra] [data-resumen]")).to_have_text(
        "2 conceptos: 1 coincide en todo · 1 con diferencias"
    )
