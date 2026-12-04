"""La misma unidad de compra es nombre y factor (#864), en Chromium (fixture `navegador`): en el
caso base, elegir «kilo» en «Editar cantidades» y guardar deja lo mismo que sin JavaScript
(`test_la_misma_unidad_de_compra_es_nombre_y_factor.py`): el campo del renglón del kilo viejo
viaja con lo que la pantalla pinta, y los dos renglones quedan en el kilo de hoy. También si su
campo ya no se ve (se cambió de lote), si el envío no se guardó y se repite, o si el kilo se
eligió desde la ventana «Otra unidad…».

El caso base: el kilo del cemento gris vale 0.02 bulto; el residente agrega 100 kilo en Muros del
Edificio 1; el administrador corrige el factor a 0.025; el residente agrega 100 kilo en
Cimentación del Edificio 1. «Muros» pide 4 bulto por lote."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import requisiciones
from compras.tests.utiles import (
    arboleda,
    cemento_en_el_kilo_viejo_y_el_de_hoy,
    corregir_el_factor,
    kilo_del_cemento,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def kilo(g):
    return kilo_del_cemento(g)


def _editar(navegador, g, borrador, cemento, lote=None):
    """«Editar cantidades» del cemento abierta por el residente, con «Todos los lotes» o en
    `lote`."""
    pagina = navegador(g.residente)
    en_el_lote = f"&lote={lote}" if lote is not None else ""
    ruta = reverse("compras:requisicion", args=[borrador.pk])
    pagina.goto(f"{ruta}?insumo={cemento.pk}{en_el_lote}")
    pagina.get_by_role("link", name="Editar cantidades").click()
    expect(pagina.locator("form[data-edicion]")).to_be_visible()
    return pagina


def _selector(pagina):
    return pagina.locator("[data-insumo-elegido] select")


def _campo(pagina, renglon):
    return pagina.locator(f"#renglon-{renglon.pk} input")


def _resumen(pagina):
    return pagina.locator("form[data-edicion] [data-resumen]")


def _al_lote(pagina, lote) -> None:
    pagina.locator(f'[data-lotes] [data-lote="{lote}"] a').click()
    expect(pagina.locator(f'[data-lotes] [data-lote="{lote}"]')).to_have_attribute(
        "aria-current", "true"
    )


def _guardar(pagina) -> None:
    pagina.get_by_role("button", name="Guardar este insumo").click()
    expect(pagina.locator("form[data-edicion]")).to_have_count(0)


def _guardados(*renglones) -> list[tuple]:
    """(cantidad, unidad, factor) de cada renglón, como quedó guardado."""
    for renglon in renglones:
        renglon.refresh_from_db()
    return [(r.cantidad, r.unidad, r.factor) for r in renglones]


def test_elegir_kilo_y_guardar_deja_los_dos_renglones_en_el_kilo_de_hoy(
    navegador, g, cemento, kilo
):
    borrador = requisiciones.crear(g.residente, g.obra)
    muros, cimentacion = cemento_en_el_kilo_viejo_y_el_de_hoy(g, borrador, kilo)
    pagina = _editar(navegador, g, borrador, cemento)
    expect(_selector(pagina)).to_have_value("cada")
    # Con «La de cada renglón» nada cambia.
    expect(_resumen(pagina)).to_have_text("Sin cambios")

    _selector(pagina).select_option(str(kilo.pk))

    # Los dos campos siguen diciendo 100; el del kilo viejo cuenta como cambiado.
    for renglon in (muros, cimentacion):
        expect(_campo(pagina, renglon)).to_have_value("100")
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")
    _guardar(pagina)

    total = pagina.locator(f'[data-insumos] [data-insumo="{cemento.pk}"] [data-total]')
    expect(total).to_have_text("200 kilo")
    assert _guardados(muros, cimentacion) == [
        (D("100"), "kilo", D("0.025")),
        (D("100"), "kilo", D("0.025")),
    ]


def test_con_los_dos_renglones_en_el_kilo_viejo_abre_sin_cambios_y_guardar_no_los_toca(
    navegador, g, cemento, kilo
):
    """Los dos a 0.02 y el kilo hoy a 0.025: son la misma unidad, la edición abre en «kilo» y esa
    es la unidad de arranque, no una elección."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros, cimentacion = cemento_en_el_kilo_viejo_y_el_de_hoy(
        g, borrador, kilo, cantidades=("100", "60"), corregir=False
    )
    corregir_el_factor(kilo, "0.025")

    pagina = _editar(navegador, g, borrador, cemento)

    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    expect(_resumen(pagina)).to_have_text("Sin cambios")
    _guardar(pagina)
    assert _guardados(muros, cimentacion) == [
        (D("100"), "kilo", D("0.02")),
        (D("60"), "kilo", D("0.02")),
    ]
    # Control: escribir otra cantidad sí cuenta y se guarda, en su kilo.
    pagina.get_by_role("link", name="Editar cantidades").click()
    _campo(pagina, muros).fill("120")
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")
    _guardar(pagina)
    assert _guardados(muros, cimentacion) == [
        (D("120"), "kilo", D("0.02")),
        (D("60"), "kilo", D("0.02")),
    ]


