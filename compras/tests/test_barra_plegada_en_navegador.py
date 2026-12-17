"""La barra plegada de «Pedidos por facturar», en Chromium (fixture `navegador`, ticket
#155): sale con la primera marcada, se repinta con cada casilla sin pedir la página (htmx pide la
barra al servidor; el navegador no calcula) y se va con la última. En el celular ocupa dos
renglones sobre la navegación inferior, y en la ventana baja sigue fija al pie, a diferencia de la
barra de envío. Los datos son los comunes de la spec #150 (`compras.tests.ligar_en_facturas`):
Tomás, con el PE-412 elegido."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import CELULAR, LAPTOP, abrir, en_la_ventana

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Una ventana baja de escritorio (`DESIGN.md`, «Layout»): menos de 700 px de alto.
ALTO_BAJO = 650


def _ruta(e, *marcadas: str) -> str:
    ruta = (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )
    return ruta + "".join(f"&marcada={e[f].pk}" for f in marcadas)


def _casilla(pagina, e, folio: str):
    return pagina.locator(f"[data-candidata='{e[folio].pk}'] [data-casilla]")


def test_la_barra_sale_con_la_primera_se_repinta_y_se_va_con_la_ultima(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    barra = pagina.locator("[data-barra]")
    falta = barra.locator("[data-renglon=falta]")
    expect(barra).to_have_count(0)
    pagina.evaluate("window.sigueLaMisma = true")

    _casilla(pagina, e, "BV-2001").check()
    expect(falta).to_have_text("falta por facturar $75,360.56")
    expect(barra.locator("[data-ligar-marcadas]")).to_have_text("Ligar 1 factura")

    _casilla(pagina, e, "BV-2002").check()
    expect(falta).to_have_text("falta por facturar $67,384.40")
    expect(barra.locator("[data-ligar-marcadas]")).to_have_text("Ligar 2 facturas")
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2002"].pk)])

    _casilla(pagina, e, "BV-2002").uncheck()
    expect(falta).to_have_text("falta por facturar $75,360.56")
    _casilla(pagina, e, "BV-2001").uncheck()
    expect(barra).to_have_count(0)
    assert pagina.evaluate("window.sigueLaMisma") is True  # no se pidió otra página


def test_ver_sus_conceptos_despues_de_marcar_conserva_las_marcadas(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP)
    _casilla(pagina, e, "BV-2001").check()
    expect(pagina.locator("[data-barra] [data-renglon=falta]")).to_have_text(
        "falta por facturar $75,360.56"
    )

    with pagina.expect_navigation():
        pagina.locator(f"[data-candidata='{e['BV-2003'].pk}'] [data-desplegar]").click()

    expect(_casilla(pagina, e, "BV-2001")).to_be_checked()
    expect(pagina.locator(f"[data-candidata='{e['BV-2003'].pk}'] [data-cuerpo]")).to_have_count(1)
    expect(pagina.locator("[data-barra]")).to_have_count(1)


def test_en_el_celular_la_barra_ocupa_dos_renglones_sobre_la_navegacion_inferior(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), CELULAR)
    barra = pagina.locator("[data-barra]")
    falta = barra.locator("[data-renglon=falta]")
    ligar = barra.locator("[data-ligar-marcadas]")
    expect(falta).to_have_text("falta por facturar $75,360.56")
    expect(ligar).to_have_text("Ligar 1 factura")

    # Arriba la falta, abajo Ligar: dos renglones, sin lo tenue ni Revisar estatus.
    de_la_falta, del_boton = falta.bounding_box(), ligar.bounding_box()
    assert de_la_falta["y"] + de_la_falta["height"] <= del_boton["y"]
    expect(barra.locator("[data-cuantas]")).to_be_hidden()
    expect(barra.locator("[data-revisar-marcadas]")).to_be_hidden()
    caja = barra.bounding_box()
    assert caja["height"] < 2 * (del_boton["y"] + del_boton["height"] - de_la_falta["y"])

    # Sin tapar la navegación inferior: la barra acaba antes de que ella empiece.
    navinf = pagina.get_by_role("navigation", name="Accesos", exact=True)
    assert caja["y"] + caja["height"] <= navinf.bounding_box()["y"]
    assert en_la_ventana(barra).entero


def test_en_la_ventana_baja_la_barra_sigue_fija_al_pie_al_recorrer_las_facturas(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), LAPTOP, ALTO_BAJO, barras=True)
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-renglon=falta]")).to_have_text("falta por facturar $75,360.56")
    antes = en_la_ventana(barra)
    assert antes.entero
    assert antes.abajo == pytest.approx(ALTO_BAJO - 16, abs=1)  # 1rem sobre el pie
    renglon = pagina.locator(f"[data-candidata='{e['BV-2012'].pk}']")
    donde_estaba = en_la_ventana(renglon).arriba

    pagina.mouse.move(640, 300)
    pagina.mouse.wheel(0, 400)
    pagina.wait_for_function("() => scrollY > 0")
    pagina.wait_for_timeout(200)

    # Control: las facturas sí se recorrieron con la página.
    assert en_la_ventana(renglon).arriba < donde_estaba
    despues = en_la_ventana(barra)
    assert despues.entero
    assert despues.abajo == pytest.approx(antes.abajo, abs=1)
    assert barra.evaluate("e => getComputedStyle(e).position") == "fixed"
