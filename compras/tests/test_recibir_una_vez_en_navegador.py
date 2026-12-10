"""Con JavaScript, el botón de Recibir (spec #61, ticket #72), en Chromium (fixture `navegador`):
mientras sube la foto de la remisión está deshabilitado y al terminar se habilita
(static/js/remision.js), como antes; al mandar, se deshabilita (static/js/enviar-una-vez.js). Es
solo una ayuda: la garantía es el token del formulario (`test_recibir_una_vez`).

El bucket es el doble en memoria (`archivos_en_memoria`): el navegador lo alcanza por
`pagina.route`, y la CSP de la prueba admite su origen (`tests.bucket_en_el_navegador`). La
subida se retiene hasta que la prueba la suelta, para ver la pantalla mientras sube; el envío
(`tests.envio_retenido`), para ver el botón después de mandar.

El pedido CA-1 de Arboleda trae 15 bultos de «Cemento gris» y 0.8 m3 de arena.
"""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests import test_recibir_una_vez as una_vez
from tests import envio_retenido
from tests.bucket_en_el_navegador import (
    Retenidas,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    fotos,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_recibir_una_vez`: Arboleda, su almacenista y el pedido CA-1.
g, almacenista, cemex, robledo, ca_1 = (
    una_vez.g,
    una_vez.almacenista,
    una_vez.cemex,
    una_vez.robledo,
    una_vez.ca_1,
)

BOTON = "[data-enviar-una-vez] button[type=submit]"


@pytest.fixture
def bucket_a_la_vista(settings):
    admitir_el_bucket(settings)


def _subiendo(pagina, subidas: Retenidas) -> None:
    """Espera a que la subida de la foto llegue al bucket, donde se queda retenida."""
    for _ in range(100):
        if subidas.rutas:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError("La foto no llegó a subirse.")


def test_el_boton_espera_a_la_foto_y_se_deshabilita_al_mandar(
    navegador, almacenista, ca_1, archivos_en_memoria, bucket_a_la_vista
):
    pagina = navegador(almacenista)
    subidas = Retenidas()
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    pagina.goto(reverse("compras:recibir", args=[ca_1.pk]))
    boton = pagina.get_by_role("button", name="Registrar recepción")
    estado = pagina.locator("[data-estado-foto]")
    expect(boton).to_be_enabled()  # control: antes de tomar la foto, sí se toca

    pagina.locator("[data-foto]").set_input_files(files=fotos(1, "remision"))

    _subiendo(pagina, subidas)
    expect(estado).to_have_text("Subiendo la foto…")
    expect(boton).to_be_disabled()
    subidas.soltar()
    expect(estado).to_have_text("Foto lista.")
    expect(boton).to_be_enabled()

    pagina.locator("[data-captura]", has_text="Cemento gris").locator("input[type=number]").fill(
        "7"
    )
    avisos = envio_retenido.vigilar(pagina, BOTON)
    envios = envio_retenido.retener(pagina)
    # Sin esperar la navegación, que sigue retenida.
    boton.click(no_wait_after=True)

    envio_retenido.esperar(pagina, envios)
    assert envio_retenido.deshabilitado(pagina, avisos)
    assert not ca_1.recepciones.exists()  # el envío sigue retenido

    # Al soltarlo, la recepción se registra.
    envios[0].continue_()
    pagina.wait_for_url(lambda direccion: "/recibir/" not in direccion)
    assert ca_1.recepciones.count() == 1
