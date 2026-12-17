"""Marcar y ligar en «Ligar facturas al pedido», en Chromium (fixture `navegador`; tickets #136,
#137 y #139 de la spec #129): el botón con el texto de la suma («Ligar 2 facturas») es el que liga,
y envía las casillas marcadas en ese momento, con JavaScript y sin él: nunca la selección con que
se pintó la página ni una factura que se desmarcó. Es el único botón de ligar de la pantalla.
«Revisar estatus de las marcadas» envía las casillas por POST, y la dirección a la que vuelve lleva
solo la selección. Los datos son los del ticket #136 (`compras.tests.marcar_varias`)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.marcar_varias import encinal
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_DE_LIGAR = re.compile(r"^Ligar\b")


def _ruta(pedido, *marcadas) -> str:
    ruta = reverse("compras:ligar_facturas", args=[pedido.pk])
    return ruta + ("?" + "&".join(f"marcada={f.pk}" for f in marcadas) if marcadas else "")


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


def _abrir_el_grupo(pagina) -> None:
    """Sin conceptos de la factura, BV-1310 y BV-1311 van en el grupo «No se parecen a ninguna
    línea», que sale plegado si no trae ninguna marcada (#142). Se abre para marcarlas."""
    pagina.locator("[data-no-se-parecen] [data-cuantas]").click()


def _ligadas() -> set[int]:
    """Los pk de las facturas que quedaron ligadas (PE-412 abre sin ninguna)."""
    return set(
        Comprobante.objects.filter(situacion=SituacionDeLaFactura.LIGADA).values_list(
            "pk", flat=True
        )
    )


def _botones_de_ligar(pagina):
    return pagina.get_by_role("button", name=_DE_LIGAR)


def _mensaje(pagina):
    return pagina.locator("[data-mensajes] [data-mensaje]")


def test_el_boton_con_el_texto_de_la_suma_liga_las_que_se_marcaron(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP)
    _abrir_el_grupo(pagina)
    # Sin marcadas no hay nada que ligar: ningún botón de ligar.
    expect(_botones_de_ligar(pagina)).to_have_count(0)

    _casilla(pagina, bv1310).check()
    _casilla(pagina, bv1311).check()
    boton = pagina.locator("[data-ligar-marcadas]")
    expect(boton).to_have_text("Ligar 2 facturas")
    # Un solo botón de ligar: el que dice la suma.
    expect(_botones_de_ligar(pagina)).to_have_count(1)
    boton.click()

    expect(_mensaje(pagina)).to_have_text(
        "Ligaste 2 facturas al PE-412: falta por facturar $1,160.00"
    )
    assert _ligadas() == {bv1310.pk, bv1311.pk}


def test_liga_la_que_se_marco_y_no_la_que_se_desmarco(navegador):
    """Tomás llega con BV-1310 marcada en la dirección (el enlace de «Por ligar», #146), la
    desmarca y marca BV-1311."""
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412, bv1310), LAPTOP)
    expect(_casilla(pagina, bv1310)).to_be_checked()

    _casilla(pagina, bv1310).uncheck()
    _casilla(pagina, bv1311).check()
    expect(pagina.locator("[data-suma] [data-renglon=falta]")).to_have_text(
        "falta por facturar $11,600.00"
    )
    boton = pagina.locator("[data-ligar-marcadas]")
    expect(boton).to_have_text("Ligar 1 factura")
    boton.click()

    expect(_mensaje(pagina)).to_have_text(
        "Ligaste 1 factura al PE-412: falta por facturar $11,600.00"
    )
    assert _ligadas() == {bv1311.pk}  # y no BV-1310, la que venía marcada


def test_sin_javascript_liga_la_que_se_marco_y_no_la_que_se_desmarco(navegador):
    """Sin JavaScript nada repinta el botón al marcar: sigue con el texto de cuando se pintó la
    página, pero envía las casillas de ahora."""
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412, bv1310), LAPTOP, javascript=False)
    expect(_casilla(pagina, bv1310)).to_be_checked()

    _casilla(pagina, bv1310).uncheck()
    _casilla(pagina, bv1311).check()
    pagina.locator("[data-ligar-marcadas]").click()

    expect(_mensaje(pagina)).to_have_text(
        "Ligaste 1 factura al PE-412: falta por facturar $11,600.00"
    )
    assert _ligadas() == {bv1311.pk}


def test_sin_javascript_comparar_las_marcadas_da_el_boton_que_las_liga(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP, javascript=False)
    _abrir_el_grupo(pagina)

    _casilla(pagina, bv1310).check()
    _casilla(pagina, bv1311).check()
    # Sin JavaScript, el botón de ligar llega con la suma, al comparar.
    expect(_botones_de_ligar(pagina)).to_have_count(0)
    pagina.locator("[data-comparar]").click()
    boton = pagina.locator("[data-ligar-marcadas]")
    expect(boton).to_have_text("Ligar 2 facturas")
    expect(_botones_de_ligar(pagina)).to_have_count(1)
    assert _ligadas() == set()  # comparar no liga
    boton.click()

    expect(_mensaje(pagina)).to_have_text(
        "Ligaste 2 facturas al PE-412: falta por facturar $1,160.00"
    )
    assert _ligadas() == {bv1310.pk, bv1311.pk}


@pytest.mark.parametrize("javascript", [True, False])
def test_revisar_estatus_de_las_marcadas_envia_las_casillas_de_ahora(navegador, javascript):
    """El botón envía por POST, con su token contra la falsificación, las casillas marcadas en ese
    momento; la dirección a la que vuelve lleva solo la selección."""
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412, bv1310), LAPTOP, javascript=javascript)

    _casilla(pagina, bv1310).uncheck()
    _casilla(pagina, bv1311).check()
    pagina.locator("[data-revisar-marcadas]").click()

    # BV-1311 sola: con ella no empieza a restar NC-9, que también acredita a BV-1310.
    expect(_mensaje(pagina)).to_have_text("El SAT respondió por el comprobante.")
    assert parse_qs(urlsplit(pagina.url).query) == {"marcada": [str(bv1311.pk)]}
    expect(_casilla(pagina, bv1311)).to_be_checked()
    assert _ligadas() == set()  # revisar no liga
