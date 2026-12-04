"""Dejar, en la captura del conteo, la unidad de compra que ya no aplica, en Chromium (fixture
`navegador`): su factor va contra la unidad de Opus anterior, así que no se le pide la conversión
al almacén, que la rechazaría y regresaría el selector. Lo contado se vacía, para escribirlo en la
nueva (ADR 0019). Entre las que aplican se sigue convirtiendo.

El escenario es el de `conteo_con_pza` (`test_unidad_que_ya_no_aplica_en_el_conteo.py`): 10 PZA de
cemento, con PZA en 0.00672 TON, y su clave ya en KG, donde aplica «1 COSTAL = 50 KG»."""

from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from almacen.models import RenglonDeConteo
from almacen.tests.test_unidad_que_ya_no_aplica_en_el_conteo import Escenario, conteo_con_pza

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def e() -> Escenario:
    return conteo_con_pza()


@pytest.fixture
def pedidas() -> list:
    """Las conversiones que se le piden al almacén, de `pagina`."""
    return []


@pytest.fixture
def pagina(navegador, e, pedidas):
    """La captura del conteo, abierta por el almacenista."""
    abierta = navegador(e.almacenista)
    abierta.on(
        "request",
        lambda pedido: pedidas.append(pedido.url) if "/convertir" in pedido.url else None,
    )
    abierta.goto(e.url())
    return abierta


def _renglon(pagina, insumo):
    return pagina.locator(f"#insumo-{insumo.pk}")


def _del_renglon(renglon: RenglonDeConteo) -> tuple:
    guardado = RenglonDeConteo.objects.get(pk=renglon.pk)
    return (
        guardado.unidad_de_compra,
        guardado.unidad,
        guardado.factor,
        guardado.contado,
        guardado.contado_en_opus,
        guardado.registrado,
    )


def test_dejar_la_que_ya_no_aplica_vacia_lo_contado_y_el_selector_no_regresa(pagina, e, pedidas):
    renglon = _renglon(pagina, e.cemento)
    contado = renglon.locator("input[data-cantidad]")
    selector = renglon.locator("select")
    expect(contado).to_have_value("10")
    expect(selector).to_have_value(str(e.pza.pk))
    expect(selector.locator("option:checked")).to_have_text("PZA (ya no aplica)")

    selector.select_option(str(e.costal.pk))

    expect(contado).to_have_value("")
    expect(selector).to_have_value(str(e.costal.pk))
    assert pedidas == []

    # Control: entre las que aplican sí convierte (0.05 COSTAL son 2.5 KG) y el selector se queda.
    contado.fill("0.05")
    selector.select_option("")
    expect(contado).to_have_value("2.5")
    assert len(pedidas) == 1
    selector.select_option(str(e.costal.pk))
    expect(contado).to_have_value("0.05")

    pagina.get_by_role("button", name="Guardar").click()
    expect(pagina.get_by_text("Se guardó lo contado.")).to_be_visible()
    assert _del_renglon(e.del_cemento) == (e.costal, "COSTAL", D("50"), D("0.05"), D("2.5"), D("6"))


def test_volver_a_la_que_ya_no_aplica_tampoco_convierte_y_conserva_su_factor(pagina, e, pedidas):
    renglon = _renglon(pagina, e.cemento)
    contado = renglon.locator("input[data-cantidad]")
    selector = renglon.locator("select")
    selector.select_option(str(e.costal.pk))
    expect(contado).to_have_value("")
    contado.fill("0.05")

    selector.select_option(str(e.pza.pk))

    expect(contado).to_have_value("")
    expect(selector).to_have_value(str(e.pza.pk))
    assert pedidas == []
    contado.fill("12")
    pagina.get_by_role("button", name="Guardar").click()
    expect(pagina.get_by_text("Se guardó lo contado.")).to_be_visible()
    assert _del_renglon(e.del_cemento) == (
        e.pza,
        "PZA",
        D("0.00672"),
        D("12"),
        D("0.08064"),
        D("6"),
    )


def test_dar_de_alta_otra_unidad_desde_la_que_ya_no_aplica_vacia_lo_contado(pagina, e, pedidas):
    renglon = _renglon(pagina, e.cemento)
    contado = renglon.locator("input[data-cantidad]")

    renglon.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("SACO")
    ventana.locator("[data-ventana-factor]").fill("25")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    expect(renglon.locator("select option:checked")).to_contain_text("SACO")
    expect(contado).to_have_value("")
    assert pedidas == []
    # Control: lo escrito en el otro renglón se queda.
    expect(_renglon(pagina, e.arena).locator("input[data-cantidad]")).to_have_value("7")


def test_guardar_sin_tocar_el_renglon_lo_deja_como_se_conto(pagina, e, pedidas):
    _renglon(pagina, e.arena).locator("input[data-cantidad]").fill("8")

    pagina.get_by_role("button", name="Guardar").click()

    expect(pagina.get_by_text("Se guardó lo contado.")).to_be_visible()
    assert _del_renglon(e.del_cemento) == (e.pza, "PZA", D("0.00672"), D("10"), D("0.0672"), D("1"))
    assert pedidas == []
    # Control: la arena sí se vuelve a contar, con los 9 que hay ahora.
    assert _del_renglon(e.de_la_arena) == (None, "m3", D("1"), D("8"), D("8"), D("9"))
