"""Las existencias en otra unidad: cada insumo arranca en la última unidad con que se movió en el
almacén (sin ninguna, solo en la de Opus), «Ver en» ofrece la de Opus y las unidades que le
aplican, y «Otra unidad…» (`almacen/_selector_de_unidad.html`) da de alta otra sin perder lo
elegido en los demás renglones. Dar de alta no cambia en cuál arrancan.

El cemento MAT-CEM es en bulto y la arena MAT-ARE en m3 (`obra_con_almacen`)."""

import html
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils.http import urlencode

from almacen import salidas, unidades
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _existencias(g) -> str:
    return reverse("almacen:existencias", args=[g.obra.pk])


def _renglon(pagina: str, insumo) -> str:
    return elemento(pagina, f"[data-existencia={insumo.pk}]")


def _cantidades(pagina: str, insumo) -> str:
    """La existencia del insumo como se lee en su renglón: «9.92 bulto · 496 kilo»."""
    celda = elemento(_renglon(pagina, insumo), "[data-cantidades]")
    return " ".join(re.sub(r"<[^>]*>", "", celda).split())


def _selector(pagina: str, insumo) -> str:
    return elemento(_renglon(pagina, insumo), f"[data-selector-de-unidad={insumo.pk}]")


def _opciones(selector: str) -> list[str]:
    return re.findall(r"<option [^>]*>([^<]*)</option>", selector)


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]*)"', enlace).group(1))


def _arranca_en(pagina: str, insumo) -> str:
    (elegida,) = re.findall(r"<option [^>]*selected>([^<]*)</option>", _selector(pagina, insumo))
    return elegida


def test_cada_insumo_arranca_en_la_ultima_unidad_con_que_se_movio_en_el_almacen(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), unidad=kilo, recibe="Don Chuy")
    # El saco se da de alta después de la salida: es la más reciente, pero nada se ha movido en él.
    unidades.definir(g.almacenista, cemento, "saco", D("0.5"))
    # La arena tiene unidad de compra, pero solo se ha movido en la de Opus.
    unidades.definir(g.almacenista, arena, "carretilla", D("0.05"))
    salidas.registrar(g.almacenista, arena, g.muros(1), D("0.5"), recibe="Don Chuy")
    client.force_login(g.almacenista)

    pagina = client.get(_existencias(g)).text

    assert _cantidades(pagina, cemento) == "9.92 bulto · 496 kilo"
    assert _arranca_en(pagina, cemento) == "1 kilo = 0.02 bulto"
    assert _cantidades(pagina, arena) == "1 m3"
    assert _arranca_en(pagina, arena) == "m3 (de Opus)"


def test_buscar_conserva_la_unidad_elegida_y_elegir_unidad_conserva_lo_buscado(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    client.force_login(g.almacenista)

    pagina = client.get(_existencias(g), {f"u-{cemento.pk}": kilo.pk, "q": "gris cemento"}).text

    assert _cantidades(pagina, cemento) == "10 bulto · 500 kilo"
    assert elementos(pagina, f"[data-existencia={arena.pk}]") == []
    # El formulario de «Buscar» lleva la unidad, y el de «Ver en», lo buscado.
    buscar = elemento(pagina, "[data-buscar-insumo]")
    assert f'name="u-{cemento.pk}" value="{kilo.pk}"' in buscar
    assert 'name="q" value="gris cemento"' in elemento(pagina, "[data-recargar-al-elegir]")
    # Control: sin buscar salen los dos.
    assert _cantidades(client.get(_existencias(g)).text, arena) == "1.5 m3"


def test_ver_en_ofrece_la_de_opus_y_las_que_aplican_y_cada_renglon_se_ve_en_la_suya(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), unidad=kilo, recibe="Don Chuy")
    # Alameda da de alta el saco de su cemento: la misma clave y unidad de Opus, le aplica.
    alameda = obra_con_almacen("Alameda")
    saco = unidades.definir(alameda.almacenista, alameda.insumo("MAT-CEM"), "saco", D("0.5"))
    carretilla = unidades.definir(g.almacenista, arena, "carretilla", D("0.05"))
    client.force_login(g.almacenista)

    pagina = client.get(_existencias(g)).text
    assert _opciones(_selector(pagina, cemento)) == [
        "bulto (de Opus)",
        "1 kilo = 0.02 bulto",
        "1 saco = 0.5 bulto",
    ]
    assert _opciones(_selector(pagina, arena)) == ["m3 (de Opus)", "1 carretilla = 0.05 m3"]

    # Cada renglón en la que se pidió: el cemento solo en la de Opus, aunque se movió en kilo, y
    # la arena en carretilla.
    pedidas = {f"u-{cemento.pk}": "", f"u-{arena.pk}": carretilla.pk}
    pagina = client.get(_existencias(g), pedidas).text
    assert (_cantidades(pagina, cemento), _arranca_en(pagina, cemento)) == (
        "9.92 bulto",
        "bulto (de Opus)",
    )
    assert (_cantidades(pagina, arena), _arranca_en(pagina, arena)) == (
        "1.5 m3 · 30 carretilla",
        "1 carretilla = 0.05 m3",
    )

    # El saco, en el cemento; la carretilla no le aplica: la arena se queda en la suya.
    pedidas = {f"u-{cemento.pk}": saco.pk, f"u-{arena.pk}": saco.pk}
    pagina = client.get(_existencias(g), pedidas).text
    assert _cantidades(pagina, cemento) == "9.92 bulto · 19.84 saco"
    assert _cantidades(pagina, arena) == "1.5 m3"


