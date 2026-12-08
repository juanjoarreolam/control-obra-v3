"""El filtro «Cuadre» del cuadre de los pedidos en Chromium (fixture `navegador`, spec #654,
ticket #656): elegir en el selector cambia la lista sin pulsar «Ver», que no se ve; tras «Atrás»,
el selector dice lo que la página muestra. Sin JavaScript, «Ver» se ve y filtra como hoy. Los
botones que guardan no cambian: el Comparativo sigue mostrando «Elegir a Cemex».

Los pedidos, A con diferencia, B sin factura y C cuadrado, son los de `test_cuadre_al_elegir.py`."""

from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests import test_cuadre_al_elegir as base
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, a_la_vista, elegir, sin_javascript

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, almacenista, foto, admin, contabilidad, demo, rosales, tres_pedidos = (
    base.g,
    base.almacenista,
    base.foto,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
    base.tres_pedidos,
)

CUADRE = "#cuadre"


def _abrir(navegador, g, quien):
    return abrir(navegador, quien, reverse("compras:cuadre", args=[g.obra.pk]), ESCRITORIO)


def _que_salen(pagina, pedidos) -> list[str]:
    letras = {pedido.folio: letra for letra, pedido in pedidos.items()}
    folios = pagina.locator("[data-pedido]").evaluate_all(
        "renglones => renglones.map(r => r.dataset.pedido)"
    )
    return [letras[folio] for folio in folios]


def _ver(pagina):
    # El rol no ve los ocultos: se busca por su texto, que sigue en la página.
    return pagina.locator("#filtro-del-cuadre button", has_text="Ver")


def test_elegir_en_el_cuadre_cambia_la_lista_sin_pulsar_ver(
    navegador, g, contabilidad, tres_pedidos
):
    pagina = _abrir(navegador, g, contabilidad)
    assert _que_salen(pagina, tres_pedidos) == ["C", "B", "A"]

    elegir(pagina, CUADRE, etiqueta="Sin factura")
    assert _que_salen(pagina, tres_pedidos) == ["B"]
    assert parse_qs(urlsplit(pagina.url).query) == {"cuadre": ["sin_factura"]}

    elegir(pagina, CUADRE, etiqueta="Cualquiera")
    assert _que_salen(pagina, tres_pedidos) == ["A"]
    assert a_la_vista(pagina, CUADRE) == "Cualquiera"

    elegir(pagina, CUADRE, etiqueta="Todos")
    assert _que_salen(pagina, tres_pedidos) == ["C", "B", "A"]


def test_con_javascript_ver_no_se_ve(navegador, g, contabilidad, tres_pedidos):
    pagina = _abrir(navegador, g, contabilidad)

    assert _ver(pagina).count() == 1
    assert _ver(pagina).is_hidden()
    # Control: el selector sí se ve.
    assert pagina.locator(CUADRE).is_visible()


def test_tras_atras_el_selector_dice_lo_que_la_pagina_muestra(
    navegador, g, contabilidad, tres_pedidos
):
    """Al volver, el navegador devuelve el selector como se dejó («Sin factura») sobre la lista
    de todos; sin «Ver» a la vista no habría cómo corregirlo."""
    pagina = _abrir(navegador, g, contabilidad)
    elegir(pagina, CUADRE, etiqueta="Sin factura")
    assert _que_salen(pagina, tres_pedidos) == ["B"]

    pagina.go_back()

    assert _que_salen(pagina, tres_pedidos) == ["C", "B", "A"]
    expect(pagina.locator(CUADRE)).to_have_value("")
    assert a_la_vista(pagina, CUADRE) == "Todos"


def test_sin_javascript_ver_se_ve_y_filtra(navegador, g, contabilidad, tres_pedidos):
    """Lo que la prueba por HTTP no ve: que ni el CSS ni un contenedor oculto lo esconden."""
    pagina = sin_javascript(_abrir(navegador, g, contabilidad))

    pagina.locator(CUADRE).select_option(label="Sin factura")
    # Sin el script, elegir no recarga.
    pagina.wait_for_timeout(500)
    assert _que_salen(pagina, tres_pedidos) == ["C", "B", "A"]
    ver = pagina.get_by_role("button", name="Ver", exact=True)
    assert ver.is_visible()
    with pagina.expect_navigation(timeout=ESPERA):
        ver.click()

    assert _que_salen(pagina, tres_pedidos) == ["B"]


def test_el_comparativo_sigue_mostrando_elegir_a_cemex_y_en_pagos_ver_no_se_ve(
    navegador, g, contabilidad, tres_pedidos
):
    """Elegir proveedor guarda: su botón se queda. El comparativo de un insumo con dos
    cotizaciones, de Cemex y de Holcim."""
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("3"))
    requisiciones.enviar(g.residente, requisicion)
    for nombre, precio in (("Cemex", "195"), ("Holcim", "190")):
        proveedor = proveedores.obtener_o_dar_de_alta(g.compras, nombre)
        cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(cemento, D(precio))])

    comparativo = abrir(
        navegador,
        g.compras,
        reverse("compras:comparativo_de_insumo", args=[cemento.pk]),
        ESCRITORIO,
    )
    assert comparativo.get_by_role("button", name="Elegir a Cemex").is_visible()
    assert comparativo.get_by_role("button", name="Elegir a Holcim").is_visible()

    pagos = _abrir(navegador, g, contabilidad)
    assert _ver(pagos).is_hidden()
