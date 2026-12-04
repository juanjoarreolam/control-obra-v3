"""Las emergentes que se repiten por renglón, en Chromium (fixture `navegador`): el «Cancelar
renglón» de cada renglón del lote elegido de la requisición enviada (#646) se anuncia como
diálogo con su título y, de descripción, el insumo y la partida a la que se carga. Cerrada
no se anuncia, y se sigue cerrando como emergente: con «Volver» y con Escape.

La requisición del residente, ya enviada: el cemento MAT-CEM dos veces en el edificio 1, 3 bultos
para sus muros y 2 para su cimentación. Los dos diálogos se llaman igual; la partida los
distingue. (Hasta #633 lo vigilaba el «Cambiar» de la requisición sin enviar, que ya no está.)"""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda
from tests.navegador import CELULAR, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_el_cancelar_de_cada_renglon_es_un_dialogo_con_su_insumo_y_su_partida(navegador):
    g = arboleda()
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("3"))
    (del_2,) = requisiciones.agregar(requisicion, [g.cimentacion(1)], cemento, D("2"))
    requisiciones.enviar(g.residente, requisicion)
    # Los dos, en el lote del Edificio 1 del cemento (#646).
    ruta = reverse("compras:requisicion", args=[requisicion.pk])
    ruta += f"?insumo={cemento.pk}&lote={del_1.lote_id}"
    pagina = abrir(navegador, g.residente, ruta, CELULAR)
    dialogos = pagina.get_by_role("dialog")

    def abrir_cancelar(renglon):
        boton = pagina.locator(f"#renglon-{renglon.pk}").get_by_role(
            "button", name="Cancelar renglón"
        )
        boton.click()

    expect(dialogos).to_have_count(0)
    for renglon in (del_1, del_2):
        abrir_cancelar(renglon)
        # Uno solo, el de este renglón, con el título y la partida suyos.
        expect(dialogos).to_have_count(1)
        expect(dialogos).to_have_id(f"cancelar-renglon-{renglon.pk}")
        expect(dialogos).to_have_accessible_name("Cancelar renglón")
        expect(dialogos).to_have_accessible_description(f"Cemento gris · {renglon.cargado_a}")
        dialogos.get_by_role("button", name="Volver").click()
        expect(dialogos).to_have_count(0)
    # Control: las dos partidas se leen distinto, así que cada diálogo tomó la suya.
    assert del_1.cargado_a != del_2.cargado_a

    abrir_cancelar(del_1)
    expect(dialogos).to_have_count(1)
    pagina.keyboard.press("Escape")
    expect(dialogos).to_have_count(0)
