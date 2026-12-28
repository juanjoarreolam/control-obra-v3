"""«Salidas» de la obra en páginas: de la más nueva a la más vieja, con «Más recientes» y «Más
antiguos» al pie, y el título dice cuántas tiene la obra. Por vieja que sea una salida, se llega a
su detalle desde la lista, y de ahí se registra lo que regresa al almacén."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import libro, salidas, views_salidas
from almacen.models import Salida
from almacen.tests.test_salidas import obra_con_almacen
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _sale(g, cantidad: str, partida=None) -> Salida:
    return salidas.registrar(
        g.almacenista,
        g.insumo("MAT-CEM"),
        partida or g.muros(1),
        D(cantidad),
        recibe="Cuadrilla de albañiles",
    )


def _pagina(client, g, pagina=None) -> str:
    client.force_login(g.almacenista)
    url = reverse("almacen:salidas", args=[g.obra.pk])
    respuesta = client.get(url if pagina is None else f"{url}?pagina={pagina}")
    assert respuesta.status_code == 200
    return respuesta.text


def _pks(pantalla: str) -> list[int]:
    renglones = elementos(pantalla, "[data-salida]")
    return [int(re.search(r'data-salida="(\d+)"', r).group(1)) for r in renglones]


def _cuenta(pantalla: str) -> str:
    return texto(elemento(pantalla, "[data-cuenta-de-salidas]"))


def _pie(pantalla: str) -> str:
    """El texto del pie de páginas; vacío si no lo hay."""
    pies = elementos(pantalla, "[data-paginas]")
    return texto(pies[0]) if pies else ""


def test_la_salida_mas_vieja_se_abre_desde_la_ultima_pagina_y_su_sobrante_regresa(client, g):
    """Con el corte de la app: una salida de 40 bultos y cien más después."""
    cemento = g.entra("MAT-CEM", "240")
    vieja = _sale(g, "40", g.cimentacion(3))
    molde = _sale(g, "2")
    # Noventa y nueve más, copiadas de la de 2 bultos: la lista solo lee las salidas.
    copias = Salida.objects.bulk_create(
        Salida(
            insumo=cemento,
            partida=molde.partida,
            lote=molde.lote,
            unidad=molde.unidad,
            factor=molde.factor,
            cantidad=D("1"),
            cantidad_en_opus=D("1"),
            recibe_nombre="Cuadrilla de albañiles",
            registrada_por=g.almacenista,
        )
        for _ in range(99)
    )
    de_la_mas_nueva = [s.pk for s in reversed(copias)] + [molde.pk]

    primera = _pagina(client, g)
    segunda = _pagina(client, g, 2)

    assert _pks(primera) == de_la_mas_nueva
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert 'href="?pagina=2"' in elemento(primera, "[data-paginas]")
    assert _pks(segunda) == [vieja.pk]
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert _cuenta(primera) == _cuenta(segunda) == "101"

    detalle = re.search(r'href="([^"]+)"', elemento(segunda, f"[data-salida={vieja.pk}]")).group(1)
    regresa = reverse("almacen:devolver", args=[vieja.pk])
    client.post(regresa, {**envio_al_abrir(client, detalle), "cantidad": "8"})

    assert salidas.por_devolver(vieja) == D("32")
    assert libro.existencia(cemento) == D("206")  # 240 - 40 - 2 + 8


def test_con_una_sola_pagina_no_hay_ligas_y_el_titulo_dice_cuantas(client, g, monkeypatch):
    monkeypatch.setattr(views_salidas, "SALIDAS_POR_PAGINA", 3)
    g.entra("MAT-CEM", "10")
    a, b, c = _sale(g, "1"), _sale(g, "2"), _sale(g, "3")

    pantalla = _pagina(client, g)

    assert _pks(pantalla) == [c.pk, b.pk, a.pk]
    assert _cuenta(pantalla) == "3"
    assert _pie(pantalla) == ""
    # Control: una más, y ya son dos páginas.
    d = _sale(g, "0.5")
    pantalla = _pagina(client, g)
    assert _pks(pantalla) == [d.pk, c.pk, b.pk]
    assert _cuenta(pantalla) == "4"
    assert _pie(pantalla) == "Página 1 de 2 Más antiguos"


def test_una_pagina_que_no_existe_lleva_a_la_ultima(client, g, monkeypatch):
    monkeypatch.setattr(views_salidas, "SALIDAS_POR_PAGINA", 2)
    g.entra("MAT-CEM", "10")
    a, _, _ = _sale(g, "1"), _sale(g, "2"), _sale(g, "3")

    novena = _pagina(client, g, 9)

    assert _pks(novena) == [a.pk]
    assert _pie(novena) == "Más recientes Página 2 de 2"


def test_cada_pagina_lee_solo_sus_salidas(client, g, monkeypatch):
    monkeypatch.setattr(views_salidas, "SALIDAS_POR_PAGINA", 2)
    g.entra("MAT-CEM", "10")
    for cantidad in ("1", "2", "3"):
        _sale(g, cantidad)

    with CaptureQueriesContext(connection) as capturadas:
        pantalla = _pagina(client, g)

    leidas = [q["sql"] for q in capturadas if q["sql"].startswith('SELECT "almacen_salida"."id"')]
    assert leidas and all("LIMIT 2" in sql for sql in leidas)
    assert len(_pks(pantalla)) == 2  # control: la página sí trae las suyas
