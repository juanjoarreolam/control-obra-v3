"""El inicio de quien no tiene nada pendiente, en Chromium (fixture `navegador`): el mensaje vacío
que es caja (`div`), no párrafo, sigue en columna, con su título arriba y su texto debajo (spec
#403, «Mensajes vacíos»: solo el párrafo se lee como una frase)."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_usuario
from tests.navegador import ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_la_caja_vacia_del_inicio_apila_su_titulo_y_su_texto_aunque_quepan_en_un_renglon(
    navegador,
):
    pagina = abrir(navegador, crear_usuario("nuevo"), reverse("inicio"), ESCRITORIO)

    caja = pagina.locator("[data-sin-pendientes]")
    titulo, texto = caja.locator("strong"), caja.locator("span")
    # Control: la caja trae su título y su texto.
    assert titulo.inner_text() == "No tienes nada pendiente."
    assert texto.inner_text().startswith("Aquí aparece lo que espera tu acción")
    arriba, debajo = titulo.bounding_box(), texto.bounding_box()
    assert debajo["y"] >= arriba["y"] + arriba["height"]
    assert debajo["x"] == arriba["x"]
