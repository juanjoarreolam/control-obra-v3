"""El selector de unidad con «Otra unidad…» en cada renglón de insumo de la cotización, nueva y
al corregirla (`almacen/_selector_de_unidad.html`); los artículos de la bolsa siguen en su unidad.
Con JavaScript abre la ventana y cambiar de unidad convierte el precio (las pruebas en navegador:
`test_ventana_de_unidad_en_la_cotizacion.py`); sin él, es un enlace a la página de unidades que
regresa a la cotización. La cotización arranca en la unidad de lo que se pide: ni lee ni anota
la unidad por omisión.

En Arboleda se pide cemento MAT-CEM (bulto) en kilo y arena MAT-ARE (m3) en la de Opus, y
guantes de la bolsa. El costal del cemento lo dio de alta Fresnos, que comparte la clave."""

import html
import re
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import TipoDeDocumento
from compras import bolsa, cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Cotizacion
from compras.tests.utiles import arboleda
from tests.elementos import elegida, elemento, opciones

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


@pytest.fixture
def guantes(g):
    return bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))


@pytest.fixture
def por_pedir(g, cemento, arena, kilo, costal, cubeta, guantes):
    """100 kilo de cemento y 0.5 m3 de arena por pedir, y los guantes de la bolsa."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("100"), unidad=kilo)
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)


def _selector(pantalla: str, insumo) -> str:
    return elemento(
        elemento(pantalla, f"[data-renglon=i{insumo.pk}]"), f"[data-selector-de-unidad={insumo.pk}]"
    )


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def test_cada_insumo_de_la_cotizacion_nueva_ofrece_sus_unidades_y_otra_unidad(
    client, g, cemento, arena, kilo, costal, cubeta, guantes, por_pedir
):
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text

    del_cemento, de_la_arena = _selector(pantalla, cemento), _selector(pantalla, arena)
    # Las que aplican, también la que dio de alta Fresnos; la cubeta es de otra clave.
    assert opciones(del_cemento) == [
        ("", "bulto (de Opus)"),
        (str(costal.pk), "1 costal = 0.5 bulto"),
        (str(kilo.pk), "1 kilo = 0.02 bulto"),
    ]
    assert opciones(de_la_arena) == [("", "m3 (de Opus)"), (str(cubeta.pk), "1 cubeta = 0.003 m3")]
    for selector in (del_cemento, de_la_arena):
        assert "Otra unidad…" in elemento(selector, "[data-otra-unidad]")
        # El precio se convierte a los decimales de su campo.
        assert 'data-decimales-del-precio="4"' in selector
    # Los guantes de la bolsa, en su unidad: sin selector (control: su renglón sí está).
    de_los_guantes = elemento(pantalla, f"[data-renglon=a{guantes.pk}]")
    assert "por par" in de_los_guantes
    assert "<select" not in de_los_guantes and "data-otra-unidad" not in de_los_guantes
    # Una sola ventana para toda la página.
    elemento(pantalla, "[data-ventana-de-unidad]")


def test_el_nombre_de_cada_precio_dice_de_que_insumo_es(client, g, cemento, arena, por_pedir):
    """Lo que oye el lector de pantalla empieza con lo que se ve: «Precio sin IVA $»."""
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text

    renglones = [elemento(pantalla, f"[data-renglon=i{i.pk}]") for i in (cemento, arena)]
    assert [re.search(r'aria-label="(Precio[^"]*)"', r).group(1) for r in renglones] == [
        f"Precio sin IVA: {cemento.descripcion}",
        f"Precio sin IVA: {arena.descripcion}",
    ]
    assert cemento.descripcion != arena.descripcion
    assert all(">Precio sin IVA $</label>" in r for r in renglones)


def test_sin_javascript_otra_unidad_lleva_a_la_pagina_de_unidades_y_regresa_a_la_cotizacion(
    client, g, cemento, arena, por_pedir
):
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    nueva = f"{reverse('compras:nueva_cotizacion', args=[g.obra.pk])}?proveedor={cemex.pk}"
    client.force_login(g.compras)

    enlace = elemento(_selector(client.get(nueva).text, arena), "[data-otra-unidad]")
    respuesta = client.post(_href(enlace), {"nombre": "PZA", "factor": "0.00672"})

    assert respuesta.url == nueva
    de_vuelta = client.get(nueva).text
    (pza,) = [u for u in unidades.de(arena) if u.nombre == "PZA"]
    assert (str(pza.pk), "1 PZA = 0.00672 m3") in opciones(_selector(de_vuelta, arena))
    # Control: el cemento es de otra clave, y su «Otra unidad…» lleva a su propia página.
    assert "PZA" not in _selector(de_vuelta, cemento)
    del_cemento = _href(elemento(_selector(de_vuelta, cemento), "[data-otra-unidad]"))
    assert urlsplit(del_cemento).path == reverse("compras:unidades", args=[cemento.pk])
    assert parse_qs(urlsplit(del_cemento).query) == {"siguiente": [nueva]}


def test_corregir_ofrece_en_cada_insumo_sus_unidades_y_arranca_en_la_capturada(
    client, g, cemento, arena, kilo, costal, cubeta, guantes, por_pedir
):
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(cemento, D("110"), costal), Precio(guantes, D("45"))],
    )
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:cotizacion", args=[cotizacion.pk])).text

    correccion = elemento(pantalla, "[data-correccion]")
    del_cemento, de_la_arena = _selector(correccion, cemento), _selector(correccion, arena)
    # El cemento, en la que se capturó (no en el kilo en que se pide); la arena, sin capturar,
    # en la de lo que se pide.
    assert (elegida(del_cemento), elegida(de_la_arena)) == (str(costal.pk), "")
    # Su precio, como se escribe en el campo (no «1.1E+2»): es el que se convierte.
    assert 'value="110"' in elemento(correccion, f"[data-renglon=i{cemento.pk}]")
    assert [valor for valor, _ in opciones(del_cemento)] == ["", str(costal.pk), str(kilo.pk)]
    assert [valor for valor, _ in opciones(de_la_arena)] == ["", str(cubeta.pk)]
    for selector in (del_cemento, de_la_arena):
        assert "Otra unidad…" in elemento(selector, "[data-otra-unidad]")
    de_los_guantes = elemento(correccion, f"[data-renglon=a{guantes.pk}]")
    assert "por par" in de_los_guantes and "<select" not in de_los_guantes
    # La ventana va fuera del formulario: lleva el suyo.
    elemento(pantalla, "[data-ventana-de-unidad]")
    assert "data-ventana-de-unidad" not in correccion


def test_la_cotizacion_arranca_en_la_unidad_de_lo_que_se_pide_y_no_anota_la_por_omision(
    client, g, cemento, arena, kilo, costal, cubeta, por_pedir
):
    # La última requisición de cada uno fue en otra unidad que la de lo que se pide.
    unidades.anotar(cemento, TipoDeDocumento.REQUISICION, costal)
    unidades.anotar(arena, TipoDeDocumento.REQUISICION, cubeta)
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    client.force_login(g.compras)

    pantalla = client.get(nueva).text

    assert elegida(_selector(pantalla, cemento)) == str(kilo.pk)
    assert elegida(_selector(pantalla, arena)) == ""
    antes = {t: unidades.por_omision([cemento, arena], t) for t in TipoDeDocumento}
    respuesta = client.post(
        nueva,
        {
            "proveedor": cemex.pk,
            "fecha": "2026-10-14",
            f"precio-i{cemento.pk}": "110",
            f"unidad-i{cemento.pk}": str(costal.pk),
            f"precio-i{arena.pk}": "0.95",
            f"unidad-i{arena.pk}": str(cubeta.pk),
        },
    )
    assert respuesta.status_code == 302
    # Control: se capturó en esas unidades, y la por omisión quedó como estaba.
    capturada = Cotizacion.objects.get()
    assert {r.insumo: r.unidad for r in capturada.renglones.all()} == {
        cemento: "costal",
        arena: "cubeta",
    }
    assert {t: unidades.por_omision([cemento, arena], t) for t in TipoDeDocumento} == antes
