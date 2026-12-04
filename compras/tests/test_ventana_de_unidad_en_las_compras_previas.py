"""La ventana «Otra unidad…» y el selector de unidad de la compra previa, en Chromium (fixture
`navegador`): dar de alta una unidad desde la captura la deja elegida y convierte la cantidad y
el precio, sin cambiar la fecha, el proveedor, la referencia ni la partida; al corregir, cambiar
de unidad convierte las dos para que valgan lo mismo (lo cuenta el servidor).

En Arboleda, el cemento MAT-CEM (bulto) tiene el kilo de 0.02 bulto y el costal de 0.5 bulto; la
arena MAT-ARE va en m3."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import previas
from compras.models import CompraPrevia
from compras.tests.utiles import arboleda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


def test_dar_de_alta_desde_la_captura_convierte_la_cantidad_y_el_precio_y_deja_lo_demas(
    navegador, g
):
    arena = g.insumo("MAT-ARE")
    muros = g.muros(1)
    pagina = navegador(g.compras)
    pagina.goto(f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-ARE")
    captura = pagina.locator("[data-captura]")
    captura.locator("input[name=cantidad]").fill("1.5")
    captura.locator("input[name=precio]").fill("3500")
    captura.locator("input[name=fecha]").fill("2026-08-01")
    captura.locator("input[name=proveedor]").fill("Cemex")
    captura.locator("input[name=referencia]").fill("F-7")
    captura.locator("select[name=partida]").select_option(str(muros.pk))

    captura.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana.locator("[data-ventana-insumo]")).to_have_text(arena.descripcion)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    (pza,) = unidades.de(arena)
    expect(captura.locator("select[name=unidad]")).to_have_value(str(pza.pk))
    expect(captura.locator("select[name=unidad] option:checked")).to_have_text("1 PZA = 0.00672 m3")
    # 1.5 m3 son 1.5 / 0.00672 = 223.21428571428… PZA, a los 10 decimales del campo; $3,500 el
    # m3 son 3500 × 0.00672 = $23.52 la PZA.
    expect(captura.locator("input[name=cantidad]")).to_have_value("223.2142857143")
    expect(captura.locator("input[name=precio]")).to_have_value("23.52")
    # Lo demás, como estaba.
    expect(captura.locator("input[name=fecha]")).to_have_value("2026-08-01")
    expect(captura.locator("input[name=proveedor]")).to_have_value("Cemex")
    expect(captura.locator("input[name=referencia]")).to_have_value("F-7")
    expect(captura.locator("select[name=partida]")).to_have_value(str(muros.pk))

    captura.get_by_role("button", name="Guardar").click()
    pagina.wait_for_url(f"**{reverse('compras:previas', args=[g.obra.pk])}")
    compra = CompraPrevia.objects.get()
    assert (compra.insumo, compra.unidad_de_compra, compra.partida) == (arena, pza, muros)
    assert (compra.cantidad, compra.precio) == (D("223.2142857143"), D("23.52"))
    assert (compra.fecha, compra.proveedor.nombre, compra.referencia) == (
        datetime.date(2026, 8, 1),
        "Cemex",
        "F-7",
    )


def test_al_corregir_cambiar_de_unidad_convierte_la_cantidad_y_el_precio(navegador, g):
    cemento = g.insumo("MAT-CEM")
    unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    costal = unidades.definir(g.compras, cemento, "costal", D("0.5"))
    compra = previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": D("250"),
            "unidad": "kilo",
            "precio": D("4.25"),
            "fecha": datetime.date(2026, 8, 1),
        },
    )
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:compra_previa", args=[compra.pk]))
    captura = pagina.locator("[data-captura]")
    selector = captura.locator("select[name=unidad]")
    cantidad = captura.locator("input[name=cantidad]")
    precio = captura.locator("input[name=precio]")
    expect(cantidad).to_have_value("250")
    expect(precio).to_have_value("4.25")

    # 250 kilo de 0.02 bulto son 5 bulto; $4.25 el kilo son 4.25 / 0.02 = $212.50 el bulto.
    selector.select_option("")
    expect(cantidad).to_have_value("5")
    expect(precio).to_have_value("212.5")
    # 5 bulto son 10 costales de 0.5 bulto; $212.50 el bulto son $106.25 el costal.
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("10")
    expect(precio).to_have_value("106.25")
