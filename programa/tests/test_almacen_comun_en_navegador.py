"""La nota de la existencia que no se restó (spec #210, ticket #219), en el celular: se lee en el
insumo de la propuesta y sigue ahí al tocar «Editar cantidades», que con JavaScript cambia el
detalle sin recargar. Los datos, los de `test_almacen_comun`."""

import pytest
from django.urls import reverse

from programa.tests.test_almacen_comun import (  # noqa: F401 (los fixtures)
    NOTA,
    NOTA_DE_SUMINISTROS,
    _entran,
    _generar,
    etapa_1,
    etapa_2,
)
from tests.navegador import CELULAR, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_en_el_celular_la_nota_se_lee_y_sigue_al_editar(navegador, etapa_1, etapa_2):  # noqa: F811
    _entran(etapa_1, "50")
    propuesta = _generar(etapa_2)
    ruta = reverse("compras:requisicion", args=[propuesta.pk])
    pagina = abrir(navegador, etapa_2.residente, ruta)
    nota = pagina.locator(NOTA)
    assert not nota.is_visible()  # sin insumo elegido, el celular enseña la lista

    pagina.locator(f"[data-insumos] [data-insumo='{etapa_2.insumo('MAT-CEM').pk}']").click()
    nota.wait_for()
    assert nota.inner_text() == "Hay 50 bulto en el almacén común: no se restaron."

    pagina.locator("[data-editar-insumo]").click()
    pagina.locator("[data-guardar-insumo]").wait_for()
    assert nota.is_visible()
    assert nota.inner_text() == "Hay 50 bulto en el almacén común: no se restaron."
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_en_el_celular_suministros_dice_que_la_existencia_es_comun(
    navegador,
    etapa_1,  # noqa: F811
    etapa_2,  # noqa: F811
):
    _entran(etapa_1, "50")
    ruta = reverse("programa:suministros", args=[etapa_2.obra.pk])
    pagina = abrir(navegador, etapa_2.residente, ruta)

    assert pagina.locator(NOTA_DE_SUMINISTROS).is_visible()
    assert ancho_de_la_pagina(pagina) == CELULAR
