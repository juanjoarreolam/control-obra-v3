"""Con JavaScript, el botón de Recibir (spec #61, ticket #72), en Chromium (fixture `navegador`):
mientras sube la foto de la remisión está deshabilitado y al terminar se habilita
(static/js/remision.js), como antes; al mandar, se deshabilita (static/js/enviar-una-vez.js). Es
solo una ayuda: la garantía es el token del formulario (`test_recibir_una_vez`).

El bucket es el doble en memoria (`archivos_en_memoria`): el navegador lo alcanza por
`pagina.route`, y la CSP de la prueba admite su origen (`tests.bucket_en_el_navegador`). La
subida se retiene hasta que la prueba la suelta, para ver la pantalla mientras sube; el envío, para
ver el botón después de mandar.

El pedido CA-1 de Arboleda trae 15 bultos de «Cemento gris» y 0.8 m3 de arena.
"""

from urllib.parse import urlparse

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests import test_recibir_una_vez as una_vez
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


@pytest.fixture
def bucket_a_la_vista(settings):
    admitir_el_bucket(settings)


# Con la navegación del envío en vuelo, los localizadores y `evaluate` esperan a que termine: la
# página misma avisa a la prueba (`botonDeshabilitado`) cuando el botón de enviar se deshabilita.
_VIGILAR_EL_BOTON = """() => {
  const boton = document.querySelector("[data-enviar-una-vez] button[type=submit]");
  new MutationObserver(() => { if (boton.disabled) { window.botonDeshabilitado(); } })
    .observe(boton, {attributes: true, attributeFilter: ["disabled"]});
}"""


def _esperar(pagina, llegados: list, cuantos: int = 1) -> None:
    """Espera a que a `llegados` lleguen `cuantos` (pedidos retenidos, avisos de la página)."""
    for _ in range(100):
        if len(llegados) >= cuantos:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantos}; llegaron {len(llegados)}.")


def _retener_el_envio(pagina, ruta: str) -> list:
    """Los envíos del formulario (POST a `ruta`) se detienen hasta que la prueba los suelte; lo
    demás pasa."""
    retenidos = []

    def retener(peticion):
        if peticion.request.method == "POST":
            retenidos.append(peticion)
        else:
            peticion.continue_()

    pagina.route(lambda direccion: urlparse(direccion).path == ruta, retener)
    return retenidos


def test_el_boton_espera_a_la_foto_y_se_deshabilita_al_mandar(
    navegador, almacenista, ca_1, archivos_en_memoria, bucket_a_la_vista
):
    pagina = navegador(almacenista)
    subidas = Retenidas()
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    ruta = reverse("compras:recibir", args=[ca_1.pk])
    pagina.goto(ruta)
    boton = pagina.get_by_role("button", name="Registrar recepción")
    estado = pagina.locator("[data-estado-foto]")
    expect(boton).to_be_enabled()  # control: antes de tomar la foto, sí se toca

    pagina.locator("[data-foto]").set_input_files(files=fotos(1, "remision"))

    _esperar(pagina, subidas.rutas)
    expect(estado).to_have_text("Subiendo la foto…")
    expect(boton).to_be_disabled()
    subidas.soltar()
    expect(estado).to_have_text("Foto lista.")
    expect(boton).to_be_enabled()

    pagina.locator("[data-captura]", has_text="Cemento gris").locator("input[type=number]").fill(
        "7"
    )
    deshabilitado = []
    pagina.expose_function("botonDeshabilitado", lambda: deshabilitado.append(True))
    pagina.evaluate(_VIGILAR_EL_BOTON)
    envios = _retener_el_envio(pagina, ruta)
    # Sin esperar la navegación, que sigue retenida.
    boton.click(no_wait_after=True)

    _esperar(pagina, envios)
    _esperar(pagina, deshabilitado)
    assert not ca_1.recepciones.exists()  # el envío sigue retenido

    # Al soltarlo, la recepción se registra.
    envios[0].continue_()
    pagina.wait_for_url(lambda direccion: urlparse(direccion).path != ruta)
    assert ca_1.recepciones.count() == 1
