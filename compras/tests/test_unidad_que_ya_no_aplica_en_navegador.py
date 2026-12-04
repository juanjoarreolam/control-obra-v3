"""Dejar la unidad de compra que ya no aplica, en Chromium (fixture `navegador`): su factor va
contra la unidad de Opus anterior, así que no se le pide la conversión al almacén, que la
rechazaría y regresaría el selector. Lo escrito se vacía, para escribirlo en la nueva (ADR 0019).
Entre las que aplican se sigue convirtiendo.

El cemento MAT-CEM de Arboleda pasa de TON a KG con lo capturado en PZA (0.00672 TON): 12 PZA en
un renglón del borrador del residente y una compra previa de 12 PZA a $85.50. El factor de hoy de
PZA es 0.007; en KG aplica «1 COSTAL = 50 KG». El renglón la reabre en el selector de unidad del
insumo de «Editar cantidades» (#637): al dejarla solo se le pide al almacén el nombre de la nueva,
no la conversión. «Editar cantidades» lo pide en el cuerpo de una sola petición por cambio
(static/js/convertir-cantidades.js); «Corregir» la compra previa, en la dirección de la ruta de una
cantidad (static/js/capturas.js)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import previas, requisiciones
from compras.models import CompraPrevia, RenglonDeRequisicion
from compras.tests.utiles import arboleda, cemento_en_ton_con_pza, pza_deja_de_aplicar

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pza(g):
    return cemento_en_ton_con_pza(g)


@pytest.fixture
def renglon(g, pza):
    borrador = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("12"), unidad=pza
    )
    return renglon


@pytest.fixture
def compra(g, pza):
    datos = {
        "clave": "MAT-CEM",
        "cantidad": D("12"),
        "unidad": "PZA",
        "precio": D("85.5"),
        "fecha": datetime.date(2026, 8, 1),
    }
    return previas.guardar(g.compras, g.obra, datos)


@pytest.fixture
def costal(g, pza, renglon, compra):
    return pza_deja_de_aplicar(g, pza)


@pytest.fixture
def pedidas():
    """Las peticiones de conversión que se le hacen al almacén, de `_escuchar`."""
    return []


def _escuchar(pagina, pedidas: list) -> None:
    pagina.on(
        "request",
        lambda pedido: pedidas.append(pedido) if "/unidades/convertir/" in pedido.url else None,
    )


@pytest.fixture
def edicion(navegador, g, renglon, costal, pedidas):
    """«Editar cantidades» del cemento, abierta por el residente: el campo de su renglón y el
    selector de unidad del encabezado."""
    pagina = navegador(g.residente)
    _escuchar(pagina, pedidas)
    ruta = reverse("compras:requisicion", args=[renglon.requisicion_id])
    pagina.goto(f"{ruta}?insumo={renglon.insumo_id}&editar=1")
    expect(pagina.locator("form[data-edicion]")).to_be_visible()
    return pagina


def _del_renglon(renglon) -> tuple:
    guardado = RenglonDeRequisicion.objects.get(pk=renglon.pk)
    return (guardado.unidad_de_compra, guardado.unidad, guardado.factor, guardado.cantidad)


def _convertidas(pedidas) -> list[str]:
    """Las cantidades que «Editar cantidades» le pidió convertir al almacén, en el cuerpo de cada
    petición (una entrada sin cantidad solo pide el nombre de la unidad)."""
    return [
        entrada["cantidad"]
        for pedido in pedidas
        for entrada in pedido.post_data_json["entradas"]
        if "cantidad" in entrada
    ]


def _guardar(pagina) -> None:
    pagina.get_by_role("button", name="Guardar este insumo").click()
    expect(pagina.locator("form[data-edicion]")).to_have_count(0)


def test_al_editar_dejar_la_que_ya_no_aplica_vacia_la_cantidad_y_el_selector_no_regresa(
    edicion, renglon, pza, costal, pedidas
):
    cantidad = edicion.locator(f"#renglon-{renglon.pk} input")
    selector = edicion.locator("[data-insumo-elegido] select")
    expect(cantidad).to_have_value("12")
    expect(selector).to_have_value(str(pza.pk))
    expect(selector.locator("option:checked")).to_have_text("PZA (ya no aplica)")

    selector.select_option(str(costal.pk))

    expect(cantidad).to_have_value("")
    expect(selector).to_have_value(str(costal.pk))
    expect(edicion.locator(f"#renglon-{renglon.pk} [data-unidad-del-campo]")).to_have_text("COSTAL")
    assert cantidad.evaluate("campo => campo.required")  # pide su cantidad
    # Una petición, que solo pide el nombre de COSTAL.
    assert [p.post_data_json for p in pedidas] == [
        {"decimales": "4", "entradas": [{"a": str(costal.pk)}]}
    ]

    # Control: entre las que aplican sí convierte (0.05 COSTAL son 2.5 KG) y el selector se queda.
    cantidad.fill("0.05")
    selector.select_option("")
    expect(cantidad).to_have_value("2.5")
    assert _convertidas(pedidas) == ["0.05"]
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("0.05")
    assert _convertidas(pedidas) == ["0.05", "2.5"]

    _guardar(edicion)
    assert _del_renglon(renglon) == (costal, "COSTAL", D("50"), D("0.05"))


def test_al_editar_dejar_la_que_ya_no_aplica_y_guardar_sin_escribir_no_quita_el_renglon(
    edicion, renglon, pza, costal
):
    """El campo que la unidad vació pide su cantidad: vacío no se envía (vaciarlo a mano sí
    quitaría el renglón). Con la cantidad escrita, el renglón queda en la elegida y la que ya no
    aplica deja de ofrecerse."""
    cantidad = edicion.locator(f"#renglon-{renglon.pk} input")
    selector = edicion.locator("[data-insumo-elegido] select")
    edicion.evaluate("window.sinRecargar = true")
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("")
    expect(edicion.locator("[data-edicion] [data-resumen]")).to_have_text("1 cantidad cambiada")

    edicion.get_by_role("button", name="Guardar este insumo").click()

    expect(cantidad).to_be_focused()
    assert cantidad.evaluate("campo => campo.validity.valueMissing")
    assert edicion.evaluate("window.sinRecargar === true")  # no se envió
    assert _del_renglon(renglon) == (pza, "PZA", D("0.00672"), D("12"))

    cantidad.fill("0.05")
    _guardar(edicion)

    assert _del_renglon(renglon) == (costal, "COSTAL", D("50"), D("0.05"))
    edicion.goto(f"{edicion.url}&editar=1")
    expect(selector.locator("option")).to_have_text(["KG (de Opus)", "1 COSTAL = 50 KG"])


def test_al_editar_volver_a_la_que_ya_no_aplica_tampoco_convierte_y_conserva_su_factor(
    edicion, renglon, pza, costal, pedidas
):
    cantidad = edicion.locator(f"#renglon-{renglon.pk} input")
    selector = edicion.locator("[data-insumo-elegido] select")
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("")
    cantidad.fill("0.05")

    selector.select_option(str(pza.pk))

    expect(cantidad).to_have_value("")
    expect(selector).to_have_value(str(pza.pk))
    expect(edicion.locator(f"#renglon-{renglon.pk} [data-unidad-del-campo]")).to_have_text("PZA")
    # Solo la de COSTAL, que pidió su nombre; volver a PZA no pide nada.
    assert len(pedidas) == 1
    assert _convertidas(pedidas) == []
    cantidad.fill("15")
    _guardar(edicion)
    assert _del_renglon(renglon) == (pza, "PZA", D("0.00672"), D("15"))


def _de_la_compra(compra) -> tuple:
    guardada = CompraPrevia.objects.get(pk=compra.pk)
    return (
        guardada.unidad_de_compra,
        guardada.unidad,
        guardada.factor,
        guardada.cantidad,
        guardada.precio,
    )


@pytest.fixture
def corregir(navegador, g, compra, costal, pedidas):
    """El formulario de «Corregir» la compra previa, abierto por compras."""
    pagina = navegador(g.compras)
    _escuchar(pagina, pedidas)
    pagina.goto(reverse("compras:compra_previa", args=[compra.pk]))
    return pagina.locator("[data-captura]")


def test_corregir_dejando_la_que_ya_no_aplica_vacia_la_cantidad_y_el_precio(
    corregir, compra, pza, costal, pedidas
):
    cantidad = corregir.locator("input[name=cantidad]")
    precio = corregir.locator("input[name=precio]")
    selector = corregir.locator("select[name=unidad]")
    expect(cantidad).to_have_value("12")
    expect(precio).to_have_value("85.5")
    expect(selector).to_have_value(str(pza.pk))
    expect(selector.locator("option:checked")).to_have_text("PZA (ya no aplica)")

    selector.select_option(str(costal.pk))

    expect(cantidad).to_have_value("")
    expect(precio).to_have_value("")
    expect(selector).to_have_value(str(costal.pk))
    assert pedidas == []

    # Control: entre las que aplican sí convierte (3 COSTAL a $900 son 150 KG a $18).
    cantidad.fill("3")
    precio.fill("900")
    selector.select_option("")
    expect(cantidad).to_have_value("150")
    expect(precio).to_have_value("18")
    assert len(pedidas) == 1
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("3")
    expect(precio).to_have_value("900")

    corregir.get_by_role("button", name="Guardar").click()
    expect(corregir.page.locator("[data-mensaje]")).to_contain_text("corregida")
    assert _de_la_compra(compra) == (costal, "COSTAL", D("50"), D("3"), D("900"))


def test_corregir_sin_tocarla_la_conserva_con_su_cantidad_y_su_precio(
    corregir, compra, pza, pedidas
):
    corregir.locator("input[name=referencia]").fill("F-9")

    corregir.get_by_role("button", name="Guardar").click()

    expect(corregir.page.locator("[data-mensaje]")).to_contain_text("corregida")
    assert _de_la_compra(compra) == (pza, "PZA", D("0.00672"), D("12"), D("85.5"))
    assert pedidas == []
