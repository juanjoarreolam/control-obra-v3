"""El filtro «Cuadre» de Pagos sin JavaScript (spec #654, ticket #656): el formulario llega
marcado para `static/js/recargar-al-elegir.js`, con «Ver» dentro y sin ocultar, y pedir la lista
con un filtro la filtra como hoy. Con JavaScript, el selector se envía solo: lo vigila
`test_cuadre_al_elegir_en_navegador.py`.

Los pedidos A, B y C se arman como los de `test_cuadre_en_la_lista_de_pagos.py` (a María Rosales
y a nombre de la Constructora Obra Demo), pero B sin su pago de 500.00 y sin el pedido D. Del más
antiguo al más reciente: A con diferencia (lo facturado rebasa lo recibido), B sin factura y C
cuadrado."""

import re

import pytest
from django.urls import reverse

from compras import recepciones
from compras.tests import test_cuadre as base
from compras.tests.cfdis import factura_por
from tests.elementos import elemento
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db

g, almacenista, foto, admin, contabilidad, demo, rosales = (
    base.g,
    base.almacenista,
    base.foto,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)


@pytest.fixture
def tres_pedidos(g, admin, almacenista, contabilidad, demo, rosales, foto, archivos_en_memoria):
    """A, B y C de arriba, por su letra."""
    a = base._pedido(g, rosales, demo)
    base._recibir_el_cemento(almacenista, a, foto)
    base._ligar(g, admin, a, factura_por(1532, "2155.00", "344.80", retenido="26.94"))
    base._pagar(contabilidad, a, "2481.61")

    b = base._pedido(g, rosales, demo)
    cemento, _, _ = base._renglones(b)
    recepciones.recibir(almacenista, b, {cemento: base.D("3")}, ficha_de_la_foto=foto(b))

    c = base._pedido(g, rosales, demo, cemento="5", arena="2", guantes="6")
    cemento, arena, guantes = base._renglones(c)
    recepciones.recibir(
        almacenista,
        c,
        {cemento: base.D("5"), arena: base.D("2"), guantes: base.D("6")},
        ficha_de_la_foto=foto(c),
    )
    base._ligar(g, admin, c, factura_por(1, "1500.00", "240.00"))
    return {"A": a, "B": b, "C": c}


def que_salen(html: str, pedidos) -> list[str]:
    """Las letras de los pedidos de la lista, en su orden (del más reciente al más antiguo)."""
    letras = {pedido.folio: letra for letra, pedido in pedidos.items()}
    return [letras[folio] for folio in re.findall(r'data-pedido="([^"]+)"', html)]


def _lista(client, quien, g, **filtros) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:cuadre", args=[g.obra.pk]), filtros).text


def test_el_cuadre_trae_ver_dentro_de_su_formulario_sin_ocultar(
    client, g, contabilidad, tres_pedidos
):
    html = _lista(client, contabilidad, g)

    # El formulario marcado es el del cuadre, y su único botón es «Ver», a la vista.
    assert elemento(html, f"[{MARCA}]") == elemento(html, "#filtro-del-cuadre")
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)
    # Control: la lista es la de los tres.
    assert que_salen(html, tres_pedidos) == ["C", "B", "A"]


@pytest.mark.parametrize(
    ("filtro", "salen"),
    [("sin_factura", ["B"]), ("con_diferencia", ["A"]), ("", ["C", "B", "A"])],
)
def test_sin_javascript_pedir_la_lista_con_un_filtro_la_filtra_como_hoy(
    client, g, contabilidad, tres_pedidos, filtro, salen
):
    html = _lista(client, contabilidad, g, cuadre=filtro)

    assert que_salen(html, tres_pedidos) == salen