def test_volver_a_la_de_cada_renglon_no_es_elegir_una_unidad(navegador, g, cemento, kilo):
    """La edición abrió en «kilo», con los dos renglones a 0.02; mientras, otro renglón en bulto
    (en otro lote) deja al insumo sin una sola unidad, y la pantalla que pide el motivo ya ofrece
    «La de cada renglón». Elegirla no cambia ninguna: el del kilo viejo que nadie tocó no cuenta."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros, cimentacion = cemento_en_el_kilo_viejo_y_el_de_hoy(
        g, borrador, kilo, cantidades=("100", "60"), corregir=False
    )
    corregir_el_factor(kilo, "0.025")
    pagina = _editar(navegador, g, borrador, cemento, lote=muros.lote_id)
    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("3"))
    _campo(pagina, muros).fill("400")  # 8 bulto: rebasa y pide motivo
    pagina.get_by_role("button", name="Guardar este insumo").click()
    motivo = pagina.locator("[data-motivo]")
    expect(motivo).to_contain_text("Rebasa el saldo por requisitar")
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")

    _selector(pagina).select_option("cada")

    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")
    motivo.get_by_role("textbox").fill("Se cayó un muro")
    _guardar(pagina)
    assert _guardados(muros, cimentacion) == [
        (D("400"), "kilo", D("0.02")),
        (D("60"), "kilo", D("0.02")),
    ]


def test_elegir_desde_otra_unidad_el_kilo_que_ya_existe_cuenta_el_renglon_del_kilo_viejo(
    navegador, g, cemento, kilo
):
    """La ventana «Otra unidad…» elige el kilo con un «change» del selector, sin que ningún campo
    cambie de cifra ni de unidad: el resumen cuenta igual."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros, cimentacion = cemento_en_el_kilo_viejo_y_el_de_hoy(
        g, borrador, kilo, cantidades=("100", "60")
    )
    pagina = _editar(navegador, g, borrador, cemento)
    expect(_resumen(pagina)).to_have_text("Sin cambios")

    pagina.locator("[data-insumo-elegido] [data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    ventana.locator("[data-ventana-nombre]").fill("kilo")
    ventana.locator("[data-ventana-factor]").fill("0.025")
    ventana.locator("[data-ventana-agregar]").click()
    ventana.get_by_role("button", name="Elegirla").click()
    expect(ventana).to_be_hidden()

    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")
    expect(_campo(pagina, muros)).to_have_value("100")
    _guardar(pagina)
    assert _guardados(muros, cimentacion) == [
        (D("100"), "kilo", D("0.025")),
        (D("60"), "kilo", D("0.025")),
    ]


def _en_dos_lotes(g, kilo):
    """El caso base con cada renglón en su lote: (borrador, el de 100 kilo a 0.02 en Muros del
    Edificio 1, el de 60 kilo a 0.025 en Muros del Edificio 2)."""
    borrador = requisiciones.crear(g.residente, g.obra)
    viejo, de_hoy = cemento_en_el_kilo_viejo_y_el_de_hoy(
        g, borrador, kilo, de_hoy=g.muros(2), cantidades=("100", "60")
    )
    return borrador, viejo, de_hoy


def test_el_renglon_del_kilo_viejo_viaja_con_lo_que_pinta_aunque_se_cambie_de_lote(
    navegador, g, cemento, kilo
):
    borrador, viejo, de_hoy = _en_dos_lotes(g, kilo)
    pagina = _editar(navegador, g, borrador, cemento, lote=viejo.lote_id)
    _selector(pagina).select_option(str(kilo.pk))
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")

    _al_lote(pagina, de_hoy.lote_id)

    # Su campo ya no se ve, y sigue contando: viaja con los 100 que pintaba.
    expect(_campo(pagina, viejo)).to_have_count(0)
    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    expect(_campo(pagina, de_hoy)).to_have_value("60")
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")
    _guardar(pagina)
    # Sin viajar, el servidor lo habría convertido: 80 kilo.
    assert _guardados(viejo, de_hoy) == [
        (D("100"), "kilo", D("0.025")),
        (D("60"), "kilo", D("0.025")),
    ]


def test_tras_un_envio_que_no_se_guardo_el_renglon_del_kilo_viejo_de_otro_lote_viaja_de_nuevo(
    navegador, g, cemento, kilo
):
    """400 kilo en Muros del Edificio 2 son 10 bulto: rebasa y pide motivo. La pantalla que lo
    pide trae en un campo oculto el renglón del Edificio 1, y el envío con el motivo lo guarda con
    los 100 que pintaba."""
    borrador, viejo, de_hoy = _en_dos_lotes(g, kilo)
    pagina = _editar(navegador, g, borrador, cemento, lote=viejo.lote_id)
    _selector(pagina).select_option(str(kilo.pk))
    _al_lote(pagina, de_hoy.lote_id)
    _campo(pagina, de_hoy).fill("400")
    pagina.get_by_role("button", name="Guardar este insumo").click()
    motivo = pagina.locator("[data-motivo]")
    expect(motivo).to_contain_text("Rebasa el saldo por requisitar")
    assert _guardados(viejo, de_hoy) == [
        (D("100"), "kilo", D("0.02")),
        (D("60"), "kilo", D("0.025")),
    ]

    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    expect(_resumen(pagina)).to_have_text("2 cantidades cambiadas")
    motivo.get_by_role("textbox").fill("Se cayó un muro")
    _guardar(pagina)

    assert _guardados(viejo, de_hoy) == [
        (D("100"), "kilo", D("0.025")),
        (D("400"), "kilo", D("0.025")),
    ]


def test_elegir_la_unidad_renombrada_nombra_el_campo_del_renglon_viejo_con_el_nombre_de_hoy(
    navegador, g, cemento, kilo
):
    """100 kilo en Muros; el catálogo renombra la unidad a «kilogramo», con el mismo factor; 60
    kilogramo en Cimentación. Elegir «kilogramo» pasa a ella también el de Muros (lo mismo que sin
    JavaScript), y su campo la nombra; «La de cada renglón» lo regresa a la suya."""
    borrador = requisiciones.crear(g.residente, g.obra)
    (muros,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)
    unidades.renombrar(kilo.del_catalogo, "kilogramo")
    kilo.refresh_from_db()
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("60"), unidad=kilo)
    pagina = _editar(navegador, g, borrador, cemento)
    rotulo = pagina.locator(f"#renglon-{muros.pk} [data-unidad-del-campo]")
    expect(_selector(pagina)).to_have_value("cada")
    expect(rotulo).to_have_text("kilo")

    _selector(pagina).select_option(str(kilo.pk))

    expect(rotulo).to_have_text("kilogramo")
    expect(_campo(pagina, muros)).to_have_value("100")
    expect(_resumen(pagina)).to_have_text("1 cantidad cambiada")

    _selector(pagina).select_option("cada")

    expect(rotulo).to_have_text("kilo")
    expect(_resumen(pagina)).to_have_text("Sin cambios")
