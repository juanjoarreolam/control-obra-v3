"""La barra plegada de «Pedidos por facturar», en Chromium (fixture `navegador`, ticket
#155): sale con la primera marcada, se repinta con cada casilla sin pedir la página (htmx pide la
barra al servidor; el navegador no calcula) y se va con la última. En el celular ocupa dos
renglones sobre la navegación inferior, y en la ventana baja sigue fija al pie, a diferencia de la
barra de envío. Los datos son los comunes de la spec #150 (`compras.tests.ligar_en_facturas`):
Tomás, con el PE-412 elegido; los de lo que deja de contar, los de `tests.pagos_por_factura`."""

import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from compras.tests.ligar_en_facturas import encinal, pestana_del_pedido
from tests.navegador import CELULAR, LAPTOP, abrir, en_la_ventana
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Una ventana baja de escritorio (`DESIGN.md`, «Layout»): menos de 700 px de alto.
ALTO_BAJO = 650


def _ruta(e, *marcadas: str) -> str:
    return pestana_del_pedido(e["PE-412"], [("marcada", e[f].pk) for f in marcadas])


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


@pytest.mark.parametrize(
    ("pedido", "dice"),
    [
        ("PE-15", "F-501 deja de contar: la sustituye F-502"),
        ("PE-11", "F-501, del PE-15, deja de contar: la sustituye F-502"),
    ],
    ids=["del_mismo_pedido", "de_otro_pedido"],
)
def test_lo_que_deja_de_contar_se_ve_en_el_celular_y_en_el_escritorio(
    navegador, archivos_en_memoria, pedido, dice
):
    """F-502 sustituye a F-501, ligada al PE-15: marcada para él o para otro pedido, la barra lo
    avisa antes de ligar, plegada y desplegada. Lo tenue sigue solo en el escritorio."""
    c = DatosComunes(archivos_en_memoria)
    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    ruta = pestana_del_pedido(c[pedido], [("marcada", f502.pk)])

    for ancho in (CELULAR, LAPTOP):  # el escritorio, de control
        pagina = abrir(navegador, c.tomas, ruta, ancho)
        barra = pagina.locator("[data-barra]")
        aviso = barra.locator("[data-deja-de-contar]")
        expect(aviso).to_have_text(dice)
        expect(aviso).to_be_visible()
        assert en_la_ventana(aviso).entero
        assert en_la_ventana(barra).entero
        expect(barra.locator("[data-cuantas]")).to_be_visible(visible=ancho == LAPTOP)
        barra.locator("[data-ver-comparacion]").click()
        expect(barra.locator("[data-comparacion]")).to_have_attribute("open", "")
        expect(aviso).to_be_visible()
        assert en_la_ventana(aviso).entero


def test_con_dos_avisos_la_barra_no_tapa_lo_ultimo_de_la_pantalla(navegador, archivos_en_memoria):
    """Los avisos hacen más alta la barra: al llegar al final de la página, «Desligar» de la última
    ligada queda arriba de ella."""
    c = DatosComunes(archivos_en_memoria)
    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    f202 = c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=datetime.date(2026, 12, 9))
    ruta = pestana_del_pedido(c["PE-11"], [("marcada", f.pk) for f in (f502, f202)])
    pagina = abrir(navegador, c.tomas, ruta, CELULAR, 600)
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-deja-de-contar]")).to_have_count(2)
    desligar = pagina.get_by_text("Desligar", exact=True)
    assert not en_la_ventana(desligar).asoma  # control: hay que recorrer la página para verlo

    pagina.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
    pagina.wait_for_function("() => scrollY > 0")

    assert en_la_ventana(desligar).asoma
    assert en_la_ventana(desligar).abajo <= en_la_ventana(barra).arriba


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
