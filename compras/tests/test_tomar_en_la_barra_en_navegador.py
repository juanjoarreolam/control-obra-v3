"""«Tomar … como SKU» dentro del par de la barra desplegada, en Chromium (fixture `navegador`,
ticket #159 de la spec #150): se pulsa con la barra desplegada, la confirmación sale dentro del par
y a la vista, con la barra desplegada, y al confirmar la pestaña vuelve con la barra desplegada y el
par en verde; con JavaScript y sin él. Los datos son los comunes de la spec
(`compras.tests.ligar_en_facturas`, con las líneas 1 a 5 del PE-412 de Opus): Tomás, con el PE-412
elegido y BV-2004 marcada."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from compras.models import RenglonDePedido
from compras.tests.ligar_en_facturas import encinal, pestana_del_pedido
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _ruta(e) -> str:
    return pestana_del_pedido(e["PE-412"], [("marcada", e["BV-2004"].pk)])


def _par(pagina, numero: int):
    return pagina.locator(f"[data-barra] [data-linea-de-la-barra='{numero}'] [data-par='BV-2004']")


@pytest.mark.parametrize("javascript", [True, False])
def test_tomar_peg_1l_se_confirma_dentro_del_par_sin_cerrar_la_barra(navegador, javascript):
    e = encinal(de_opus=True)
    pagina = abrir(navegador, e.tomas, _ruta(e), LAPTOP, javascript=javascript)
    barra = pagina.locator("[data-barra]")
    barra.locator("[data-ver-comparacion]").click()
    expect(barra.locator("[data-pares]")).to_be_visible()

    _par(pagina, 5).locator("[data-tomar-sku='PEG-1L']").click()

    confirmacion = _par(pagina, 5).locator("[data-confirmar-sku]")
    expect(confirmacion).to_be_visible()
    expect(confirmacion).to_be_in_viewport()
    expect(confirmacion.locator("[data-aviso-del-sku]")).to_have_text(
        "Al confirmar, se guardará PEG-1L para Materiales del Bajío en todas las obras; "
        "el PDF del pedido cambia."
    )
    expect(barra.locator("[data-comparacion]")).to_have_attribute("open", "")
    expect(_par(pagina, 6)).to_be_visible()  # los demás pares siguen ahí

    confirmacion.locator("[data-confirmar-tomar]").click()

    expect(pagina.locator("[data-pedido-elegido] [data-mensaje]").first).to_have_text(
        "SKU de «Pegamento PVC 1 L» corregido: PEG-1L."
    )
    expect(barra.locator("[data-comparacion]")).to_have_attribute("open", "")
    expect(_par(pagina, 5).locator("[data-veredicto]")).to_have_text(
        "Coinciden SKU, cantidad y precio"
    )
    expect(_par(pagina, 5)).to_be_visible()
    expect(pagina.locator("[data-confirmar-sku]")).to_have_count(0)
    assert parse_qs(urlsplit(pagina.url).query)["barra"] == ["desplegada"]
    linea = e.lineas["PE-412"][4]
    assert RenglonDePedido.objects.get(pk=linea.pk).sku == "PEG-1L"


def test_la_linea_elegida_para_el_sku_se_conserva_y_es_la_que_se_confirma(navegador):
    e = encinal(de_opus=True)
    ruta = pestana_del_pedido(e["PE-412"], [("marcada", e["BV-2012"].pk), ("barra", "desplegada")])
    pagina = abrir(navegador, e.tomas, ruta, LAPTOP)
    no_esta = pagina.locator("[data-barra] [data-no-esta]").filter(has_text="TORNILLERÍA")
    lista = no_esta.locator("[data-lineas-sin-sku]")
    expect(lista.locator("option:checked")).to_have_text("5. Pegamento PVC 1 L")
    pedidas = []
    pagina.on("request", lambda peticion: pedidas.append(peticion.url))

    lista.select_option(label="10. Coladera de piso")
    pagina.wait_for_timeout(500)  # lo que tardaba en regresar sola a la primera

    expect(lista.locator("option:checked")).to_have_text("10. Coladera de piso")
    assert pedidas == []

    no_esta.locator("[data-tomar-sku='TOR-1']").click()

    expect(pagina.locator("[data-confirmar-sku] #tomar-sku-titulo")).to_have_text(
        "Tomar TOR-1 como SKU de «Coladera de piso»"
    )

    # Control: desmarcar una casilla sí repinta la barra.
    pagina.locator(f"[data-casillas] [name='marcada'][value='{e['BV-2012'].pk}']").uncheck()
    expect(pagina.locator("[data-barra]")).to_have_count(0)
