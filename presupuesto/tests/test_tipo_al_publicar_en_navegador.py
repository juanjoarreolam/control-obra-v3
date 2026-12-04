"""En Chromium (fixture `navegador`): al publicar la versión base, el nivel de lotificación se ve
solo con «Vivienda» marcada. Sin JS: lo muestra u oculta el CSS (`:has(:checked)`)."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import archivo_sintetico
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_OPCION = '[data-tipo="{}"]'


@pytest.mark.parametrize("ancho", [CELULAR, ESCRITORIO])
def test_el_nivel_se_ve_con_vivienda_y_se_oculta_con_urbanizacion(navegador, ancho):
    admin = crear_administrador()
    archivo = subir(admin, crear_obra(), "arboleda.presupuesto.json.gz", archivo_sintetico())
    pagina = abrir(navegador, admin, reverse("presupuesto:revisar", args=[archivo.pk]), ancho)

    pregunta = pagina.locator("[data-tipo-de-presupuesto]")
    nivel = pagina.locator("[data-nivel-de-lotificacion]")
    vivienda = pregunta.locator(_OPCION.format("vivienda"))
    urbanizacion = pregunta.locator(_OPCION.format("urbanizacion"))

    # Llega marcada «Vivienda» (los tres edificios son idénticos) y el nivel se ve.
    assert vivienda.locator("input").is_checked()
    assert nivel.is_visible()
    assert "Nivel 2 · 3 agrupadores" in nivel.inner_text()
    assert "sin lotes" not in nivel.inner_text().lower()

    urbanizacion.click()
    assert urbanizacion.locator("input").is_checked()
    assert not nivel.is_visible()
    # Control: la pregunta sigue a la vista; lo que se oculta es solo el nivel.
    assert pregunta.is_visible()

    vivienda.click()
    assert vivienda.locator("input").is_checked()
    assert nivel.is_visible()
