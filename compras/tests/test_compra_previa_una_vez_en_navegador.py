"""El botón de la compra previa nueva convive con la conversión de unidades (spec #61, ticket #71),
en Chromium (fixture `navegador`): mientras la app convierte la unidad, la espera de la conversión
(static/js/capturas.js) cancela el envío, y el botón de enviar una vez (static/js/enviar-una-vez.js)
no se queda deshabilitado; al terminar la conversión, un toque captura la compra previa.

En Arboleda el cemento gris MAT-CEM va en bulto, con «caja» (1 caja = 7 bulto): 2 caja son 14
bulto, y $1,400 la caja, $200 el bulto."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras.models import CompraPrevia
from compras.tests.utiles import arboleda
from tests.conversion_detenida import detener, esperar, marcar, no_se_recargo, soltar
from tests.envio_retenido import correr_los_temporizadores

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def caja(g):
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "caja", D("7"))


def test_mientras_convierte_el_boton_no_queda_deshabilitado_y_al_terminar_captura(
    navegador, g, caja
):
    pagina = navegador(g.compras)
    pagina.goto(f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM")
    marcar(pagina)
    captura = pagina.locator("[data-captura]")
    expect(captura).to_have_attribute("data-enviar-una-vez", "")
    selector = captura.locator("select[name=unidad]")
    selector.select_option(str(caja.pk))
    captura.locator("input[name=cantidad]").fill("2")
    captura.locator("input[name=precio]").fill("1400")
    captura.locator("input[name=fecha]").fill("2026-08-01")
    detenidas = detener(pagina)
    selector.select_option("")
    esperar(pagina, detenidas, 1)
    guardar = captura.get_by_role("button", name="Guardar")

    guardar.click()
    correr_los_temporizadores(pagina)

    assert no_se_recargo(pagina)  # el envío no salió: lo canceló la espera de la conversión
    expect(guardar).to_be_enabled()
    assert not CompraPrevia.objects.exists()
    soltar(pagina, detenidas[0])
    expect(captura.locator("input[name=cantidad]")).to_have_value("14")
    correr_los_temporizadores(pagina)
    expect(guardar).to_be_enabled()

    guardar.click()

    expect(pagina.locator("[data-mensaje]")).to_have_text(
        "Compra previa de Cemento gris capturada."
    )
    compra = CompraPrevia.objects.get()
    assert (compra.unidad_de_compra, compra.cantidad, compra.precio) == (None, D("14"), D("200"))
