"""Con JavaScript, el botón de Devolver se deshabilita al enviar (spec #765, ticket #772; spec #61,
ticket #65), en Chromium (fixture `navegador`): solo si el envío salió, no si otro manejador lo
canceló, y vuelve habilitado con «Atrás». Es solo una ayuda: la garantía es el registro común del
doble envío (ADR 0032; `test_devolver_una_vez`).

Caso base de la recepción: el pedido a Cemex lleva cemento 4 bultos en Muros E1 y 6 en Muros E2
(R-1) y 5 en Muros E3 (R-2), y arena 0.8 m3 en Muros E1 (R-2), todo recibido al almacén.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda
from tests.conversion_detenida import marcar, no_se_recargo
from tests.envio_retenido import (
    correr_los_temporizadores,
    deshabilitado,
    esperar,
    retener,
    vigilar,
)
from tests.recargar_al_elegir import vuelve_de_la_cache

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

# Un manejador que cancela el envío antes que el del botón, en captura sobre el formulario, como el
# de la espera de la conversión de unidades (static/js/capturas.js); y otro que lo cancela después,
# desde el documento.
CANCELA_ANTES = (
    "() => document.querySelector('[data-enviar-una-vez]').addEventListener("
    "'submit', (evento) => evento.preventDefault(), { capture: true, once: true })"
)
CANCELA_DESPUES = (
    "() => document.addEventListener('submit', (evento) => evento.preventDefault(), { once: true })"
)


def _abrir(navegador, almacenista, recepcion):
    """La devolución de 5 bultos de cemento, capturada y sin enviar."""
    pagina = navegador(almacenista)
    pagina.goto(reverse("compras:devolver", args=[recepcion.pk]))
    cemento = pagina.locator("[data-captura]", has_text="Cemento gris")
    cemento.locator("input[type=number]").fill("5")
    pagina.get_by_label("Motivo").fill("Llegó dañado")
    return pagina


def _boton(pagina):
    return pagina.get_by_role("button", name="Registrar devolución")


_BOTON = "[data-enviar-una-vez] button[type=submit]"


def _enviar(pagina) -> None:
    """Toca el botón sin esperar a que la página se vaya: con la respuesta retenida, no se va."""
    _boton(pagina).click(no_wait_after=True)


def _quedo_registrada(pagina, recepcion) -> None:
    """La devolución de 5 bultos quedó registrada una sola vez, y la página llevó a la recepción."""
    pagina.wait_for_url(f"**{reverse('compras:recepcion', args=[recepcion.pk])}")
    (devolucion,) = recepcion.devoluciones.all()
    assert sum(r.cantidad for r in devolucion.renglones.all()) == D("5")


@pytest.mark.parametrize("cancela", [CANCELA_ANTES, CANCELA_DESPUES], ids=["antes", "despues"])
def test_si_otro_manejador_cancela_el_envio_el_boton_sigue_habilitado(
    navegador, almacenista, recepcion, cancela
):
    pagina = _abrir(navegador, almacenista, recepcion)
    marcar(pagina)
    pagina.evaluate(cancela)

    _boton(pagina).click()
    correr_los_temporizadores(pagina)

    assert no_se_recargo(pagina)  # el envío no salió: lo canceló el manejador
    expect(_boton(pagina)).to_be_enabled()
    assert not recepcion.devoluciones.exists()


def test_tras_un_envio_cancelado_el_segundo_toque_registra_la_devolucion(
    navegador, almacenista, recepcion
):
    pagina = _abrir(navegador, almacenista, recepcion)
    pagina.evaluate(CANCELA_DESPUES)
    _boton(pagina).click()
    correr_los_temporizadores(pagina)
    assert not recepcion.devoluciones.exists()

    _boton(pagina).click()

    _quedo_registrada(pagina, recepcion)


def test_con_la_respuesta_retenida_el_boton_esta_deshabilitado(navegador, almacenista, recepcion):
    pagina = _abrir(navegador, almacenista, recepcion)
    retenidos = retener(pagina)
    avisos = vigilar(pagina, _BOTON)
    assert deshabilitado(pagina, avisos, False)  # control: antes de enviar, sí se toca
    caja = _boton(pagina).bounding_box()

    _enviar(pagina)
    esperar(pagina, retenidos)

    assert deshabilitado(pagina, avisos)
    # Un segundo toque, mientras no llega la respuesta, no manda otro envío.
    pagina.mouse.click(caja["x"] + caja["width"] / 2, caja["y"] + caja["height"] / 2)
    pagina.wait_for_timeout(300)
    assert len(retenidos) == 1
    assert not recepcion.devoluciones.exists()  # el envío aún no llega al servidor
    retenidos[0].continue_()
    _quedo_registrada(pagina, recepcion)


def test_al_volver_con_atras_el_boton_vuelve_habilitado(navegador, almacenista, recepcion):
    pagina = _abrir(navegador, almacenista, recepcion)
    retenidos = retener(pagina)
    _enviar(pagina)
    esperar(pagina, retenidos)
    # Contestado sin contenido, el envío deja la página donde estaba, con el botón como lo dejó el
    # script: como la que vuelve de la caché de atrás y adelante.
    retenidos[0].fulfill(status=204)
    correr_los_temporizadores(pagina)
    assert pagina.locator(_BOTON).is_disabled()  # control: antes del aviso, sigue deshabilitado

    vuelve_de_la_cache(pagina)

    assert pagina.locator(_BOTON).is_enabled()
