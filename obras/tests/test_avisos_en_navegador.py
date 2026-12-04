"""Avisos en el celular, en Chromium (fixture `navegador`, ventana de 390 px): el nombre de la obra
de cada aviso se lee entero, sin recortarse (spec #403, historia 36)."""

import pytest
from django.urls import reverse

from obras import avisos
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.navegador import CELULAR, abrir, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_en_el_celular_la_obra_de_cada_aviso_se_lee_entera(navegador):
    arboleda, valle = crear_obra(), crear_obra("Valle del Sur")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    asignar(residente, "residente", valle)
    avisos.avisar(arboleda, "Compras rechazó «Cemento gris»", a=[residente])
    avisos.avisar(valle, "Llegó la varilla del pedido P-12", a=[residente])

    pagina = abrir(navegador, residente, reverse("obras:avisos"), CELULAR)

    renglones = pagina.locator("[data-aviso-recibido]")
    assert [renglones.nth(i).locator("[data-texto-del-aviso]").inner_text() for i in (0, 1)] == [
        "Llegó la varilla del pedido P-12",
        "Compras rechazó «Cemento gris»",
    ]
    obras = renglones.locator("[data-obra-del-aviso]")
    assert obras.all_inner_texts() == ["Valle del Sur", "Bosques Arboleda"]
    for i in (0, 1):
        assert not se_desborda(obras.nth(i))
