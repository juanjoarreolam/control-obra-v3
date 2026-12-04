"""«Ver en» de Existencias sin JavaScript (spec #654, ticket #662): el formulario de los
selectores llega marcado para `static/js/recargar-al-elegir.js`, cada renglón con su «Ver» sin
ocultar (es del formulario por el atributo `form`, como su selector) y pedir la página con una
unidad la muestra en ella, como hoy. Con JavaScript, elegir basta: lo vigila
`test_ver_en_al_elegir_en_navegador.py`.

El cemento tiene 2.5 ton y la unidad «saco» de 0.05 ton; la arena, 12 m³ y la unidad «camión»
de 6 m³. Los dos entraron en su unidad de Opus: arrancan en ella."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, unidades
from almacen.forms import VER_EN
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, texto
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db


@dataclass
class Existencias:
    obra: object
    almacenista: object
    cemento: object
    arena: object
    saco: object
    camion: object

    @property
    def url(self) -> str:
        return reverse("almacen:existencias", args=[self.obra.pk])


def existencias() -> Existencias:
    obra = crear_obra()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", obra)
    cemento = _insumo(obra, "MAT-CEM", "ton")
    arena = _insumo(obra, "MAT-ARE", "m³")
    for insumo, cantidad in ((cemento, "2.5"), (arena, "12")):
        libro.registrar_entrada(
            insumo, Cantidad(D(cantidad)), costo_unitario=D("400"), origen=obra, quien=almacenista
        )
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    camion = unidades.definir(almacenista, arena, "camión", D("6"))
    return Existencias(obra, almacenista, cemento, arena, saco, camion)


@pytest.fixture
def d():
    return existencias()


def _renglon(html: str, insumo) -> str:
    return elemento(html, f"[data-existencia='{insumo.pk}']")


def _cantidades(html: str, insumo) -> str:
    """La existencia como se lee en su renglón: «2.5 ton · 50 saco»."""
    return texto(elemento(_renglon(html, insumo), "[data-cantidades]"))


def test_cada_renglon_trae_su_ver_sin_ocultar_del_formulario_marcado(client, d):
    client.force_login(d.almacenista)

    html = client.get(d.url).text

    # El formulario marcado es el de «Ver en», y sus botones son un «Ver» por renglón, a la vista.
    assert elemento(html, f"[{MARCA}]") == elemento(html, f"#{VER_EN}")
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])] * 2
    assert carga_el_script(html)
    # Cada «Ver» está en su renglón y regresa la página a él.
    for insumo in (d.arena, d.cemento):
        assert f'formaction="#insumo-{insumo.pk}"' in _renglon(html, insumo)
    # Control: los renglones son los de los dos, en su unidad de Opus.
    assert (_cantidades(html, d.cemento), _cantidades(html, d.arena)) == ("2.5 ton", "12 m³")


def test_sin_javascript_pedir_la_pagina_con_el_cemento_en_saco_lo_muestra_en_saco(client, d):
    client.force_login(d.almacenista)

    html = client.get(d.url, {f"u-{d.cemento.pk}": d.saco.pk, f"u-{d.arena.pk}": ""}).text

    assert _cantidades(html, d.cemento) == "2.5 ton · 50 saco"
    assert _cantidades(html, d.arena) == "12 m³"
