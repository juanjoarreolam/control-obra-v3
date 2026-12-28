"""El paso 4 de «Agregar por partida» con varios insumos, en Chromium (fixture `navegador`): va
uno a la vez, y el botón de agregar está en la revisión (static/js/varios-insumos.js). Si la
cantidad de uno no vale, agregar lleva a ese insumo y el navegador señala su campo: oculto no
podría, y el botón no haría nada.

Dos insumos en Muros del edificio 1: el cemento MAT-CEM (4 bulto por requisitar) y la arena MAT-ARE
(0.8 m3)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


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
def requisicion(g):
    return requisiciones.crear(g.residente, g.obra)


@pytest.fixture
def paso_4(navegador, g, requisicion, cemento, arena):
    """El paso 4 con los dos insumos, abierto por el residente en el cemento."""
    url = reverse("compras:agregar", args=[requisicion.pk])
    pagina = navegador(g.residente)
    pagina.goto(f"{url}?p={g.muros(1).pk}&insumo={cemento.pk}&insumo={arena.pk}")
    return pagina


def _bloque(pagina, insumo):
    return pagina.locator(f"[data-bloque][data-insumo='{insumo.pk}']")


def _cantidad(pagina, insumo):
    return _bloque(pagina, insumo).locator("input[name^=cantidad]")


def _escribir_y_revisar(pagina, del_cemento, de_la_arena, cemento, arena) -> None:
    """Escribe las dos cantidades y pasa a la revisión, con el botón de agregar a la vista."""
    for insumo, cifra in ((cemento, del_cemento), (arena, de_la_arena)):
        _cantidad(pagina, insumo).press_sequentially(cifra)
        _bloque(pagina, insumo).locator("[data-siguiente]").click()
    expect(pagina.locator("[data-revision]")).to_be_visible()


@pytest.mark.parametrize("cifra", ["0", "-5", "2e"])
def test_agregar_con_una_cantidad_que_no_vale_lleva_a_su_insumo(
    paso_4, requisicion, cemento, arena, cifra
):
    _escribir_y_revisar(paso_4, cifra, "0.1", cemento, arena)

    paso_4.locator("[data-agregar]").click()

    expect(_bloque(paso_4, cemento)).to_be_visible()
    expect(_cantidad(paso_4, cemento)).to_be_focused()  # donde el navegador dice por qué
    expect(_bloque(paso_4, arena)).to_be_hidden()
    expect(paso_4.locator("[data-pasador-cuenta]")).to_have_text("Insumo 1 de 2")
    assert not requisicion.renglones.exists()

    # Corregida, se agregan los dos.
    _cantidad(paso_4, cemento).fill("3")
    _bloque(paso_4, cemento).locator("[data-siguiente]").click()
    _bloque(paso_4, arena).locator("[data-siguiente]").click()
    paso_4.locator("[data-agregar]").click()
    paso_4.wait_for_url(lambda url: "/agregar/" not in url)
    agregados = {r.insumo: r.cantidad for r in requisicion.renglones.all()}
    assert agregados == {cemento: D("3"), arena: D("0.1")}


def test_si_no_vale_ninguna_lleva_a_la_primera(paso_4, cemento, arena):
    _escribir_y_revisar(paso_4, "0", "-1", cemento, arena)

    paso_4.locator("[data-agregar]").click()

    expect(_cantidad(paso_4, cemento)).to_be_focused()
    expect(_bloque(paso_4, arena)).to_be_hidden()


def test_si_no_vale_la_segunda_lleva_a_ella(paso_4, cemento, arena):
    _escribir_y_revisar(paso_4, "3", "0", cemento, arena)

    paso_4.locator("[data-agregar]").click()

    expect(_cantidad(paso_4, arena)).to_be_focused()
    expect(_bloque(paso_4, cemento)).to_be_hidden()
    expect(paso_4.locator("[data-pasador-cuenta]")).to_have_text("Insumo 2 de 2")


# ───── Lo que rebasa: cuánto, y su motivo ─────


def _aviso(pagina, insumo):
    return _bloque(pagina, insumo).locator("[data-aviso][aria-live]")


def _motivo(pagina, insumo):
    return _bloque(pagina, insumo).locator("textarea")


def test_el_aviso_dice_por_cuanto_se_pasa_y_el_motivo_va_justo_debajo(paso_4, cemento):
    _cantidad(paso_4, cemento).fill("4")
    expect(_aviso(paso_4, cemento)).to_be_hidden()
    expect(_motivo(paso_4, cemento)).to_be_hidden()

    _cantidad(paso_4, cemento).fill("1250.5")

    expect(_aviso(paso_4, cemento)).to_have_text(
        "Te pasas por 1,246.5 bulto: pides 1,250.5 y quedan 4. Escribe el motivo."
    )
    aviso = _aviso(paso_4, cemento).bounding_box()
    motivo = _motivo(paso_4, cemento).bounding_box()
    unidad = _bloque(paso_4, cemento).locator("select").bounding_box()
    assert aviso["y"] + aviso["height"] <= motivo["y"]
    # En el escritorio la unidad va al lado; en el celular, debajo del motivo.
    assert unidad["x"] >= motivo["x"] + motivo["width"]
    paso_4.set_viewport_size({"width": 390, "height": 844})
    motivo = _motivo(paso_4, cemento).bounding_box()
    unidad = _bloque(paso_4, cemento).locator("select").bounding_box()
    assert unidad["y"] >= motivo["y"] + motivo["height"]


def test_sin_el_motivo_regresa_a_ese_campo_y_al_escribirlo_se_quita_el_error(
    paso_4, requisicion, cemento, arena
):
    _escribir_y_revisar(paso_4, "3", "1", cemento, arena)
    with paso_4.expect_navigation():
        paso_4.locator("[data-agregar]").click()

    # La arena rebasa por 0.2 m3: se abre su bloque, con el cursor en el motivo, y se dice una vez.
    error = paso_4.locator("[data-errores-de-la-captura]")
    expect(error).to_have_text("Arena rebasa el saldo por requisitar: escribe el motivo.")
    expect(_motivo(paso_4, arena)).to_be_focused()
    expect(_aviso(paso_4, arena)).to_have_text(
        "Te pasas por 0.2 m3: pides 1 y quedan 0.8. Escribe el motivo."
    )
    expect(_bloque(paso_4, arena).locator("[data-falta-motivo]")).to_be_hidden()

    _motivo(paso_4, arena).press_sequentially("Merma")

    expect(error).to_be_hidden()
    _bloque(paso_4, arena).locator("[data-siguiente]").click()
    expect(paso_4.locator("[data-revision]")).to_be_visible()
    expect(error).to_be_hidden()
    expect(paso_4.locator(".revision__falta")).to_have_count(0)
    with paso_4.expect_navigation():
        paso_4.locator("[data-agregar]").click()
    agregados = {r.insumo: (r.cantidad, r.motivo_de_exceso) for r in requisicion.renglones.all()}
    assert agregados == {cemento: (D("3"), ""), arena: (D("1"), "Merma")}


def test_si_se_borra_el_motivo_el_error_vuelve(paso_4, cemento, arena):
    _escribir_y_revisar(paso_4, "3", "1", cemento, arena)
    with paso_4.expect_navigation():
        paso_4.locator("[data-agregar]").click()
    error = paso_4.locator("[data-errores-de-la-captura]")
    _motivo(paso_4, arena).fill("Merma")
    expect(error).to_be_hidden()

    _motivo(paso_4, arena).fill("")

    expect(error).to_be_visible()
