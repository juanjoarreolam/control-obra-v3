"""Marcar y ligar en «Pedidos por facturar» con el pedido elegido, en Chromium (fixture
`navegador`; tickets #136, #137 y #139 de la spec #129, en la barra de lo marcado desde el ticket
#161 de la spec #150): el botón con el texto de la suma («Ligar 2 facturas») es el que liga,
y envía las casillas marcadas en ese momento, con JavaScript y sin él: nunca la selección con que
se pintó la página ni una factura que se desmarcó. Es el único botón de ligar de la pantalla, y
nunca liga un conjunto distinto del que decía: si las casillas ya no son las de cuando se pintó
(sin JavaScript, o con la respuesta parcial fallida o en camino), no se liga ninguna y la pantalla
vuelve con la selección de ahora, su suma y su botón. Enter en una casilla no liga. «Revisar
estatus de las marcadas» envía las casillas por POST, y la dirección a la que vuelve lleva solo
la selección. Los datos son los del ticket #136 (`compras.tests.marcar_varias`)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.marcar_varias import encinal
from compras.views_facturas import LO_MARCADO_CAMBIO
from cuentas.tests.montos import MENOS
from tests.navegador import LAPTOP, abrir
from tests.recargar_al_elegir import elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_DE_LIGAR = re.compile(r"^Ligar\b")
_LA_PARCIAL = re.compile(r"/facturas/marcadas/")  # la respuesta parcial de las casillas


def _ruta(pedido, *marcadas) -> str:
    """La pestaña con `pedido` elegido y `marcadas`."""
    return pestana_del_pedido(pedido, [("marcada", f.pk) for f in marcadas])


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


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
    expect(pagina.locator("[data-barra] [data-renglon=falta]")).to_have_text(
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
    """Sin JavaScript nada repinta el botón al marcar: sigue diciendo lo de cuando se pintó la
    página. Al pulsarlo viajan las casillas de ahora, que no son las que decía: no liga ninguna, ni
    la que se desmarcó ni la que se marcó, y vuelve con el botón de las de ahora, que sí liga."""
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412, bv1310), LAPTOP, javascript=False)
    expect(_casilla(pagina, bv1310)).to_be_checked()
    boton = pagina.locator("[data-ligar-marcadas]")

    _casilla(pagina, bv1310).uncheck()
    _casilla(pagina, bv1311).check()
    boton.click()

    expect(_mensaje(pagina)).to_have_text(LO_MARCADO_CAMBIO)
    assert _ligadas() == set()
    expect(_casilla(pagina, bv1311)).to_be_checked()
    expect(_casilla(pagina, bv1310)).not_to_be_checked()
    expect(pagina.locator("[data-barra] [data-renglon=falta]")).to_have_text(
        "falta por facturar $11,600.00"
    )
    expect(boton).to_have_text("Ligar 1 factura")
    boton.click()

    expect(_mensaje(pagina)).to_have_text(
        "Ligaste 1 factura al PE-412: falta por facturar $11,600.00"
    )
    assert _ligadas() == {bv1311.pk}


def test_cambiar_el_filtro_de_proveedor_suelta_las_marcadas(navegador):
    """Con PE-413 elegido y BV-1321 marcada, filtrar por su proveedor abre el primero de la lista,
    PE-412: ahí BV-1321 también es candidata, y llega sin marcar y sin barra que la ligue."""
    c = encinal()
    bv1310, bv1321 = c.f("BV-1310", "BV-1321")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe413), LAPTOP)
    boton = pagina.locator("[data-ligar-marcadas]")
    _casilla(pagina, bv1321).check()
    expect(boton).to_have_text("Ligar 1 factura")

    elegir(pagina, "#proveedor", valor=str(c.pe413.proveedor_id))

    expect(pagina.locator("[data-pedido-elegido] [data-dato=folio]")).to_have_text("PE-412")
    pagina.wait_for_timeout(500)  # lo recordado se pone, si se pone, al mostrarse la página
    expect(_casilla(pagina, bv1321)).to_have_count(1)
    expect(_casilla(pagina, bv1321)).not_to_be_checked()
    expect(_botones_de_ligar(pagina)).to_have_count(0)
    # Control: en esa misma página, marcar otra sí da su barra, y solo con ella.
    _casilla(pagina, bv1310).check()
    expect(boton).to_have_text("Ligar 1 factura")
    boton.click()
    expect(_mensaje(pagina)).to_have_text(re.compile("Ligaste 1 factura al PE-412:"))
    assert _ligadas() == {bv1310.pk}


# El botón nunca liga un conjunto distinto del que decía. PE-413 con BV-1320 y BV-1322 marcadas
# queda igual; con BV-1321 además, rebasa por $5,321.00.


def _con_el_boton_que_dice_igual(navegador, c, *, javascript: bool):
    """La pestaña con PE-413 elegido que abre Tomás con BV-1320 y BV-1322 marcadas: su botón dice
    «Ligar 2 facturas (igual)»."""
    bv1320, bv1322 = c.f("BV-1320", "BV-1322")
    pagina = abrir(
        navegador, c.tomas, _ruta(c.pe413, bv1320, bv1322), LAPTOP, javascript=javascript
    )
    expect(pagina.locator("[data-ligar-marcadas]")).to_have_text("Ligar 2 facturas (igual)")
    return pagina


def _no_ligo_y_volvio_con_las_tres(pagina, c) -> None:
    """El envío se rechazó sin ligar, y la pestaña volvió con las tres marcadas y la barra con su
    suma y su botón, que las liga."""
    tres = c.f("BV-1320", "BV-1322", "BV-1321")
    expect(_mensaje(pagina)).to_have_text(LO_MARCADO_CAMBIO)
    assert _ligadas() == set()
    for factura in tres:
        expect(_casilla(pagina, factura)).to_be_checked()
    expect(pagina.locator("[data-barra] [data-renglon=falta]")).to_have_text(
        f"falta por facturar {MENOS}$5,321.00"
    )
    boton = pagina.locator("[data-ligar-marcadas]")
    expect(boton).to_have_text("Ligar 3 facturas (rebasan por $5,321.00)")
    boton.click()
    expect(_mensaje(pagina)).to_have_text("Ligaste 3 facturas al PE-413: rebasa por $5,321.00")
    assert _ligadas() == {f.pk for f in tres}


def test_sin_javascript_el_boton_que_dice_igual_no_liga_tres_que_rebasan(navegador):
    c = encinal()
    pagina = _con_el_boton_que_dice_igual(navegador, c, javascript=False)
    boton = pagina.locator("[data-ligar-marcadas]")

    _casilla(pagina, c.f("BV-1321")[0]).check()
    expect(boton).to_have_text("Ligar 2 facturas (igual)")  # nada lo repinta
    boton.click()

    _no_ligo_y_volvio_con_las_tres(pagina, c)


def test_si_la_respuesta_parcial_falla_el_boton_que_dice_igual_no_liga_tres(navegador):
    c = encinal()
    pagina = _con_el_boton_que_dice_igual(navegador, c, javascript=True)
    boton = pagina.locator("[data-ligar-marcadas]")
    pagina.route(_LA_PARCIAL, lambda ruta: ruta.abort())

    with pagina.expect_event("requestfailed", lambda peticion: _LA_PARCIAL.search(peticion.url)):
        _casilla(pagina, c.f("BV-1321")[0]).check()
    expect(boton).to_have_text("Ligar 2 facturas (igual)")  # la respuesta que lo repintaría falló
    pagina.unroute(_LA_PARCIAL)
    boton.click()

    _no_ligo_y_volvio_con_las_tres(pagina, c)


def test_con_la_respuesta_parcial_en_camino_el_boton_que_dice_igual_no_liga_tres(navegador):
    c = encinal()
    pagina = _con_el_boton_que_dice_igual(navegador, c, javascript=True)
    boton = pagina.locator("[data-ligar-marcadas]")
    detenidas = []
    pagina.route(_LA_PARCIAL, lambda ruta: detenidas.append(ruta))

    _casilla(pagina, c.f("BV-1321")[0]).check()
    expect(pagina.locator("[data-casillas].htmx-request")).to_have_count(1)
    expect(boton).to_have_text("Ligar 2 facturas (igual)")  # la respuesta aún no llega
    pagina.unroute(_LA_PARCIAL)
    boton.click()

    assert len(detenidas) == 1  # control: la petición de la suma salió y se quedó en camino
    _no_ligo_y_volvio_con_las_tres(pagina, c)


@pytest.mark.parametrize("javascript", [True, False])
def test_enter_en_una_casilla_no_liga(navegador, javascript):
    """Enter con el foco en una casilla envía el formulario sin pulsar ningún botón: compara las
    marcadas, como «Comparar las marcadas», y no liga."""
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412, bv1310), LAPTOP, javascript=javascript)
    boton = pagina.locator("[data-ligar-marcadas]")
    expect(boton).to_have_text("Ligar 1 factura")
    if not javascript:
        _casilla(pagina, bv1311).check()  # sin JavaScript, la suma llega al comparar

    with pagina.expect_navigation():
        _casilla(pagina, bv1310).press("Enter")

    assert _ligadas() == set()
    assert urlsplit(pagina.url).path == reverse("compras:facturas")
    expect(_mensaje(pagina)).to_have_count(0)
    marcadas = [bv1310] if javascript else [bv1310, bv1311]
    assert sorted(parse_qs(urlsplit(pagina.url).query)["marcada"]) == sorted(
        str(f.pk) for f in marcadas
    )
    # Control: el botón, pulsado, sí liga las que dice.
    expect(boton).to_have_text("Ligar 1 factura" if javascript else "Ligar 2 facturas")
    boton.click()
    expect(_mensaje(pagina)).to_contain_text("Ligaste")
    assert _ligadas() == {f.pk for f in marcadas}


def test_sin_javascript_comparar_las_marcadas_da_el_boton_que_las_liga(navegador):
    c = encinal()
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    pagina = abrir(navegador, c.tomas, _ruta(c.pe412), LAPTOP, javascript=False)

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
    assert parse_qs(urlsplit(pagina.url).query)["marcada"] == [str(bv1311.pk)]
    expect(_casilla(pagina, bv1311)).to_be_checked()
    assert _ligadas() == set()  # revisar no liga
