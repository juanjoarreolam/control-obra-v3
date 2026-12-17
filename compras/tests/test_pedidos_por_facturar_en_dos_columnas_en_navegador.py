"""«Pedidos por facturar» en dos columnas, en Chromium (fixture `navegador`, ticket #152): por
debajo de 64rem la lista va arriba, a todo el ancho, y el pedido elegido debajo, como en «Por
ligar»; desde 64rem, lado a lado. Los datos son los comunes de la spec #150
(`compras.tests.ligar_en_facturas`): Tomás, en la pestaña de Constructora Encinal, con el PE-98
elegido por ser el primero."""

import pytest
from django.urls import reverse

from compras.tests.ligar_en_facturas import encinal
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _pestana(navegador, ancho: int):
    e = encinal()
    ruta = f"{reverse('compras:facturas')}?empresa={e.encinal.pk}&pestana=pedidos_por_facturar"
    pagina = abrir(navegador, e.tomas, ruta, ancho)
    lista = pagina.locator("[data-pedidos-por-facturar]")
    elegido = pagina.locator("[data-pedido-elegido]")
    assert elegido.locator("[data-dato=folio]").inner_text() == "PE-98"
    return pagina, lista.bounding_box(), elegido.bounding_box()


def test_en_el_celular_la_lista_va_arriba_a_todo_el_ancho_y_el_pedido_debajo(navegador):
    pagina, lista, elegido = _pestana(navegador, CELULAR)

    assert lista["y"] + lista["height"] <= elegido["y"]
    assert lista["x"] == 0
    assert lista["width"] == CELULAR
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_en_la_laptop_la_lista_y_el_pedido_van_lado_a_lado(navegador):
    """El control: desde 64rem, el pedido elegido va a la derecha de la lista, a su altura."""
    pagina, lista, elegido = _pestana(navegador, LAPTOP)

    assert lista["x"] + lista["width"] <= elegido["x"]
    assert abs(lista["y"] - elegido["y"]) < 1
    assert ancho_de_la_pagina(pagina) == LAPTOP
