"""«Tomar <número de identificación> como SKU» en la barra desplegada de «Pedidos por facturar», en
Chromium (fixture `navegador`; ticket #145 de la spec #129, en la barra desde los tickets #159 y
#161 de la spec #150): lo que se marca entre pulsar «Tomar» y «Confirmar» no se pierde, sin
JavaScript. Con JavaScript, marcar otra repinta la barra (su respuesta parcial) y la confirmación se
cierra: se vuelve a pulsar «Tomar». «Confirmar» y «Cancelar» envían las casillas de ese momento. Los
datos son los de `compras.tests.sku_al_ligar`: Marta abre el PE-412 con BV-1321 marcada."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from compras.insumo_del_pedido import lineas_de_varios
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.sku_al_ligar import caso
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


def _marcadas(pagina) -> list[str]:
    return parse_qs(urlsplit(pagina.url).query).get("marcada", [])


def _con_la_confirmacion_y_otra_marcada(navegador, c, *, javascript: bool):
    """Marta abre el PE-412 con BV-1321 marcada, pulsa «Tomar TUB-PVC-4 como SKU» en L1 y,
    con la confirmación a la vista, marca también BV-1323."""
    bv1321, bv1323 = c.facturas["BV-1321"], c.facturas["BV-1323"]
    ruta = pestana_del_pedido(c.pedido, [("marcada", bv1321.pk), ("barra", "desplegada")])
    pagina = abrir(navegador, c.marta, ruta, LAPTOP, javascript=javascript)
    claves = [x.clave for x in lineas_de_varios([c.pedido])[c.pedido.pk].lineas]
    l1 = claves.index(c.lineas["L1"]) + 1
    pagina.locator(f"[data-linea-de-la-barra='{l1}'] [data-tomar-sku='TUB-PVC-4']").click()
    expect(pagina.locator("[data-confirmar-sku]")).to_have_count(1)
    assert _marcadas(pagina) == [str(bv1321.pk)]  # control: la dirección trae una sola
    _casilla(pagina, bv1323).check()
    expect(pagina.locator("[data-confirmar-sku]")).to_have_count(1)  # sigue a la vista
    return pagina


def test_lo_que_se_marca_entre_tomar_y_confirmar_vuelve_marcado(navegador):
    c = caso()
    bv1321, bv1323 = c.facturas["BV-1321"], c.facturas["BV-1323"]
    pagina = _con_la_confirmacion_y_otra_marcada(navegador, c, javascript=False)

    pagina.locator("[data-confirmar-tomar]").click()

    expect(pagina.locator("[data-mensajes] [data-mensaje]").first).to_be_visible()
    assert c.sku("L1") == {"TUB-PVC-4"}  # control: el SKU sí se tomó
    assert sorted(_marcadas(pagina)) == sorted([str(bv1321.pk), str(bv1323.pk)])
    expect(_casilla(pagina, bv1321)).to_be_checked()
    expect(_casilla(pagina, bv1323)).to_be_checked()
    expect(pagina.locator("[data-ligar-marcadas]")).to_contain_text("Ligar 2 facturas")
    expect(pagina.locator("[data-confirmar-sku]")).to_have_count(0)


def test_lo_que_se_marca_entre_tomar_y_cancelar_vuelve_marcado(navegador):
    c = caso()
    bv1321, bv1323 = c.facturas["BV-1321"], c.facturas["BV-1323"]
    pagina = _con_la_confirmacion_y_otra_marcada(navegador, c, javascript=False)

    pagina.locator("[data-confirmar-sku] [data-cancelar]").click()

    expect(pagina.locator("[data-confirmar-sku]")).to_have_count(0)
    assert c.sku("L1") == {""}  # no se tomó
    assert sorted(_marcadas(pagina)) == sorted([str(bv1321.pk), str(bv1323.pk)])
    expect(_casilla(pagina, bv1323)).to_be_checked()
    expect(pagina.locator("[data-ligar-marcadas]")).to_contain_text("Ligar 2 facturas")
