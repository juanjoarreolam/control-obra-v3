"""«Quitar» y «Agregar insumo» en la captura del conteo, en Chromium (fixture `navegador`): los
dos mandan lo tecleado sin guardar en los demás renglones, que queda guardado; Enter en un
campo «Contado» sigue guardando.

Un conteo de Arboleda sin nada guardado, con el cemento, la arena y la malla; 9 en el cemento
y 1.5 en la arena."""

import re
from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from almacen import conteos
from almacen.tests.test_libro import _insumo
from almacen.tests.test_quitar_y_agregar_guardan_lo_contado import _conteo_de_tres, _renglones
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def conteo(arboleda, almacenista):
    return _conteo_de_tres(arboleda, almacenista)


def _contado(pagina, renglon):
    return pagina.locator(f"#c-{renglon.pk}")


def _teclear(navegador, almacenista, conteo):
    cemento, arena, malla = _renglones(conteo)
    pagina = navegador(almacenista)
    pagina.goto(conteos.enlace(conteo))
    _contado(pagina, cemento).fill("9")
    _contado(pagina, arena).fill("1.5")
    return pagina, (cemento, arena, malla)


def test_quitar_un_renglon_guarda_lo_tecleado_en_los_demas(navegador, almacenista, conteo):
    pagina, (cemento, arena, malla) = _teclear(navegador, almacenista, conteo)

    pagina.locator(f"#insumo-{malla.insumo_id}").get_by_role("button", name="Quitar").click()

    expect(pagina.locator("tr[data-captura]")).to_have_count(2)
    expect(_contado(pagina, cemento)).to_have_value("9")
    expect(_contado(pagina, arena)).to_have_value("1.5")
    cemento.refresh_from_db()
    arena.refresh_from_db()
    assert (cemento.contado, arena.contado) == (D("9"), D("1.5"))
    assert not conteo.renglones.filter(pk=malla.pk).exists()


def test_agregar_insumo_guarda_lo_tecleado_antes_de_ir_a_agregar(
    navegador, arboleda, almacenista, conteo
):
    varilla = _insumo(arboleda, "MAT-VAR", "kg")
    pagina, (cemento, arena, _malla) = _teclear(navegador, almacenista, conteo)

    pagina.get_by_role("button", name="Agregar insumo").click()

    expect(pagina.locator("h1")).to_have_text("Agregar al conteo")
    cemento.refresh_from_db()
    arena.refresh_from_db()
    assert (cemento.contado, arena.contado) == (D("9"), D("1.5"))

    pagina.locator("input[name='q']").fill("MAT-VAR")
    pagina.locator("input[name='q']").press("Enter")
    pagina.locator(f"[data-insumo='{varilla.pk}']").get_by_role("button", name="Agregar").click()

    expect(pagina.locator("tr[data-captura]")).to_have_count(4)
    expect(_contado(pagina, cemento)).to_have_value("9")
    expect(_contado(pagina, arena)).to_have_value("1.5")
    nuevo = conteo.renglones.get(insumo=varilla)
    expect(_contado(pagina, nuevo)).to_have_value("")


def test_enter_en_lo_contado_guarda(navegador, almacenista, conteo):
    cemento, _arena, _malla = _renglones(conteo)
    pagina = navegador(almacenista)
    pagina.goto(conteos.enlace(conteo))

    _contado(pagina, cemento).fill("9")
    _contado(pagina, cemento).press("Enter")

    expect(pagina.locator("[data-mensaje]")).to_have_text("Se guardó lo contado.")
    expect(pagina.locator("tr[data-captura]")).to_have_count(3)
    expect(pagina).to_have_url(re.compile(re.escape(conteos.enlace(conteo)) + "$"))
    cemento.refresh_from_db()
    assert cemento.contado == D("9")
