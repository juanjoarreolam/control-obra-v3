"""Con JavaScript, el botón de Devolver se deshabilita al enviar (spec #765, ticket #772), en
Chromium (fixture `navegador`): es solo una ayuda; la garantía es el token de un solo uso del
formulario (`test_devolver_una_vez`).

Caso base de la recepción: el pedido a Cemex lleva cemento 4 bultos en Muros E1 y 6 en Muros E2
(R-1) y 5 en Muros E3 (R-2), y arena 0.8 m3 en Muros E1 (R-2), todo recibido al almacén.
"""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

# La página se queda donde está al enviar, para ver el botón después del envío: con el envío en
# vuelo, Playwright espera la navegación antes de leer la página.
_QUEDARSE = (
    "() => document.querySelector('[data-enviar-una-vez]')"
    ".addEventListener('submit', (evento) => evento.preventDefault())"
)


def test_al_registrar_la_devolucion_el_boton_se_deshabilita(navegador, almacenista, recepcion):
    pagina = navegador(almacenista)
    pagina.goto(reverse("compras:devolver", args=[recepcion.pk]))
    boton = pagina.get_by_role("button", name="Registrar devolución")
    cemento = pagina.locator("[data-captura]", has_text="Cemento gris")
    cemento.locator("input[type=number]").fill("5")
    pagina.get_by_label("Motivo").fill("Llegó dañado")
    pagina.evaluate(_QUEDARSE)
    expect(boton).to_be_enabled()  # control: antes de enviar, sí se toca

    boton.click()

    expect(boton).to_be_disabled()
    assert not recepcion.devoluciones.exists()  # el envío no salió: lo detuvo la prueba
