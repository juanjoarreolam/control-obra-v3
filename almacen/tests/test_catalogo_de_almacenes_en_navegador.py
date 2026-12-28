"""La pantalla de un almacén en el celular (Chromium, fixture `navegador`): la confirmación de otra
descripción cabe aunque la obra tenga un nombre largo. Lo demás: `test_catalogo_de_almacenes.py`."""

import pytest
from django.urls import reverse

from almacen import almacenes
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import crear_administrador, crear_obra
from tests.navegador import CELULAR, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.mark.parametrize("ancho", [360, CELULAR])
def test_confirmar_una_obra_de_nombre_largo_no_ensancha_la_pagina(navegador, ancho):
    etapa_1 = crear_obra("Urbanización Residencial Los Fresnos Etapa 1")
    etapa_2 = crear_obra("Urbanización Residencial Los Fresnos Etapa 2")
    _insumo(etapa_1, descripcion="Cemento gris")
    _insumo(etapa_2, descripcion="Cemento blanco")
    ruta = reverse("almacen:almacen", args=[almacenes.de(etapa_1).pk])

    pagina = abrir(navegador, crear_administrador(), f"{ruta}?conectar={etapa_2.pk}", ancho=ancho)

    confirmar = pagina.get_by_role("button", name=f"Son el mismo: conectar {etapa_2.nombre}")
    assert confirmar.is_visible()
    assert ancho_de_la_pagina(pagina) == ancho
