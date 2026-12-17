"""La tabla de la comparación por línea en «Ligar facturas al pedido», en Chromium (fixture
`navegador`, ticket #143): al marcar con la casilla, la respuesta parcial trae la tabla; desplegar
una candidata sin marcarla enseña sus líneas sin cambiar la suma, y «Ver las 12 líneas del pedido»
enseña todas, que siguen a la vista al marcar otra casilla. Los datos son los del ticket
(`compras.tests.comparacion_al_ligar`)."""

import re

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests.comparacion_al_ligar import caso
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _ruta(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def _casilla(pagina, factura):
    return pagina.locator(f"[data-candidata='{factura.pk}'] [data-casilla]")


def _a_la_vista(pagina):
    return pagina.locator("[data-lineas] [data-linea]:visible")


def _descripciones(pagina) -> list[str]:
    return _a_la_vista(pagina).locator("[data-de-linea=descripcion]").all_inner_texts()


def test_con_f4_marcada_desplegar_f2_ensena_l1_y_l2_sin_cambiar_la_suma(navegador):
    c = caso()
    pagina = abrir(navegador, c.marta, _ruta(c.pe412), LAPTOP)
    expect(_a_la_vista(pagina)).to_have_count(12)  # nada marcado: todas

    _casilla(pagina, c.f4).check()
    expect(_a_la_vista(pagina)).to_have_count(1)
    assert _descripciones(pagina) == ["Cemento gris 50 kg"]
    suma = pagina.locator("[data-suma]").inner_text()
    boton = pagina.locator("[data-ligar-marcadas]").inner_text()

    pagina.locator(f"[data-candidata='{c.f2.pk}'] [data-desplegar]").click()

    pagina.wait_for_url(re.compile(r"desplegada="))
    expect(_a_la_vista(pagina)).to_have_count(3)
    assert _descripciones(pagina) == [
        "Tubo PVC sanitario 4 pulg",
        "Codo PVC 90° 4 pulg",
        "Cemento gris 50 kg",
    ]
    expect(pagina.locator(f"[data-candidata='{c.f2.pk}'] [data-cuerpo]")).to_be_visible()
    expect(_casilla(pagina, c.f4)).to_be_checked()
    expect(_casilla(pagina, c.f2)).not_to_be_checked()
    assert pagina.locator("[data-suma]").inner_text() == suma
    assert pagina.locator("[data-ligar-marcadas]").inner_text() == boton


def test_ver_las_12_lineas_del_pedido_ensena_todas(navegador):
    c = caso()
    pagina = abrir(navegador, c.marta, _ruta(c.pe412), LAPTOP)
    _casilla(pagina, c.f4).check()
    expect(_a_la_vista(pagina)).to_have_count(1)
    ver_todas = pagina.locator("[data-ver-todas]")
    expect(ver_todas).to_have_text("Ver las 12 líneas del pedido")

    ver_todas.click()

    expect(_a_la_vista(pagina)).to_have_count(12)
    expect(pagina.locator("[data-ver-todas]")).to_have_count(0)
    expect(_casilla(pagina, c.f4)).to_be_checked()
    expect(pagina.locator("[data-lineas] [data-no-viene]:visible")).to_have_count(11)

    # Con las 12 a la vista, marcar otra casilla no vuelve a plegar la tabla.
    _casilla(pagina, c.f2).check()
    expect(pagina.locator("[data-lineas] [data-no-viene]:visible")).to_have_count(9)  # F2: L1 y L2
    expect(_a_la_vista(pagina)).to_have_count(12)
    assert "lineas=todas" in pagina.url
