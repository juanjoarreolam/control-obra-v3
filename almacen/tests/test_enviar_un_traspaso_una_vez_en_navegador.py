"""Con JavaScript, el botón de «Enviar a otro almacén» se deshabilita al enviar solo si el envío
salió (spec #61, ticket #69), en Chromium (fixture `navegador`): mientras la app convierte la
unidad, la espera de la conversión (static/js/capturas.js) cancela el envío y el botón sigue
habilitado; al terminar la conversión, un toque envía el traspaso. Es solo una ayuda: la garantía es
el registro común del doble envío (ADR 0032; `test_enviar_un_traspaso_una_vez`).

Datos: Bosques Arboleda tiene 3 bultos de «Cemento gris», con la unidad «kilo» (1 kilo = 0.02
bulto), y los envía a Cumbres, cuyo cemento también va en bultos; Cumbres tiene 2 bultos."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import almacenes, traspasos, unidades
from almacen.tests.test_salidas import obra_con_almacen
from tests.conversion_detenida import detener, esperar, marcar, no_se_recargo, soltar
from tests.envio_retenido import correr_los_temporizadores, deshabilitado, retener, vigilar
from tests.envio_retenido import esperar as esperar_el_envio

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_BOTON = "[data-enviar-una-vez] button[type=submit]"


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cumbres():
    cumbres = obra_con_almacen("Cumbres")
    cumbres.entra("MAT-CEM", "2")
    return cumbres


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "3")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))


def _abrir(navegador, g, cemento, kilo, cumbres):
    """«Enviar a otro almacén» de Arboleda, con 50 kilo de cemento a Cumbres, sin enviar."""
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:enviar_traspaso", args=[g.obra.pk]))
    pagina.locator("select[name=almacen]").select_option(str(almacenes.de(cumbres.obra).pk))
    renglon = _renglon(pagina, cemento)
    renglon.locator("select").select_option(str(kilo.pk))
    renglon.locator("input[name^=cantidad]").fill("50")
    return pagina


def _renglon(pagina, cemento):
    return pagina.locator("tr[data-captura]").filter(
        has=pagina.locator(f"[data-selector-de-unidad='{cemento.pk}']")
    )


def _boton(pagina):
    return pagina.get_by_role("button", name="Enviar")


def test_mientras_convierte_el_boton_no_se_deshabilita_y_al_terminar_envia(
    navegador, g, cemento, kilo, cumbres
):
    pagina = _abrir(navegador, g, cemento, kilo, cumbres)
    marcar(pagina)
    detenidas = detener(pagina)
    _renglon(pagina, cemento).locator("select").select_option("")
    esperar(pagina, detenidas, 1)

    _boton(pagina).click()
    correr_los_temporizadores(pagina)

    assert no_se_recargo(pagina)  # la espera de la conversión canceló el envío
    expect(_boton(pagina)).to_be_enabled()
    assert not traspasos.en_transito(g.obra).exists()
    soltar(pagina, detenidas[0])
    expect(_renglon(pagina, cemento).locator("input[name^=cantidad]")).to_have_value("1")
    correr_los_temporizadores(pagina)
    expect(_boton(pagina)).to_be_enabled()

    _boton(pagina).click()

    pagina.wait_for_url(lambda url: "/traspasos/enviar/" not in url)
    (traspaso,) = traspasos.en_transito(g.obra)
    enviados = [(r.insumo, r.enviada, r.nombre_de_unidad) for r in traspaso.renglones.all()]
    assert enviados == [(cemento, D("1"), "bulto")]


def test_con_la_respuesta_retenida_el_boton_esta_deshabilitado(
    navegador, g, cemento, kilo, cumbres
):
    """Control: el envío que sí salió deshabilita el botón."""
    pagina = _abrir(navegador, g, cemento, kilo, cumbres)
    retenidos = retener(pagina)
    avisos = vigilar(pagina, _BOTON)
    assert deshabilitado(pagina, avisos, False)

    _boton(pagina).click(no_wait_after=True)
    esperar_el_envio(pagina, retenidos)

    assert deshabilitado(pagina, avisos)
    retenidos[0].continue_()
    pagina.wait_for_url(lambda url: "/traspasos/enviar/" not in url)
    (traspaso,) = traspasos.en_transito(g.obra)
    assert [r.enviada for r in traspaso.renglones.all()] == [D("50")]