def test_otra_unidad_da_de_alta_sin_perder_lo_elegido_ni_cambiar_en_cual_arranca(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), unidad=kilo, recibe="Don Chuy")
    carretilla = unidades.definir(g.almacenista, arena, "carretilla", D("0.05"))
    client.force_login(g.almacenista)
    # La arena se ve en carretilla; el cemento, en la que arranca.
    vista = f"{_existencias(g)}?{urlencode({f'u-{arena.pk}': carretilla.pk})}"
    enlace = elemento(_selector(client.get(vista).text, cemento), "[data-otra-unidad]")
    assert "Otra unidad…" in enlace

    # Sin JavaScript, la página de unidades da de alta el costal y regresa a las existencias.
    respuesta = client.post(_href(enlace), {"nombre": "costal", "factor": "0.04"})

    assert respuesta.status_code == 302
    assert respuesta.url == vista
    pagina = client.get(respuesta.url).text
    assert "1 costal = 0.04 bulto" in _opciones(_selector(pagina, cemento))
    assert _cantidades(pagina, cemento) == "9.92 bulto · 496 kilo"
    assert _cantidades(pagina, arena) == "1.5 m3 · 30 carretilla"
    # Tampoco cambia para los demás: sin elegir, el cemento sigue arrancando en kilo.
    assert _cantidades(client.get(_existencias(g)).text, cemento) == "9.92 bulto · 496 kilo"


def test_solo_quien_da_de_alta_unidades_ve_otra_unidad_y_la_ventana(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    control = crear_usuario("control-de-arboleda")
    asignar(control, "control-de-obra", g.obra)

    client.force_login(control)
    solo_ve = client.get(_existencias(g)).text
    client.force_login(g.almacenista)
    da_de_alta = client.get(_existencias(g)).text

    # Control: quien solo ve el almacén también ve en qué más ver el cemento.
    assert _opciones(_selector(solo_ve, cemento)) == ["bulto (de Opus)", "1 kilo = 0.02 bulto"]
    assert "data-otra-unidad" not in solo_ve
    assert "data-ventana-de-unidad" not in solo_ve
    # La arena, sin unidades de compra, no tiene en qué más verse para él.
    assert "data-selector-de-unidad" not in _renglon(solo_ve, arena)
    assert "Otra unidad…" in elemento(_selector(da_de_alta, cemento), "[data-otra-unidad]")
    elemento(da_de_alta, "[data-ventana-de-unidad]")
    # Quien da de alta la ve en la de Opus y con «Otra unidad…».
    de_la_arena = _selector(da_de_alta, arena)
    assert _opciones(de_la_arena) == ["m3 (de Opus)"]
    assert "Otra unidad…" in elemento(de_la_arena, "[data-otra-unidad]")
