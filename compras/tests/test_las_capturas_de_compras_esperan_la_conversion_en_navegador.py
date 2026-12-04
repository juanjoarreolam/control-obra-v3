"""El paso 4 de «Agregar por partida», la compra previa y la cotización (nueva o «Corregir») no se
envían mientras convierten la unidad, en Chromium (fixture `navegador`): junto al selector se lee
«Convirtiendo las cantidades…» (static/js/capturas.js), también en la cotización, que convierte un
precio; al llegar, se envían al primer clic con lo convertido. Dejar la unidad que ya no aplica
vacía lo escrito y no pide nada ni espera (ADR 0019).

En Arboleda el cemento gris MAT-CEM va en bulto, con «caja» (1 caja = 7 bulto): 2 caja son 14
bulto, y $1,400 la caja, $200 el bulto. Cimentación del Edificio 1 tiene 61.20204 bulto por
requisitar: 14 no pide motivo. Para la cotización, el cemento pasa a TON con «atado» (1 atado =
0.05 TON): $195 el atado son $3,900 la TON."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import cotizaciones, previas, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import CompraPrevia, Cotizacion, RenglonDeRequisicion
from compras.tests.utiles import arboleda, cemento_en_ton_con_pza, pza_deja_de_aplicar
from tests.conversion_detenida import (
    detener,
    escuchar,
    esperar,
    marcar,
    no_se_recargo,
    soltar,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CONVIRTIENDO = "Convirtiendo las cantidades…"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _aviso(pagina, insumo):
    """«Convirtiendo las cantidades…», junto al selector del insumo."""
    return pagina.locator(f"[data-selector-de-unidad='{insumo.pk}'] [data-convirtiendo-la-unidad]")


# ───── El paso 4 de «Agregar por partida» ─────


def test_el_paso_4_no_agrega_mientras_convierte_y_agrega_lo_convertido(navegador, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    pagina = navegador(g.residente)
    url = reverse("compras:agregar", args=[borrador.pk])
    pagina.goto(f"{url}?p={g.cimentacion(1).pk}&insumo={cemento.pk}")
    marcar(pagina)
    captura = pagina.locator("[data-captura]")
    selector = captura.locator("[data-selector-de-unidad] select")
    cantidad = captura.locator("input[name^=cantidad]")
    selector.select_option(str(caja.pk))
    cantidad.fill("2")
    detenidas = detener(pagina)
    selector.select_option("")
    esperar(pagina, detenidas, 1)

    pagina.get_by_role("button", name="Agregar a la requisición").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert not borrador.renglones.exists()
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(cantidad).to_have_value("14")

    pagina.get_by_role("button", name="Agregar a la requisición").click()
    pagina.wait_for_url(f"**{reverse('compras:requisicion', args=[borrador.pk])}**")
    renglon = RenglonDeRequisicion.objects.get(requisicion=borrador)
    assert (renglon.partida, renglon.unidad_de_compra, renglon.cantidad) == (
        g.cimentacion(1),
        None,
        D("14"),
    )  # no 2 bulto


# ───── La compra previa ─────


def _guardada(pagina) -> None:
    pagina.get_by_role("button", name="Guardar").click()
    expect(pagina.locator("[data-mensaje]")).to_contain_text("Compra previa de")


def _de_la_compra(compra) -> tuple:
    return (compra.unidad_de_compra, compra.unidad, compra.factor, compra.cantidad, compra.precio)


def test_la_compra_previa_no_se_guarda_mientras_convierte_y_guarda_lo_convertido(
    navegador, g, cemento, caja
):
    pagina = navegador(g.compras)
    pagina.goto(f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM")
    marcar(pagina)
    captura = pagina.locator("[data-captura]")
    selector = captura.locator("select[name=unidad]")
    selector.select_option(str(caja.pk))
    captura.locator("input[name=cantidad]").fill("2")
    captura.locator("input[name=precio]").fill("1400")
    captura.locator("input[name=fecha]").fill("2026-08-01")
    captura.locator("input[name=proveedor]").fill("Cemex")
    captura.locator("input[name=referencia]").fill("F-7")
    detenidas = detener(pagina)
    selector.select_option("")
    esperar(pagina, detenidas, 1)

    captura.get_by_role("button", name="Guardar").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert not CompraPrevia.objects.exists()
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(captura.locator("input[name=cantidad]")).to_have_value("14")
    expect(captura.locator("input[name=precio]")).to_have_value("200")

    _guardada(pagina)
    assert _de_la_compra(CompraPrevia.objects.get()) == (None, "bulto", D("1"), D("14"), D("200"))


def test_dejar_la_que_ya_no_aplica_vacia_sin_pedir_ni_esperar_y_guarda_al_primer_clic(navegador, g):
    """La compra previa de 12 PZA a $85.50, reabierta con PZA, que ya no aplica: el cemento pasó
    de TON a KG."""
    pza = cemento_en_ton_con_pza(g)
    datos = {
        "clave": "MAT-CEM",
        "cantidad": D("12"),
        "unidad": "PZA",
        "precio": D("85.5"),
        "fecha": datetime.date(2026, 8, 1),
    }
    compra = previas.guardar(g.compras, g.obra, datos)
    pza_deja_de_aplicar(g, pza)
    pagina = navegador(g.compras)
    pedidas = escuchar(pagina)
    pagina.goto(reverse("compras:compra_previa", args=[compra.pk]))
    captura = pagina.locator("[data-captura]")
    expect(captura.locator("select[name=unidad]")).to_have_value(str(pza.pk))

    captura.locator("select[name=unidad]").select_option("")

    expect(captura.locator("input[name=cantidad]")).to_have_value("")
    expect(captura.locator("input[name=precio]")).to_have_value("")
    expect(_aviso(pagina, g.insumo("MAT-CEM"))).to_be_hidden()
    assert pedidas == []
    captura.locator("input[name=cantidad]").fill("3")
    captura.locator("input[name=precio]").fill("4")
    _guardada(pagina)
    compra.refresh_from_db()
    assert _de_la_compra(compra) == (None, "KG", D("1"), D("3"), D("4"))


# ───── La cotización ─────


@pytest.fixture
def atado(g, cemento):
    """El cemento en TON, requisitado para Muros del Edificio 1, con «1 atado = 0.05 TON»."""
    cemento_en_ton_con_pza(g)
    en_ton = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], en_ton, D("1"))
    requisiciones.enviar(g.residente, requisicion)
    return unidades.definir(g.compras, en_ton, "atado", D("0.05"))


@pytest.fixture
def cemex(g):
    return proveedores.dar_de_alta(g.compras, "Cemex")


def _precio_en_el_detalle(pagina, cotizacion):
    pagina.goto(reverse("compras:cotizacion", args=[cotizacion.pk]))
    renglon = pagina.locator("[aria-labelledby=precios] tr", has_text="Cemento gris")
    return renglon.locator(".cantidad")


def _de_atado_a_ton(pagina, cemento) -> list:
    """$195 por atado en el renglón del cemento y, con la conversión detenida, «por» TON."""
    renglon = pagina.locator(f"[data-renglon='i{cemento.pk}']")
    renglon.locator("input[name^=precio]").fill("195")
    detenidas = detener(pagina)
    renglon.locator("select").select_option("")
    esperar(pagina, detenidas, 1)
    return detenidas


def test_la_cotizacion_no_se_guarda_mientras_convierte_el_precio(
    navegador, g, cemento, atado, cemex
):
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:nueva_cotizacion", args=[g.obra.pk]))
    marcar(pagina)
    pagina.locator("select[name=proveedor]").select_option(str(cemex.pk))
    pagina.locator("input[name=fecha]").fill("2026-10-20")
    renglon = pagina.locator(f"[data-renglon='i{cemento.pk}']")
    renglon.locator("select").select_option(str(atado.pk))
    detenidas = _de_atado_a_ton(pagina, cemento)

    pagina.get_by_role("button", name="Guardar cotización").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert not Cotizacion.objects.exists()
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(renglon.locator("input[name^=precio]")).to_have_value("3900")

    pagina.get_by_role("button", name="Guardar cotización").click()
    pagina.wait_for_url(f"**{reverse('compras:cotizaciones', args=[g.obra.pk])}")
    precio = _precio_en_el_detalle(pagina, Cotizacion.objects.get())
    expect(precio).to_have_text("$3,900.00 / TON")  # no $195.00 / TON


def test_la_correccion_de_la_cotizacion_no_se_guarda_mientras_convierte_el_precio(
    navegador, g, cemento, atado, cemex
):
    cotizacion = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("100"), atado)]
    )
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:cotizacion", args=[cotizacion.pk]))
    pagina.get_by_text("Corregir", exact=True).click()
    marcar(pagina)
    renglon = pagina.locator(f"[data-renglon='i{cemento.pk}']")
    expect(renglon.locator("select")).to_have_value(str(atado.pk))
    detenidas = _de_atado_a_ton(pagina, cemento)

    pagina.get_by_role("button", name="Guardar corrección").click()

    expect(_aviso(pagina, cemento)).to_have_text(CONVIRTIENDO)
    assert no_se_recargo(pagina)
    assert cotizacion.renglones.get().precio == D("100")
    soltar(pagina, detenidas[0])
    expect(_aviso(pagina, cemento)).to_be_hidden()
    expect(renglon.locator("input[name^=precio]")).to_have_value("3900")

    pagina.get_by_role("button", name="Guardar corrección").click()
    expect(pagina.locator("[data-mensaje]")).to_have_text("Cotización corregida.")
    expect(_precio_en_el_detalle(pagina, cotizacion)).to_have_text("$3,900.00 / TON")
