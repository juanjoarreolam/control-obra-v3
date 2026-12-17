"""Marcar varias facturas en «Ligar facturas al pedido», en Chromium (fixture `navegador`, ticket
#136): al marcar o desmarcar, htmx pide la suma de lo marcado y el botón sin volver a pedir la
página, y mientras espera, el botón lleva la regla de «petición en curso»; sin JavaScript,
«Comparar las marcadas» repinta la pantalla con la selección en la dirección. Ni esa dirección ni
las peticiones de las casillas llevan más que la selección: los tokens del formulario no viajan en
una dirección. Los datos son los del ticket (`compras.tests.marcar_varias`). Ligar lo marcado está
en `test_ligar_las_marcadas_en_navegador.py`."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.marcar_varias import encinal
from cuentas.tests.montos import MENOS
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_PARCIAL = re.compile(r"/facturas/marcadas/")
_ESTILO = "b => [getComputedStyle(b).opacity, getComputedStyle(b).cursor]"


def _ruta(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


def _abrir_el_grupo(pagina) -> None:
    """Sin conceptos de la factura, BV-1310 y BV-1311 no se parecen a ninguna línea: van en el grupo
    «No se parecen a ninguna línea», que sale plegado (#142). Se abre para marcarlas."""
    pagina.locator("[data-no-se-parecen] [data-cuantas]").click()


def test_al_marcar_y_desmarcar_la_suma_y_el_boton_llegan_sin_recargar_la_pagina(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP)
    _abrir_el_grupo(pagina)
    falta = pagina.locator("[data-suma] [data-renglon=falta]")
    egresos = pagina.locator("[data-suma] [data-renglon=egresos]")
    boton = pagina.locator("[data-ligar-marcadas]")
    filas = pagina.locator("[data-candidatas] [data-fila]")
    al_abrir = filas.all_inner_texts()
    # Si la página se volviera a pedir, se perdería la marca y saldría otra petición de documento.
    pagina.evaluate("window.sinRecargar = true")
    documentos = []
    pagina.on("request", lambda r: documentos.append(r.url) if r.resource_type == "document" else 0)

    _casilla(pagina, bv1310).check()
    expect(falta).to_have_text("falta por facturar $8,400.00")
    expect(boton).to_have_text("Ligar 1 factura")

    _casilla(pagina, bv1311).check()
    expect(falta).to_have_text("falta por facturar $1,160.00")
    expect(egresos).to_have_text(f"con el egreso NC-9 de {MENOS}$1,160.00")
    expect(boton).to_have_text("Ligar 2 facturas")
    # Las filas, con sus leyendas y su orden, son las de al abrir: la respuesta no las trae.
    assert filas.all_inner_texts() == al_abrir
    for factura, leyenda in ((bv1310, "$8,400.00"), (bv1311, "$11,600.00")):
        fila = pagina.locator(f"[data-candidata='{factura.pk}'] [data-fila]")
        expect(fila.locator("[data-ajuste]")).to_have_text(f"parcial: faltarían {leyenda}")
        # NC-9 no resta en la fila de ninguna sola (la fila solo dice que le falta la otra).
        expect(fila.locator("[data-egresos-con-esta]")).to_have_count(0)

    _casilla(pagina, bv1311).uncheck()
    expect(falta).to_have_text("falta por facturar $8,400.00")
    expect(egresos).to_have_count(0)

    assert pagina.evaluate("window.sinRecargar") is True
    assert documentos == []
    # La selección queda en la dirección, para volver a ella.
    assert parse_qs(urlsplit(pagina.url).query) == {"marcada": [str(bv1310.pk)]}


def test_las_peticiones_de_las_casillas_solo_llevan_la_seleccion(navegador):
    """El formulario de las casillas lleva el token contra la falsificación, el del registro del
    doble envío y la huella de las cifras: ninguno viaja en la dirección de la petición parcial."""
    c = encinal()
    bv1310, bv1311, bv1315 = c.f("BV-1310", "BV-1311", "BV-1315")
    ruta = f"{_ruta(c.pe412)}?marcada={bv1310.pk}&desplegada={bv1315.pk}&lineas=todas"
    pagina = abrir(navegador, c.tomas, ruta, LAPTOP)
    # Control: el formulario sí los lleva.
    for campo in ("csrfmiddlewaretoken", "token", "huella"):
        expect(pagina.locator(f"[data-seleccion] input[name={campo}]")).to_have_count(1)
    parciales = []
    pagina.on("request", lambda r: parciales.append(r.url) if _PARCIAL.search(r.url) else 0)

    _casilla(pagina, bv1311).check()
    expect(pagina.locator("[data-ligar-marcadas]")).to_have_text("Ligar 2 facturas")

    seleccion = {
        "marcada": [str(bv1310.pk), str(bv1311.pk)],
        "desplegada": [str(bv1315.pk)],
        "lineas": ["todas"],
    }
    assert [parse_qs(urlsplit(url).query) for url in parciales] == [seleccion]
    assert parse_qs(urlsplit(pagina.url).query) == seleccion


def test_mientras_espera_la_respuesta_el_boton_lleva_la_regla_de_peticion_en_curso(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP)
    _abrir_el_grupo(pagina)
    boton = pagina.locator("[data-ligar-marcadas]")
    _casilla(pagina, bv1310).check()
    expect(boton).to_have_text("Ligar 1 factura")
    sin_peticion = boton.evaluate(_ESTILO)
    detenidas = []
    pagina.route(_PARCIAL, lambda ruta: detenidas.append(ruta))  # no llega hasta soltarla

    _casilla(pagina, bv1311).check()
    expect(pagina.locator("[data-seleccion].htmx-request")).to_have_count(1)
    assert boton.evaluate(_ESTILO) == ["0.7", "progress"]
    assert sin_peticion[0] == "1" and sin_peticion[1] != "progress"  # control: antes, sin ella

    detenidas[0].continue_()
    expect(boton).to_have_text("Ligar 2 facturas")
    expect(pagina.locator("[data-seleccion].htmx-request")).to_have_count(0)
    assert pagina.locator("[data-ligar-marcadas]").evaluate(_ESTILO) == sin_peticion


def test_sin_javascript_comparar_las_marcadas_repinta_la_pantalla_con_la_seleccion(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP, javascript=False)
    _abrir_el_grupo(pagina)

    _casilla(pagina, bv1310).check()
    _casilla(pagina, bv1311).check()
    # Sin JavaScript nada pide la suma al marcar: la da «Comparar las marcadas».
    expect(pagina.locator("[data-suma]")).to_have_text("Marca las facturas que vas a ligar.")
    pagina.locator("[data-comparar]").click()

    pagina.wait_for_url(re.compile(r"marcada="))
    assert parse_qs(urlsplit(pagina.url).query) == {"marcada": [str(bv1310.pk), str(bv1311.pk)]}
    expect(_casilla(pagina, bv1310)).to_be_checked()
    expect(_casilla(pagina, bv1311)).to_be_checked()
    expect(pagina.locator("[data-suma] [data-renglon=falta]")).to_have_text(
        "falta por facturar $1,160.00"
    )
    expect(pagina.locator("[data-suma] [data-renglon=egresos]")).to_have_text(
        f"con el egreso NC-9 de {MENOS}$1,160.00"
    )
    expect(pagina.locator("[data-ligar-marcadas]")).to_have_text("Ligar 2 facturas")
