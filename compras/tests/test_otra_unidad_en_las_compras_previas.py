"""El selector de unidad con «Otra unidad…» al capturar y al corregir una compra previa
(`almacen/_selector_de_unidad.html`), en lugar de la unidad escrita con su factor. Capturar pide
primero la clave del insumo (`?clave=`) y con ella pinta el formulario con su selector, sin
JavaScript; corregir lo pinta con el insumo de la compra. Arranca en la última unidad usada en
compras previas del insumo en la obra; al corregir, en la capturada. Con JavaScript, la ventana da
de alta sin perder lo escrito y cambiar de unidad convierte la cantidad y el precio (las pruebas
en navegador: `test_ventana_de_unidad_en_las_compras_previas.py`); sin él, «Otra unidad…» lleva a
la página de unidades y regresa a la captura.

En Arboleda, el cemento MAT-CEM (bulto) tiene el kilo de 0.02 bulto y el costal de 0.5 bulto, que
dio de alta Fresnos, que comparte la clave; la arena MAT-ARE (m3), la cubeta de 0.003 m3."""

import datetime
import html
import re
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import TipoDeDocumento
from compras import previas
from compras.tests.utiles import arboleda
from tests.elementos import elegida, elemento, opciones
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def costal(cemento):
    fresnos = arboleda(obra="Fresnos", sufijo="-f")
    return unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "costal", D("0.5"))


@pytest.fixture
def cubeta(g, arena):
    return unidades.definir(g.compras, arena, "cubeta", D("0.003"))


def _nueva(g, clave: str | None = None) -> str:
    url = reverse("compras:nueva_compra_previa", args=[g.obra.pk])
    return url if clave is None else f"{url}?clave={clave}"


def _selector(pantalla: str, insumo) -> str:
    return elemento(elemento(pantalla, "[data-captura]"), f"[data-selector-de-unidad={insumo.pk}]")


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def test_capturar_pide_la_clave_y_ofrece_las_unidades_de_su_insumo_sin_texto_libre_ni_factor(
    client, g, cemento, kilo, costal, cubeta
):
    client.force_login(g.compras)

    sin_clave = client.get(_nueva(g)).text
    eleccion = elemento(sin_clave, "[data-elegir-insumo]")
    assert 'name="clave"' in eleccion
    # Sin el insumo no hay qué unidades ofrecer: aún no hay captura.
    assert "data-captura" not in sin_clave and "data-selector-de-unidad" not in sin_clave

    pantalla = client.get(_nueva(g, "mat-cem")).text

    insumo = elemento(pantalla, "[data-insumo-de-la-compra]")
    assert "MAT-CEM" in insumo and "Cemento gris" in insumo
    del_cemento = _selector(pantalla, cemento)
    # Las que aplican, también la que dio de alta Fresnos; la cubeta es de otra clave.
    assert opciones(del_cemento) == [
        ("", "bulto (de Opus)"),
        (str(costal.pk), "1 costal = 0.5 bulto"),
        (str(kilo.pk), "1 kilo = 0.02 bulto"),
    ]
    assert "Otra unidad…" in elemento(del_cemento, "[data-otra-unidad]")
    # Al cambiar de unidad se convierten la cantidad y el precio, cada uno a los decimales de
    # su campo.
    assert 'data-decimales="10"' in del_cemento
    assert 'data-decimales-del-precio="4"' in del_cemento
    # Ni la unidad escrita ni su factor (control: el selector sí se llama «unidad»).
    captura = elemento(pantalla, "[data-captura]")
    assert '<select name="unidad"' in captura
    assert 'name="factor"' not in captura
    assert not re.search(r'<input[^>]*name="unidad"', captura)
    assert "data-elegir-insumo" not in pantalla
    # Una sola ventana, fuera del formulario.
    elemento(pantalla, "[data-ventana-de-unidad]")
    assert "data-ventana-de-unidad" not in captura


def _previa(g, clave: str, unidad: str, **cambios):
    datos = {
        "clave": clave,
        "cantidad": D("3"),
        "unidad": unidad,
        "precio": D("110"),
        "fecha": datetime.date(2026, 8, 1),
        **cambios,
    }
    return previas.guardar(g.compras, g.obra, datos)


def test_capturar_arranca_en_la_ultima_unidad_de_las_compras_previas_del_insumo(
    client, g, cemento, arena, kilo, costal, cubeta
):
    # Dos compras previas del cemento, la última en costal; después, una requisición en kilo.
    _previa(g, "MAT-CEM", "kilo")
    _previa(g, "MAT-CEM", "costal")
    unidades.anotar(cemento, TipoDeDocumento.REQUISICION, kilo)
    # La arena no tiene compras previas: su requisición en cubeta no cuenta.
    unidades.anotar(arena, TipoDeDocumento.REQUISICION, cubeta)
    client.force_login(g.compras)

    del_cemento = _selector(client.get(_nueva(g, "MAT-CEM")).text, cemento)
    de_la_arena = _selector(client.get(_nueva(g, "MAT-ARE")).text, arena)

    assert elegida(del_cemento) == str(costal.pk)
    assert elegida(de_la_arena) == ""
    # Control: la cubeta sí se ofrece en la arena; arranca en la de Opus porque así va.
    assert (str(cubeta.pk), "1 cubeta = 0.003 m3") in opciones(de_la_arena)


def _captura(**cambios) -> dict:
    return {
        "cantidad": "3",
        "unidad": "",
        "precio": "110",
        "fecha": "2026-08-01",
        "proveedor": "Cemex",
        "referencia": "F-7",
        "partida": "",
        **cambios,
    }


