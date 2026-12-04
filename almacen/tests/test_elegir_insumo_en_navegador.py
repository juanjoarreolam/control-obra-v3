"""Elegir el insumo a ajustar en el celular, en Chromium (fixture `navegador`, ventana de 390 px):
el nombre largo de un insumo se parte en renglones y no ensancha la página. El nombre es una liga
de folio, que de suyo no se parte: en la lista para elegir (`tabla--elegir`) sí, o empuja la
página de lado."""

import pytest
from django.urls import reverse

from almacen.tests.test_ajustes import _con_existencia
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests.navegador import CELULAR, abrir, ancho_de_la_pagina, dentro_de

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LARGO = "Cemento gris Portland compuesto CPC 30R en saco de 50 kg puesto en obra"


def test_en_el_celular_el_nombre_largo_de_un_insumo_se_parte_y_no_ensancha_la_pagina(navegador):
    arboleda = crear_obra()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    cemento = _con_existencia(arboleda, almacenista)
    Insumo.objects.filter(pk=cemento.pk).update(descripcion=LARGO)
    arena = _con_existencia(arboleda, almacenista, clave="MAT-ARE")
    Insumo.objects.filter(pk=arena.pk).update(descripcion="Arena")

    ruta = reverse("almacen:nuevo_ajuste", args=[arboleda.pk])
    pagina = abrir(navegador, almacenista, ruta, CELULAR)

    lista = pagina.locator("[data-insumos]")
    largo = lista.locator(f"[data-insumo='{cemento.pk}'] a.folio")
    corto = lista.locator(f"[data-insumo='{arena.pk}'] a.folio")
    # El nombre va entero, sin recortarse: lo que se busca en esta lista es el nombre.
    assert largo.inner_text() == LARGO
    assert ancho_de_la_pagina(pagina) <= CELULAR
    assert dentro_de(largo, lista)
    # Control: se parte en renglones (mide más de alto que el corto, que cabe en uno).
    assert largo.bounding_box()["height"] > 1.5 * corto.bounding_box()["height"]
