"""La barra desplegada de «Pedidos por facturar», en Chromium (fixture `navegador`, ticket
#157): «Ver comparación» la sube hasta el 70 % del alto de la ventana y arriba siguen a la vista las
facturas; desplegada, se repinta con cada casilla y sigue desplegada, con su estado en la dirección;
sin JavaScript, se despliega igual. Los datos son los comunes de la spec #150
(`compras.tests.ligar_en_facturas`): Tomás, con el PE-412 elegido."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import CELULAR, LAPTOP, abrir, en_la_ventana

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ALTO = 900  # el de la laptop del caso: la barra desplegada mide hasta el 70 %, 630 px

CINCO = ("BV-2001", "BV-2002", "BV-2003", "BV-2004", "BV-2005")


def _ruta(e, *marcadas: str) -> str:
    ruta = (
        f"{reverse('compras:facturas')}?empresa={e.encinal.pk}"
        f"&pestana=pedidos_por_facturar&pedido={e['PE-412'].pk}"
    )
    return ruta + "".join(f"&marcada={e[f].pk}" for f in marcadas)


def _casilla(pagina, e, folio: str):
    return pagina.locator(f"[data-candidata='{e[folio].pk}'] [data-casilla]")


def _alto_desplegada(pagina) -> float:
    """Del borde de arriba de los pares al de abajo de la barra: lo que mide desplegada."""
    pares = pagina.locator("[data-barra] [data-pares]").bounding_box()
    barra = pagina.locator("[data-barra]").bounding_box()
    return barra["y"] + barra["height"] - pares["y"]


def _espera_la_direccion(pagina, *, desplegada: bool) -> None:
    """Espera a que la dirección lleve `barra=desplegada` (o deje de llevarla): el script la cambia
    con el evento `toggle`, que llega después del clic."""
    pagina.wait_for_function(
        "desplegada => new URL(location.href).searchParams.get('barra') === "
        "(desplegada ? 'desplegada' : null)",
        arg=desplegada,
    )
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta.get("barra") == (["desplegada"] if desplegada else None)


def _se_ve(pagina, localizador) -> bool:
    """Lo que hay en el centro de `localizador` es suyo: no lo tapa nada."""
    return localizador.evaluate(
        """e => {
          const caja = e.getBoundingClientRect();
          const encima = document.elementFromPoint(caja.left + caja.width / 2,
                                                   caja.top + caja.height / 2);
          return e.contains(encima);
        }"""
    )


def test_ver_comparacion_sube_la_barra_hasta_630_px_con_las_facturas_arriba(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP, ALTO)
    _casilla(pagina, e, "BV-2001").check()
    barra = pagina.locator("[data-barra]")
    expect(barra.locator("[data-renglon=falta]")).to_have_text("falta por facturar $75,360.56")
    pares = barra.locator("[data-pares]")
    expect(pares).to_be_hidden()

    barra.locator("[data-ver-comparacion]").click()

    expect(pares).to_be_visible()
    assert barra.locator("[data-ver-comparacion]").inner_text() == "Ocultar comparación ▼"
    expect(pares.locator("[data-linea-de-la-barra='1'] [data-par='BV-2001']")).to_be_visible()
    assert _alto_desplegada(pagina) <= ALTO * 0.7
    assert en_la_ventana(pares).entero
    # Arriba se ven las facturas: la marcada sube sobre la barra desplegada y nada la tapa.
    fila = pagina.locator(f"[data-candidata='{e['BV-2001'].pk}']")
    fila.scroll_into_view_if_needed()
    assert en_la_ventana(fila).abajo <= en_la_ventana(pares).arriba
    assert _se_ve(pagina, fila)


def test_con_las_cinco_marcadas_no_pasa_de_630_px_y_se_recorre_por_dentro(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, *CINCO), LAPTOP, ALTO)
    barra = pagina.locator("[data-barra]")
    barra.locator("[data-ver-comparacion]").click()
    pares = barra.locator("[data-pares]")
    expect(pares).to_be_visible()

    assert _alto_desplegada(pagina) == pytest.approx(ALTO * 0.7, abs=2)
    assert pares.evaluate("e => e.scrollHeight > e.clientHeight")
    # Control: lo que no cabe se alcanza recorriendo los pares, con la cabecera pegada arriba.
    pie = pares.locator("[data-pie-del-pedido]")
    pie.scroll_into_view_if_needed()
    expect(pie).to_be_in_viewport()
    assert _se_ve(pagina, pie)


def test_desplegada_marcar_bv2006_la_deja_desplegada_con_el_par_de_la_linea_8(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, *CINCO), LAPTOP, ALTO)
    barra = pagina.locator("[data-barra]")
    barra.locator("[data-ver-comparacion]").click()
    expect(barra.locator("[data-pares]")).to_be_visible()
    _espera_la_direccion(pagina, desplegada=True)
    pagina.evaluate("window.sigueLaMisma = true")

    _casilla(pagina, e, "BV-2006").check()

    par = barra.locator("[data-linea-de-la-barra='8'] [data-par='BV-2006']")
    expect(par).to_be_visible()
    expect(par.locator("[data-veredicto]")).to_have_text(
        "Coincide el precio; el pedido no tiene SKU; no se sabe cuánto queda"
    )
    expect(barra.locator("[data-comparacion]")).to_have_attribute("open", "")
    assert pagina.evaluate("window.sigueLaMisma") is True  # no se pidió otra página

    # Plegada, sigue plegada al repintarse, y la dirección ya no la lleva.
    barra.locator("[data-ver-comparacion]").click()
    expect(barra.locator("[data-pares]")).to_be_hidden()
    _espera_la_direccion(pagina, desplegada=False)
    _casilla(pagina, e, "BV-2006").uncheck()
    # La 8 sigue, entre las que no vienen.
    expect(barra.locator("[data-linea-de-la-barra='8']")).to_have_count(1)
    expect(barra.locator("[data-pares]")).to_be_hidden()
    expect(barra.locator("[data-renglon=falta]")).to_be_visible()


def test_al_recargar_desplegada_vuelve_desplegada(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), LAPTOP, ALTO)
    pagina.locator("[data-barra] [data-ver-comparacion]").click()
    expect(pagina.locator("[data-barra] [data-pares]")).to_be_visible()
    # El script lleva el estado a la dirección cuando el navegador avisa que se abrió («toggle»,
    # después de pintarla): se espera a que lo haga, o la recarga le gana con la barra más pesada.
    expect(pagina).to_have_url(re.compile(r"[?&]barra=desplegada(&|$)"))

    pagina.reload()

    expect(pagina.locator("[data-barra] [data-pares]")).to_be_visible()


def test_desplegada_ver_sus_conceptos_de_bv2004_la_deja_desplegada(navegador):
    """«Ver comparación» se abre en el navegador, sin pedir la página: el script lleva su estado
    también a cada «Ver sus conceptos», y al plegarla lo quita."""
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), LAPTOP, ALTO)
    barra = pagina.locator("[data-barra]")
    ver_sus_conceptos = pagina.locator(f"[data-candidata='{e['BV-2004'].pk}'] [data-desplegar]")
    assert "barra=" not in ver_sus_conceptos.get_attribute("href")  # control: llega plegada
    barra.locator("[data-ver-comparacion]").click()
    expect(barra.locator("[data-pares]")).to_be_visible()
    _espera_la_direccion(pagina, desplegada=True)
    # Plegarla lo quita de las ligas, y desplegarla otra vez lo vuelve a poner.
    barra.locator("[data-ver-comparacion]").click()
    _espera_la_direccion(pagina, desplegada=False)
    assert "barra=" not in ver_sus_conceptos.get_attribute("href")
    barra.locator("[data-ver-comparacion]").click()
    _espera_la_direccion(pagina, desplegada=True)

    with pagina.expect_navigation():
        ver_sus_conceptos.click()

    bv_2004 = pagina.locator(f"[data-candidata='{e['BV-2004'].pk}']")
    expect(bv_2004.locator("[data-cuerpo]")).to_be_visible()
    expect(pagina.locator("[data-barra] [data-pares]")).to_be_visible()
    expect(_casilla(pagina, e, "BV-2001")).to_be_checked()
    consulta = parse_qs(urlsplit(pagina.url).query)
    assert consulta["barra"] == ["desplegada"]
    assert consulta["desplegada"] == [str(e["BV-2004"].pk)]


def test_sin_javascript_comparar_las_marcadas_y_la_barra_se_despliega(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP, ALTO, javascript=False)
    for folio in CINCO:
        _casilla(pagina, e, folio).check()
    with pagina.expect_navigation():
        pagina.locator("[data-comparar]").click()
    barra = pagina.locator("[data-barra]")
    pares = barra.locator("[data-pares]")
    expect(pares).to_be_hidden()

    barra.locator("[data-ver-comparacion]").click()

    expect(pares).to_be_visible()
    lineas = pares.locator("[data-lineas-que-tocan] > [data-linea-de-la-barra]")
    expect(lineas).to_have_count(7)
    assert _alto_desplegada(pagina) <= ALTO * 0.7 + 2


def test_en_el_celular_desplegada_cabe_en_la_ventana_sobre_la_navegacion_inferior(navegador):
    e = encinal()
    pagina = abrir(navegador, e.tomas, _ruta(e, "BV-2001"), CELULAR)
    barra = pagina.locator("[data-barra]")
    ligar = barra.locator("[data-ligar-marcadas]")
    ver = barra.locator("[data-ver-comparacion]")
    # Plegada, «Ver comparación» va junto a Ligar, en el segundo renglón.
    assert ver.bounding_box()["y"] == pytest.approx(ligar.bounding_box()["y"], abs=1)

    ver.click()

    pares = barra.locator("[data-pares]")
    expect(pares).to_be_visible()
    assert en_la_ventana(pares).entero
    # Cuánto mide: la hoja de #158 (`test_hoja_del_celular_en_navegador`), no el 70 %.
    navinf = pagina.get_by_role("navigation", name="Accesos", exact=True)
    caja = barra.bounding_box()
    assert caja["y"] + caja["height"] <= navinf.bounding_box()["y"]