def test_capturar_guarda_en_la_unidad_elegida_y_rechaza_una_de_otro_insumo(
    client, g, cemento, kilo, costal, cubeta
):
    client.force_login(g.compras)
    nueva = _nueva(g, "MAT-CEM")
    abierta = envio_al_abrir(client, nueva)

    # La cubeta es de la arena: no es una opción del cemento.
    respuesta = client.post(nueva, {**abierta, **_captura(unidad=str(cubeta.pk))})
    assert respuesta.status_code == 200
    assert _selector(respuesta.text, cemento)  # la captura se pinta de nuevo, con su selector
    assert not previas.de(g.obra).exists()

    respuesta = client.post(nueva, {**abierta, **_captura(unidad=str(costal.pk))}, follow=True)

    mensaje = elemento(respuesta.text, "[data-mensaje]")
    assert "Compra previa de Cemento gris capturada." in mensaje
    compra = previas.de(g.obra).get()
    assert (compra.insumo, compra.unidad_de_compra, compra.unidad) == (cemento, costal, "costal")
    # 3 costales de 0.5 bulto, a $110 el costal.
    assert (compra.factor, compra.cantidad_en_opus, compra.precio) == (D("0.5"), D("1.5"), D(110))
    assert (compra.proveedor.nombre, compra.referencia) == ("Cemex", "F-7")
    # La siguiente arranca en ella.
    assert elegida(_selector(client.get(nueva).text, cemento)) == str(costal.pk)


def test_una_clave_que_no_sirve_se_rechaza_al_elegir_el_insumo(client, g, cemento):
    client.force_login(g.compras)

    pantalla = client.get(_nueva(g, "MAT-XYZ")).text

    eleccion = elemento(pantalla, "[data-elegir-insumo]")
    assert "La clave «MAT-XYZ» no existe en los presupuestos vigentes de la obra." in eleccion
    assert 'value="MAT-XYZ"' in eleccion
    assert "data-captura" not in pantalla
    # Control: sin clave también la pide, pero sin rechazo.
    assert "no existe" not in elemento(client.get(_nueva(g, "")).text, "[data-elegir-insumo]")


def test_sin_javascript_otra_unidad_lleva_a_la_pagina_de_unidades_y_regresa_a_la_captura(
    client, g, cemento, arena, kilo
):
    nueva = _nueva(g, "MAT-ARE")
    client.force_login(g.compras)

    enlace = elemento(_selector(client.get(nueva).text, arena), "[data-otra-unidad]")
    destino = _href(enlace)
    assert urlsplit(destino).path == reverse("compras:unidades", args=[arena.pk])
    respuesta = client.post(destino, {"nombre": "PZA", "factor": "0.00672"})

    # De vuelta a la captura, con el mismo insumo y la nueva en su selector.
    assert respuesta.url == nueva
    (pza,) = [u for u in unidades.de(arena) if u.nombre == "PZA"]
    de_vuelta = _selector(client.get(nueva).text, arena)
    assert (str(pza.pk), "1 PZA = 0.00672 m3") in opciones(de_vuelta)
    # Control: el cemento es de otra clave; su «Otra unidad…» regresa a su propia captura.
    del_cemento = _selector(client.get(_nueva(g, "MAT-CEM")).text, cemento)
    assert "PZA" not in del_cemento
    regreso = parse_qs(urlsplit(_href(elemento(del_cemento, "[data-otra-unidad]"))).query)
    assert regreso == {"siguiente": [_nueva(g, "MAT-CEM")]}


def test_corregir_arranca_en_la_unidad_capturada_y_cambia_de_unidad_o_de_insumo(
    client, g, cemento, arena, kilo, costal, cubeta
):
    compra = _previa(g, "MAT-CEM", "kilo", cantidad=D("250"), precio=D("200"))
    # La última compra previa del cemento fue en costal: al corregir, manda la capturada.
    _previa(g, "MAT-CEM", "costal")
    url = reverse("compras:compra_previa", args=[compra.pk])
    client.force_login(g.compras)

    pantalla = client.get(url).text

    assert "Cemento gris" in elemento(pantalla, "[data-insumo-de-la-compra]")
    del_cemento = _selector(pantalla, cemento)
    assert elegida(del_cemento) == str(kilo.pk)
    assert [valor for valor, _ in opciones(del_cemento)] == ["", str(costal.pk), str(kilo.pk)]
    assert "Otra unidad…" in elemento(del_cemento, "[data-otra-unidad]")
    # Cantidad y precio como se escriben en el campo (no «2.5E+2»): son los que se convierten.
    captura = elemento(pantalla, "[data-captura]")
    assert 'value="250"' in captura and 'value="200"' in captura

    respuesta = client.post(url, _captura(cantidad="5", unidad="", precio="10000"), follow=True)
    assert "Compra previa de Cemento gris corregida." in elemento(respuesta.text, "[data-mensaje]")
    compra.refresh_from_db()
    assert (compra.unidad_de_compra, compra.unidad, compra.cantidad_en_opus) == (None, "bulto", 5)

    # Otro insumo: primero su clave, sin rechazo; con ella, el selector de la arena.
    otro = _href(elemento(client.get(url).text, "[data-insumo-de-la-compra]"))
    eleccion = elemento(client.get(otro).text, "[data-elegir-insumo]")
    assert 'name="clave"' in eleccion and "no existe" not in eleccion
    de_la_arena = _selector(client.get(f"{url}?clave=MAT-ARE").text, arena)
    assert [valor for valor, _ in opciones(de_la_arena)] == ["", str(cubeta.pk)]
    assert elegida(de_la_arena) == ""
    client.post(f"{url}?clave=MAT-ARE", _captura(unidad=str(cubeta.pk)), follow=True)
    compra.refresh_from_db()
    assert (compra.insumo, compra.unidad_de_compra) == (arena, cubeta)
