"""La requisición sin enviar por insumo, en Chromium (fixture `navegador`, #635): el filtro de la
lista de insumos («Clave o descripción»), la pantalla de laptop en el piso de 1280 × 600 px y el
celular, donde la lista y el detalle se apilan.

El borrador del residente en Arboleda: arena (MAT-ARE), cemento gris (MAT-CEM) y revolvedora
(EQ-REV) en «Muros» del Edificio 1. Sin insumo en la dirección, el elegido es el primero por
clave: la revolvedora. Para el piso de escritorio, además, un insumo de descripción larga y
renglones del cemento en los tres lotes."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import requisiciones
from compras.tests.utiles import arboleda
from tests.navegador import ALTO_DEL_PISO, CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LARGA = "VIBRADOR PARA CONCRETO DYNAPAC-KOHLER K-91 4 H.P. LONGITUD 14 PIES"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def borrador(g):
    borrador = requisiciones.crear(g.residente, g.obra)
    for clave, cantidad in (("MAT-ARE", "0.5"), ("MAT-CEM", "3"), ("EQ-REV", "1.5")):
        requisiciones.agregar(borrador, [g.muros(1)], g.insumo(clave), D(cantidad))
    return borrador


@pytest.fixture
def con_la_larga(g, borrador):
    """El borrador con el cemento también en los Edificios 2 y 3, y un vibrador (EQ-VIB, sin
    explosión: rebasa el saldo y lleva motivo) de descripción larga en la cimentación de los
    tres."""
    cemento = g.insumo("MAT-CEM")
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(3)], cemento, D("1"))
    vibrador = g.insumo("EQ-REV")
    vibrador.pk, vibrador.clave, vibrador.descripcion = None, "EQ-VIB", LARGA
    vibrador.save()
    for edificio in (1, 2, 3):
        requisiciones.agregar(
            borrador, [g.cimentacion(edificio)], vibrador, D("0.1"), motivo="Para el colado"
        )
    return borrador


def _ruta(requisicion, **en_la_direccion) -> str:
    ruta = reverse("compras:requisicion", args=[requisicion.pk])
    if en_la_direccion:
        ruta += "?" + "&".join(f"{k}={v}" for k, v in en_la_direccion.items())
    return ruta


def _a_la_vista(pagina) -> list[str]:
    """Los nombres de los insumos de la lista que se ven."""
    lista = pagina.locator("[data-insumos]")
    return [
        nombre.inner_text()
        for nombre in lista.locator("[data-insumo] [data-nombre]").all()
        if nombre.is_visible()
    ]


def _filtrar(pagina, texto: str) -> None:
    pagina.locator("[data-insumos]").get_by_role("searchbox", name="Clave o descripción").fill(
        texto
    )


# ───── El filtro ─────


@pytest.mark.parametrize(
    ("escrito", "quedan"),
    [
        ("cem", ["Cemento gris"]),
        ("CEM", ["Cemento gris"]),
        ("MAT-", ["Arena", "Cemento gris"]),
        ("EQ-REV", ["Revolvedora"]),
    ],
)
def test_el_filtro_deja_los_insumos_que_casan_por_clave_o_descripcion(
    navegador, g, borrador, escrito, quedan
):
    """El elegido no se esconde: cada caso abre con uno de los que casan (el primero de lo que
    queda), para que la regla del elegido no los pase."""
    elegido = {"Revolvedora": "EQ-REV", "Arena": "MAT-ARE", "Cemento gris": "MAT-CEM"}[quedan[0]]
    ruta = _ruta(borrador, insumo=g.insumo(elegido).pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)
    # Control: sin filtro se ven los tres.
    assert _a_la_vista(pagina) == ["Revolvedora", "Arena", "Cemento gris"]

    _filtrar(pagina, escrito)

    assert _a_la_vista(pagina) == quedan
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()


@pytest.mark.parametrize(
    ("elegido", "escrito", "quedan"),
    [
        ("MAT-ARE", "gris", ["Arena", "Cemento gris"]),
        ("MAT-CEM", "REVOLV", ["Revolvedora", "Cemento gris"]),
    ],
)
def test_el_filtro_casa_tambien_solo_por_la_descripcion(
    navegador, g, borrador, elegido, escrito, quedan
):
    """«gris» y «revolv» solo están en la descripción: las claves son MAT-CEM y EQ-REV. El
    elegido, que no casa, sigue a la vista; el que casa, también."""
    pagina = abrir(navegador, g.residente, _ruta(borrador, insumo=g.insumo(elegido).pk), LAPTOP)

    _filtrar(pagina, escrito)

    assert _a_la_vista(pagina) == quedan
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()


def test_al_borrar_el_filtro_vuelven_los_tres(navegador, g, borrador):
    ruta = _ruta(borrador, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)
    _filtrar(pagina, "cem")
    assert _a_la_vista(pagina) == ["Cemento gris"]

    _filtrar(pagina, "")

    assert _a_la_vista(pagina) == ["Revolvedora", "Arena", "Cemento gris"]


def test_si_ninguno_casa_queda_solo_el_elegido_y_la_lista_lo_dice(navegador, g, borrador):
    pagina = abrir(navegador, g.residente, _ruta(borrador), LAPTOP)
    ninguno = pagina.locator("[data-insumos] [data-ninguno-casa]")
    expect(ninguno).to_be_hidden()

    _filtrar(pagina, "zzz")

    # Sin insumo en la dirección, el elegido es el primero por clave.
    assert _a_la_vista(pagina) == ["Revolvedora"]
    expect(ninguno).to_be_visible()
    expect(ninguno).to_have_text("Ningún insumo casa con «zzz».")


def test_con_el_cemento_elegido_are_deja_la_arena_y_el_cemento(navegador, g, borrador):
    ruta = _ruta(borrador, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)

    _filtrar(pagina, "are")

    assert _a_la_vista(pagina) == ["Arena", "Cemento gris"]
    # Casa uno: la lista no dice que ninguno casa.
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()


# ───── El piso de escritorio ─────


def _lado_a_lado(pagina) -> bool:
    """¿La lista a la izquierda y el detalle a la derecha, en el mismo renglón?"""
    lista = pagina.locator("[data-insumos]").bounding_box()
    detalle = pagina.locator("[data-detalle]").bounding_box()
    return (
        lista["x"] + lista["width"] <= detalle["x"]
        and detalle["y"] < lista["y"] + lista["height"]
        and lista["y"] < detalle["y"] + detalle["height"]
    )


def test_a_1280_por_600_la_pantalla_cabe_a_lo_ancho(navegador, g, con_la_larga):
    ruta = _ruta(con_la_larga, insumo=g.insumo("EQ-VIB").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP, ALTO_DEL_PISO, barras=True)

    assert ancho_de_la_pagina(pagina) <= LAPTOP
    assert _lado_a_lado(pagina)
    # La descripción larga se parte en más de un renglón, dentro del suyo.
    insumo = pagina.locator(f'[data-insumo="{g.insumo("EQ-VIB").pk}"]')
    nombre = insumo.locator("[data-nombre]")
    assert nombre.inner_text() == LARGA
    assert dentro_de(nombre, insumo)
    assert nombre.bounding_box()["height"] > 1.5 * _alto_de_un_renglon(nombre)


def _alto_de_un_renglon(localizador) -> float:
    return localizador.evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")


@pytest.mark.parametrize("lote", [None, 3])
def test_a_1280_por_600_enviar_a_compras_no_tapa_la_lista_ni_las_tablas(
    navegador, g, con_la_larga, lote
):
    """Se da clic en el último insumo y en el último renglón de partidas: sumados y, con un
    lote elegido, sus renglones."""
    en_la_direccion = {"insumo": g.insumo("MAT-CEM").pk}
    if lote:
        en_la_direccion["lote"] = g.muros(lote).lote_id
    ruta = _ruta(con_la_larga, **en_la_direccion)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP, ALTO_DEL_PISO, barras=True)
    expect(pagina.get_by_role("button", name="Enviar a compras")).to_be_visible()

    # `trial`: lo lleva a la vista y comprueba que el clic le llega a él y no a lo que lo tape.
    ultima = pagina.locator("[data-partidas] [data-partida]").last
    expect(ultima).to_contain_text("Muros")
    ultima.locator("[data-nombre]").click(trial=True, timeout=5000)
    ultima.locator("[data-cantidad]").click(trial=True, timeout=5000)
    # El último insumo, por clave, es el cemento.
    ultimo = pagina.locator("[data-insumos] [data-insumo]").last
    expect(ultimo).to_contain_text("Cemento gris")
    ultimo.click(trial=True, timeout=5000)
    # Y con la página arriba o hasta abajo, el botón no se encima en la lista ni en las tablas.
    for hasta in (0, 10_000):
        pagina.evaluate(f"scrollTo(0, {hasta})")
        enviar = pagina.get_by_role("button", name="Enviar a compras").bounding_box()
        for marca in ("[data-insumos]", "[data-lotes]", "[data-partidas]"):
            assert not _se_enciman(enviar, pagina.locator(marca).bounding_box()), (hasta, marca)


def _se_enciman(una, otra) -> bool:
    return (
        una["x"] < otra["x"] + otra["width"]
        and otra["x"] < una["x"] + una["width"]
        and una["y"] < otra["y"] + otra["height"]
        and otra["y"] < una["y"] + una["height"]
    )


def test_a_1920_por_1080_la_lista_y_el_detalle_siguen_lado_a_lado(navegador, g, con_la_larga):
    pagina = abrir(navegador, g.residente, _ruta(con_la_larga), 1920, 1080, barras=True)

    assert _lado_a_lado(pagina)
    assert ancho_de_la_pagina(pagina) <= 1920


# ───── El celular ─────


def test_en_el_celular_abre_con_la_lista_de_insumos_a_todo_el_ancho(navegador, g, borrador):
    pagina = abrir(navegador, g.residente, _ruta(borrador), CELULAR)
    lista = pagina.locator("[data-insumos]")

    expect(lista).to_be_visible()
    assert _a_la_vista(pagina) == ["Revolvedora", "Arena", "Cemento gris"]
    # A todo el ancho: lo que mide su sección, la de «Insumos».
    seccion = pagina.locator("section[aria-labelledby=insumos]").bounding_box()
    assert lista.bounding_box()["width"] == pytest.approx(seccion["width"], abs=1)
    # El detalle del elegido espera a que se toque uno.
    expect(pagina.locator("[data-detalle]")).to_be_hidden()
    assert ancho_de_la_pagina(pagina) <= CELULAR


def test_en_el_celular_al_tocar_un_insumo_se_ven_sus_lotes_y_debajo_sus_partidas(
    navegador, g, borrador
):
    pagina = abrir(navegador, g.residente, _ruta(borrador), CELULAR)

    pagina.locator("[data-insumos]").get_by_role("link", name=re.compile("Cemento gris")).click()

    expect(pagina.locator("#insumo-elegido")).to_contain_text("Cemento gris")
    lotes, partidas = pagina.locator("[data-lotes]"), pagina.locator("[data-partidas]")
    expect(lotes).to_be_visible()
    expect(partidas).to_be_visible()
    assert (
        partidas.bounding_box()["y"] >= lotes.bounding_box()["y"] + lotes.bounding_box()["height"]
    )
    expect(pagina.locator("[data-insumos]")).to_be_hidden()
    assert ancho_de_la_pagina(pagina) <= CELULAR

    pagina.locator("[data-detalle]").get_by_role("link", name="Insumos", exact=True).click()

    expect(pagina.locator("[data-insumos]")).to_be_visible()
    expect(pagina.locator("[data-detalle]")).to_be_hidden()
    assert _a_la_vista(pagina) == ["Revolvedora", "Arena", "Cemento gris"]
    assert ancho_de_la_pagina(pagina) <= CELULAR


@pytest.mark.parametrize(("ancho", "alto_minimo"), [(CELULAR, 44), (LAPTOP, 36)])
def test_cada_lote_se_elige_con_todo_su_renglon_del_alto_de_un_control(
    navegador, g, con_la_larga, ancho, alto_minimo
):
    lote = g.muros(2).lote_id
    ruta = _ruta(con_la_larga, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, ancho)
    renglon = pagina.locator(f'[data-lotes] [data-lote="{lote}"]')
    assert renglon.bounding_box()["height"] >= alto_minimo
    expect(renglon).not_to_have_attribute("aria-current", "true")

    # Tocar su cantidad, lejos del nombre, también lo elige: la liga del nombre cubre el renglón.
    cantidad = renglon.locator("[data-cantidad]").bounding_box()
    pagina.mouse.click(
        cantidad["x"] + cantidad["width"] / 2, cantidad["y"] + cantidad["height"] / 2
    )

    expect(renglon).to_have_attribute("aria-current", "true")
    expect(pagina.locator("[data-partidas] th").first).to_contain_text("Entrega de Edificio 2")


def test_el_enlace_insumos_no_sale_con_la_lista_al_lado(navegador, g, borrador):
    """En la laptop la lista ya está a la vista: el enlace sobra. Control: el detalle sí sale."""
    ruta = _ruta(borrador, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)

    expect(pagina.locator("[data-detalle] #insumo-elegido")).to_be_visible()
    expect(pagina.locator("[data-a-la-lista]")).to_be_hidden()
    expect(pagina.locator("[data-insumos]")).to_be_visible()


# ───── Sin acentos ni mayúsculas ─────

ARENA, REVOLVEDORA, CEMENTO = "Arena de río", "REVOLVEDORA ELÉCTRICA", "Cemento gris"


@pytest.fixture
def con_acentos(g, borrador):
    """El borrador con las descripciones de la arena y la revolvedora como pueden venir de Opus:
    con acento y en mayúsculas. El cemento sigue como «Cemento gris»."""
    for clave, descripcion in (("MAT-ARE", ARENA), ("EQ-REV", REVOLVEDORA)):
        insumo = g.insumo(clave)
        insumo.descripcion = descripcion
        insumo.save()
    return borrador


@pytest.mark.parametrize(
    ("elegido", "escrito", "quedan"),
    [
        ("EQ-REV", "rio", [REVOLVEDORA, ARENA]),
        ("EQ-REV", "RÍO", [REVOLVEDORA, ARENA]),
        ("EQ-REV", "río", [REVOLVEDORA, ARENA]),
        ("MAT-CEM", "electrica", [REVOLVEDORA, CEMENTO]),
        ("EQ-REV", "grís", [REVOLVEDORA, CEMENTO]),
        ("MAT-CEM", "arena de rio", [ARENA, CEMENTO]),
    ],
)
def test_el_filtro_no_distingue_acentos_ni_mayusculas(
    navegador, g, con_acentos, elegido, escrito, quedan
):
    ruta = _ruta(con_acentos, insumo=g.insumo(elegido).pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)
    # Control: sin filtro se ven los tres.
    assert _a_la_vista(pagina) == [REVOLVEDORA, ARENA, CEMENTO]

    _filtrar(pagina, escrito)

    assert _a_la_vista(pagina) == quedan
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()


def test_el_mensaje_de_ninguno_dice_lo_escrito_tal_cual(navegador, g, con_acentos):
    ruta = _ruta(con_acentos, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)

    _filtrar(pagina, "RÍOJA")

    assert _a_la_vista(pagina) == [CEMENTO]
    ninguno = pagina.locator("[data-insumos] [data-ninguno-casa]")
    expect(ninguno).to_be_visible()
    expect(ninguno).to_have_text("Ningún insumo casa con «RÍOJA».")


def test_en_la_enviada_el_filtro_tampoco_distingue_acentos(navegador, g, con_acentos):
    requisiciones.enviar(g.residente, con_acentos)
    ruta = _ruta(con_acentos, insumo=g.insumo("MAT-CEM").pk)
    pagina = abrir(navegador, g.residente, ruta, LAPTOP)
    # Control: es la enviada, sin «Enviar a compras», y sin filtro se ven los tres.
    expect(pagina.get_by_role("button", name="Enviar a compras")).to_have_count(0)
    assert _a_la_vista(pagina) == [REVOLVEDORA, ARENA, CEMENTO]

    _filtrar(pagina, "rio")

    assert _a_la_vista(pagina) == [ARENA, CEMENTO]
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()
