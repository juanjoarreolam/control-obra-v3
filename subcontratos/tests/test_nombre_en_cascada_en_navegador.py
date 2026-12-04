"""«Elige la posición» en el celular, en Chromium (fixture `navegador`, ventana de 390 px): el
agrupador va encima de su primera partida y la página no se ensancha (spec #824, ticket #825). Los
datos son el caso base de la spec (fixtures `muro_n1` y `d1`)."""

import pytest
from django.urls import reverse

from subcontratos.tests.utiles import COLADO, FIERRO, MOLDE
from tests.navegador import CELULAR, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_en_el_celular_el_agrupador_va_encima_de_su_primera_partida(
    navegador, control, muro_n1, d1
):
    pagina = abrir(navegador, control, reverse("subcontratos:alcance", args=[d1.pk]), CELULAR)

    filas = [
        pagina.locator(f"[data-posicion='{muro_n1[n].clave}']") for n in (FIERRO, MOLDE, COLADO)
    ]
    agrupador = filas[0].locator("[data-agrupador]").bounding_box()
    fierro = filas[0].locator("[data-partida]").bounding_box()

    assert pagina.locator("[data-agrupador]").count() == 1
    assert agrupador["y"] + agrupador["height"] <= fierro["y"]
    # Las que siguen no repiten el agrupador: su partida va arriba de su fila.
    molde = filas[1].locator("[data-partida]").bounding_box()
    assert molde["y"] >= fierro["y"] + fierro["height"]
    assert ancho_de_la_pagina(pagina) <= CELULAR
