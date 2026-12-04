"""«Quitar el insumo» en Chromium (fixture `navegador`, #636): la confirmación se abre como
diálogo con lo que se va, «Volver» la cierra sin quitar nada y confirmar quita el insumo. Lo que
dice y lo que quita, sin JavaScript: `test_quitar_el_insumo.py`, con su mismo borrador."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.test_quitar_el_insumo import _borrador
from compras.tests.utiles import arboleda
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_volver_cierra_la_confirmacion_sin_quitar_nada_y_confirmar_quita_el_insumo(navegador):
    g = arboleda()
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    ruta = f"{reverse('compras:requisicion', args=[borrador.pk])}?insumo={cemento.pk}"
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)
    dialogos = pagina.get_by_role("dialog")
    quitar = pagina.locator("[data-insumo-elegido]").get_by_role("button", name="Quitar el insumo")
    expect(dialogos).to_have_count(0)

    quitar.click()

    expect(dialogos).to_have_count(1)
    expect(dialogos).to_have_accessible_name("Quitar Cemento gris")
    expect(dialogos).to_have_accessible_description("Se quitan sus 3 renglones, de 2 lotes.")
    pagina.evaluate("window.sinRecargar = true")
    dialogos.get_by_role("button", name="Volver").click()
    expect(dialogos).to_have_count(0)
    assert pagina.evaluate("window.sinRecargar === true")
    assert borrador.renglones.filter(insumo=cemento).count() == 3

    # Control: confirmar sí lo quita.
    quitar.click()
    dialogos.get_by_role("button", name="Quitar el insumo").click()
    expect(pagina.locator("[data-mensajes]")).to_have_text("Cemento gris quitado: 3 renglones.")
    assert not borrador.renglones.filter(insumo=cemento).exists()
    assert borrador.renglones.count() == 1
