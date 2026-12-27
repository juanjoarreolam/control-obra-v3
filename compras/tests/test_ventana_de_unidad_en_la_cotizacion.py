"""La ventana «Otra unidad…» y el selector de unidad de la cotización, en Chromium (fixture
`navegador`): dar de alta una unidad desde un renglón la deja elegida en él y convierte su precio,
sin cambiar el proveedor, la fecha, las condiciones ni los precios y unidades de los demás; al
corregir, cambiar de unidad convierte el precio para que valga lo mismo (lo cuenta el servidor).

En Arboleda se pide cemento MAT-CEM (bulto) en kilo de 0.02 bulto, arena MAT-ARE en m3 y guantes
de la bolsa."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import bolsa, cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Cotizacion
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
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def guantes(g):
    return bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))


@pytest.fixture
def cemex(g):
    return proveedores.dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def por_pedir(g, cemento, arena, kilo, guantes, cemex):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("100"), unidad=kilo)
    requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)


def _renglon(pagina, clave):
    return pagina.locator(f"[data-renglon='{clave}']")


def _ventana(pagina):
    return pagina.locator("dialog[data-ventana-de-unidad]")


def test_dar_de_alta_desde_la_cotizacion_convierte_el_precio_y_deja_lo_demas(
    navegador, g, cemento, arena, kilo, guantes, cemex, por_pedir
):
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:nueva_cotizacion", args=[g.obra.pk]))
    del_cemento = _renglon(pagina, f"i{cemento.pk}")
    de_la_arena = _renglon(pagina, f"i{arena.pk}")
    de_los_guantes = _renglon(pagina, f"a{guantes.pk}")
    pagina.locator("select[name=proveedor]").select_option(str(cemex.pk))
    pagina.locator("input[name=fecha]").fill("2026-10-20")
    pagina.locator("input[name=dias_de_entrega]").fill("3")
    pagina.locator("select[name=flete]").select_option("incluido")
    pagina.locator("select[name=forma_de_pago]").select_option("credito")
    pagina.locator("input[name=dias_de_credito]").fill("30")
    pagina.locator("textarea[name=otras_condiciones]").fill("Descarga por cuenta de la obra")
    del_cemento.locator("input[name^=precio]").fill("4.25")
    de_los_guantes.locator("input[name^=precio]").fill("45")
    de_la_arena.locator("input[name^=precio]").fill("3500")

    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = _ventana(pagina)
    expect(ventana.locator("[data-ventana-insumo]")).to_have_text(arena.descripcion)
    ventana.locator("[data-ventana-nombre]").fill("PZA")
    ventana.locator("[data-ventana-factor]").fill("0.00672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    (pza,) = unidades.de(arena)
    expect(de_la_arena.locator("select")).to_have_value(str(pza.pk))
    expect(de_la_arena.locator("option:checked")).to_have_text("1 PZA = 0.00672 m3")
    # $3,500 el m3 son 3500 × 0.00672 = $23.52 la PZA.
    expect(de_la_arena.locator("input[name^=precio]")).to_have_value("23.52")
    # Lo demás, como estaba; el cemento, sin PZA: es de otra clave.
    expect(pagina.locator("select[name=proveedor]")).to_have_value(str(cemex.pk))
    expect(pagina.locator("input[name=fecha]")).to_have_value("2026-10-20")
    expect(pagina.locator("input[name=dias_de_entrega]")).to_have_value("3")
    expect(pagina.locator("select[name=flete]")).to_have_value("incluido")
    expect(pagina.locator("select[name=forma_de_pago]")).to_have_value("credito")
    expect(pagina.locator("input[name=dias_de_credito]")).to_have_value("30")
    expect(pagina.locator("textarea[name=otras_condiciones]")).to_have_value(
        "Descarga por cuenta de la obra"
    )
    expect(del_cemento.locator("select")).to_have_value(str(kilo.pk))
    expect(del_cemento.locator(f"option[value='{pza.pk}']")).to_have_count(0)
    expect(del_cemento.locator("input[name^=precio]")).to_have_value("4.25")
    expect(de_los_guantes.locator("input[name^=precio]")).to_have_value("45")

    pagina.get_by_role("button", name="Guardar cotización").click()
    pagina.wait_for_url(f"**{reverse('compras:cotizaciones', args=[g.obra.pk])}")
    cotizacion = Cotizacion.objects.get()
    assert (cotizacion.proveedor, cotizacion.fecha, cotizacion.dias_de_credito) == (
        cemex,
        datetime.date(2026, 10, 20),
        30,
    )
    assert {(r.item, r.unidad, r.precio) for r in cotizacion.renglones.all()} == {
        (cemento, "kilo", D("4.25")),
        (arena, "PZA", D("23.52")),
        (guantes, "par", D("45")),
    }


def test_al_convertir_el_precio_lo_dice_y_se_puede_dejar_el_escrito(
    navegador, g, cemento, arena, cemex, por_pedir
):
    """El papel del proveedor dice $14,100 el millar: se escribe el precio y después se elige la
    unidad. La pantalla dice en cuánto lo convirtió y «Dejar …» regresa lo escrito, ya en la unidad
    elegida."""
    millar = unidades.definir(g.compras, arena, "millar", D("1000"))
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:nueva_cotizacion", args=[g.obra.pk]))
    pagina.locator("select[name=proveedor]").select_option(str(cemex.pk))
    de_la_arena = _renglon(pagina, f"i{arena.pk}")
    precio = de_la_arena.locator("input[name^=precio]")
    aviso = de_la_arena.locator("[data-precio-convertido]")
    precio.fill("14100")
    # Control: escribir el precio no avisa nada.
    expect(aviso).to_be_hidden()

    de_la_arena.locator("select").select_option(str(millar.pk))

    expect(precio).to_have_value("14100000")
    expect(aviso).to_contain_text("Convertimos $14,100.00 por m3 a $14,100,000.00 por millar.")
    # El del cemento, que nadie cambió, no avisa.
    expect(_renglon(pagina, f"i{cemento.pk}").locator("[data-precio-convertido]")).to_be_hidden()

    aviso.get_by_role("button", name="Dejar $14,100.00").click()

    expect(precio).to_have_value("14100")
    expect(precio).to_be_focused()
    expect(aviso).to_be_hidden()
    pagina.get_by_role("button", name="Guardar cotización").click()
    pagina.wait_for_url(f"**{reverse('compras:cotizaciones', args=[g.obra.pk])}")
    renglon = Cotizacion.objects.get().renglones.get()
    assert (renglon.unidad, renglon.precio) == ("millar", D("14100"))


def test_escribir_otro_precio_quita_el_aviso_de_la_conversion(
    navegador, g, arena, cemex, por_pedir
):
    pza = unidades.definir(g.compras, arena, "PZA", D("0.00672"))
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:nueva_cotizacion", args=[g.obra.pk]))
    de_la_arena = _renglon(pagina, f"i{arena.pk}")
    precio = de_la_arena.locator("input[name^=precio]")
    aviso = de_la_arena.locator("[data-precio-convertido]")
    precio.fill("3500")
    de_la_arena.locator("select").select_option(str(pza.pk))
    expect(aviso).to_be_visible()

    precio.fill("24")

    expect(aviso).to_be_hidden()


def test_al_corregir_cambiar_de_unidad_convierte_el_precio(
    navegador, g, cemento, arena, kilo, cemex, por_pedir
):
    pza = unidades.definir(g.compras, arena, "PZA", D("0.00672"))
    cotizacion = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(cemento, D("4.25"), kilo), Precio(arena, D("100"), pza)]
    )
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:cotizacion", args=[cotizacion.pk]))
    pagina.get_by_text("Corregir", exact=True).click()
    del_cemento = _renglon(pagina, f"i{cemento.pk}")
    de_la_arena = _renglon(pagina, f"i{arena.pk}")
    precio_de_la_arena = de_la_arena.locator("input[name^=precio]")
    expect(precio_de_la_arena).to_have_value("100")

    # $100 la PZA son 100 / 0.00672 = 14,880.95238… el m3, a los 4 decimales del campo.
    de_la_arena.locator("select").select_option("")
    expect(precio_de_la_arena).to_have_value("14880.9524")
    # De regreso: 14880.9524 × 0.00672 = 100.0000001…
    de_la_arena.locator("select").select_option(str(pza.pk))
    expect(precio_de_la_arena).to_have_value("100")
    # $4.25 el kilo son 4.25 / 0.02 = $212.50 el bulto; la arena se queda como estaba.
    del_cemento.locator("select").select_option("")
    expect(del_cemento.locator("input[name^=precio]")).to_have_value("212.5")
    expect(precio_de_la_arena).to_have_value("100")
