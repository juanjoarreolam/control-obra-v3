"""En las capturas por renglón del almacén, el nombre de cada campo dice de qué insumo es
(`aria-label`): se oye con el lector de pantalla y se pide por voz. Empieza con el texto que se
ve, que no cambia. Existencias («Ver en»), «Enviar a otro almacén» y recibir un traspaso."""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from almacen import traspasos, unidades
from almacen.tests.test_salidas import obra_con_almacen

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def insumos(g):
    """Cemento (en bulto o en costal) y arena (en m3) con existencia en Arboleda."""
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "3")
    assert cemento.descripcion != arena.descripcion
    unidades.definir(g.almacenista, cemento, "costal", D("0.5"))
    return cemento, arena


def _campo(html: str, nombre: str) -> tuple[str, str]:
    """Del campo de ese nombre: el texto de su etiqueta, el que se ve, y su `aria-label`."""
    (campo,) = re.findall(rf'<(?:input|select)[^>]* name="{nombre}"[^>]*>', html)
    (visible,) = re.findall(rf'<label for="id_{nombre}">([^<]*)</label>', html)
    return unescape(visible).rstrip(":"), unescape(re.search(r'aria-label="([^"]*)"', campo)[1])


def _pagina(client, quien, ruta: str, pk) -> str:
    client.force_login(quien)
    return client.get(reverse(ruta, args=[pk])).text


def test_en_enviar_a_otro_almacen_la_cantidad_y_la_unidad(client, g, insumos):
    html = _pagina(client, g.almacenista, "almacen:enviar_traspaso", g.obra.pk)

    for insumo in insumos:
        que_es = insumo.descripcion
        assert _campo(html, f"cantidad-{insumo.pk}") == ("Se envía", f"Se envía: {que_es}")
        assert _campo(html, f"unidad-{insumo.pk}") == ("Unidad", f"Unidad: {que_es}")


def test_en_existencias_ver_en(client, g, insumos):
    html = _pagina(client, g.almacenista, "almacen:existencias", g.obra.pk)

    for insumo in insumos:
        assert _campo(html, f"u-{insumo.pk}") == ("Ver en", f"Ver en: {insumo.descripcion}")


def test_al_recibir_un_traspaso_lo_que_llego_con_su_unidad(client, g, insumos):
    cemento, arena = insumos
    costal = unidades.de(cemento)[0]
    alameda = obra_con_almacen("Alameda")
    enviado = traspasos.enviar(
        g.almacenista,
        g.obra,
        alameda.obra,
        [traspasos.PorEnviar(cemento, D("6"), costal), traspasos.PorEnviar(arena, D("2"))],
    )

    html = _pagina(client, alameda.almacenista, "almacen:recibir_traspaso", enviado.pk)

    for insumo, visible in ((cemento, "Llegó (costal)"), (arena, "Llegó (m3)")):
        renglon = enviado.renglones.get(insumo=insumo)
        assert _campo(html, f"recibida-{renglon.pk}") == (
            visible,
            f"{visible}: {insumo.descripcion}",
        )
