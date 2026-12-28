"""«Agregar por insumo», paso 3 (#641): la cantidad de cada insumo por partida y lote. Para cada
insumo, las celdas (un insumo en una partida de control y un lote) cuya explosión lo pide y aún
tienen saldo por requisitar, contando lo que la requisición ya lleva; cada una sugiere lo que le
falta. «Agregar a la requisición» agrega lo escrito, todo o nada, y suma donde ya hay renglón.

En la obra sintética (`arboleda()`), tres lotes («Entrega de Edificio 1», «2» y «3»), cada uno con
«Cimentación» y «Muros». «Muros» pide por lote 4 bulto de cemento gris (MAT-CEM) y 0.8 m3 de
arena (MAT-ARE); «Cimentación», 61.20204 bulto y 0.240008 m3. La pantalla escribe las cantidades a
4 decimales."""

import datetime
import json
import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import parse_qs, urlencode

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import unidades
from almacen.forms import LA_LISTA_CAMBIO
from compras import previas, requisiciones
from compras.tests.utiles import EDIFICIOS, arboleda, tres_presupuestos
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    cimentacion_fuera_de_los_lotes,
    con_grava_en_el_firme,
    de_otro_archivo,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
    unica_cimentacion_fuera_de_los_lotes,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url(requisicion) -> str:
    return reverse("compras:agregar_por_insumo", args=[requisicion.pk])


def _en_la_direccion(insumos, lotes, presupuestos=(), **mas) -> dict:
    """Lo que el paso 2 manda a las cantidades: los insumos, los lotes y los presupuestos sin lotes
    marcados."""
    return {
        "insumo": [i.pk for i in insumos],
        "lote": [lote.pk for lote in lotes],
        "presupuesto": [p.pk for p in presupuestos],
        "cantidades": "1",
        **mas,
    }


def _paso(client, requisicion, insumos, lotes, presupuestos=(), **mas):
    return client.get(_url(requisicion), _en_la_direccion(insumos, lotes, presupuestos, **mas))


def _lotes(g, *edificios):
    return [g.muros(n).lote for n in edificios or (1, 2, 3)]


def _de_insumo(html: str, insumo) -> str:
    return elemento(html, f"[data-de-insumo={insumo.pk}]")


def _celdas(html: str, insumo) -> set[int]:
    """Las partidas de control (sus pk) con una celda del insumo: cada celda se marca con su
    insumo y su partida, que ya dice su lote."""
    return {
        int(pk) for pk in re.findall(rf'data-celda="q-{insumo.pk}-(\d+)"', _de_insumo(html, insumo))
    }


# Qué celdas salen.


def test_cemento_con_los_tres_lotes_trae_cimentacion_y_muros_en_cada_edificio(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _celdas(html, cemento) == {
        p.pk for n in (1, 2, 3) for p in (g.cimentacion(n), g.muros(n))
    }


def test_con_los_edificios_1_y_2_ninguna_celda_es_del_3(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g, 1, 2)).text

    assert _celdas(html, cemento) == {p.pk for n in (1, 2) for p in (g.cimentacion(n), g.muros(n))}
    for del_3 in (g.cimentacion(3), g.muros(3)):
        assert f"q-{cemento.pk}-{del_3.pk}" not in html
    assert "Entrega de Edificio 3" not in html


def _enviada(g, *cargos):
    """Una requisición ya enviada con esos cargos: (partida, insumo, cantidad en unidad de Opus)."""
    enviada = requisiciones.crear(g.residente, g.obra)
    for partida, insumo, cantidad in cargos:
        requisiciones.agregar(enviada, [partida], insumo, D(cantidad), motivo="Prueba")
    requisiciones.enviar(g.residente, enviada)


@pytest.mark.parametrize(
    ("enviado", "sale", "aviso"), [("4", False, "1 sin saldo no sale"), ("3.9999", True, None)]
)
def test_muros_del_edificio_1_sale_solo_si_le_queda_saldo(client, g, enviado, sale, aviso):
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.muros(1), cemento, enviado))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert (g.muros(1).pk in _celdas(html, cemento)) is sale
    # Control: las otras cinco salen.
    assert _celdas(html, cemento) - {g.muros(1).pk} == {
        g.cimentacion(1).pk,
        *(p.pk for n in (2, 3) for p in (g.cimentacion(n), g.muros(n))),
    }
    if aviso:
        assert texto(elemento(html, "[data-sin-saldo]")) == aviso
    else:
        assert "data-sin-saldo" not in html


def test_con_todo_el_cemento_del_lote_ya_enviado_no_sale_ningun_campo(client, g):
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.muros(1), cemento, "4"), (g.cimentacion(1), cemento, "61.20204"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g, 1)).text

    assert texto(elemento(html, "[data-vacio]")) == (
        "Ninguna partida con saldo pide esos insumos en esos lotes."
    )
    assert texto(elemento(html, "[data-sin-saldo]")) == "2 sin saldo no salen"
    assert "data-celda" not in html
    assert 'inputmode="decimal"' not in html
    assert "data-agregar" not in html
    # Control: con el Edificio 2 también marcado, sus celdas sí salen.
    con_el_2 = _paso(client, borrador, [cemento], _lotes(g, 1, 2)).text
    assert _celdas(con_el_2, cemento) == {g.cimentacion(2).pk, g.muros(2).pk}
    assert "data-vacio" not in con_el_2


def test_la_urbanizacion_marcada_trae_sus_celdas_y_sin_marcar_no(client):
    """«Prototipo 2» y «Prototipo 10» (vivienda, con los tres edificios en lotes) y «Accesos»
    (urbanización, sin lotes: sus partidas son los edificios). Marcados el Edificio 1 del
    Prototipo 10 y, o no, Accesos."""
    t = tres_presupuestos()
    borrador = requisiciones.crear(t.residente, t.obra)
    client.force_login(t.residente)
    cemento = t.insumo("MAT-CEM")
    del_10 = [
        t.partida("Prototipo 10", n, "Entrega de Edificio 1") for n in ("Cimentación", "Muros")
    ]
    accesos = t.presupuestos["Accesos"]
    lote = del_10[0].lote

    con_ella = _paso(client, borrador, [cemento], [lote], [accesos]).text
    sin_ella = _paso(client, borrador, [cemento], [lote]).text

    de_accesos = {t.partida("Accesos", edificio).pk for edificio in EDIFICIOS}
    assert _celdas(con_ella, cemento) == {p.pk for p in del_10} | de_accesos
    assert _celdas(sin_ella, cemento) == {p.pk for p in del_10}
    # Ninguna del Prototipo 2, que tiene los mismos lotes y no se marcó.
    del_2 = t.partida("Prototipo 2", "Muros", "Entrega de Edificio 1")
    assert f"q-{cemento.pk}-{del_2.pk}" not in con_ella


def test_la_partida_que_una_version_dejo_fuera_de_los_lotes_no_es_celda(client, g):
    """Una versión sube arriba de los lotes la Cimentación del Edificio 1, la de la rama modelo:
    queda sin lote y sigue mandando en su posición; sus réplicas de los Edificios 2 y 3, en su
    lote. Lo que la pide se lee de la que manda."""
    fuera, replicas = cimentacion_fuera_de_los_lotes(g.obra, 1)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _celdas(html, cemento) == {p.pk for p in replicas} | {g.muros(n).pk for n in (1, 2, 3)}
    assert f"q-{cemento.pk}-{fuera.pk}" not in html


# Lo que sugiere cada celda y lo que ya lleva.


def _celda(html: str, insumo, partida) -> str:
    return elemento(_de_insumo(html, insumo), f"[data-celda=q-{insumo.pk}-{partida.pk}]")


def _sugiere(html: str, insumo, partida) -> str:
    """La sugerencia de la celda: lo que su campo dice mientras está vacío."""
    (sugerencia,) = re.findall(r'placeholder="([^"]*)"', _celda(html, insumo, partida))
    return sugerencia


def _ya_lleva(html: str, insumo, partida) -> str | None:
    hallados = elementos(_celda(html, insumo, partida), "[data-ya-lleva]")
    return texto(hallados[0]) if hallados else None


def test_cada_celda_del_edificio_1_sugiere_lo_que_le_falta(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _sugiere(html, cemento, g.cimentacion(1)) == "61.202"
    assert _sugiere(html, cemento, g.muros(1)) == "4"


def test_con_3_9999_ya_enviados_a_muros_sugiere_0_0001(client, g):
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.muros(1), cemento, "3.9999"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _sugiere(html, cemento, g.muros(1)) == "0.0001"
    # Control: los Muros del Edificio 2 siguen sugiriendo 4.
    assert _sugiere(html, cemento, g.muros(2)) == "4"


def test_lo_que_el_borrador_ya_lleva_en_la_celda_lo_dice_y_lo_descuenta(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _sugiere(html, cemento, g.muros(1)) == "3"
    assert _ya_lleva(html, cemento, g.muros(1)) == "ya lleva 1 bulto"
    # Control: donde no lleva nada, no lo dice.
    assert _sugiere(html, cemento, g.muros(2)) == "4"
    assert _ya_lleva(html, cemento, g.muros(2)) is None


def test_con_4_en_el_borrador_los_muros_del_edificio_1_no_salen(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("4"))
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert g.muros(1).pk not in _celdas(html, cemento)
    assert texto(elemento(html, "[data-sin-saldo]")) == "1 sin saldo no sale"
    # Control: la Cimentación del mismo lote sí sale.
    assert g.cimentacion(1).pk in _celdas(html, cemento)


def test_la_arena_del_edificio_2_sugiere_lo_suyo_y_no_dice_que_ya_lleve(client, g):
    arena = g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.3"))
    client.force_login(g.residente)

    html = _paso(client, borrador, [arena], _lotes(g)).text

    assert _sugiere(html, arena, g.cimentacion(2)) == "0.24"
    assert _sugiere(html, arena, g.muros(2)) == "0.8"
    assert _ya_lleva(html, arena, g.cimentacion(2)) is None
    assert _ya_lleva(html, arena, g.muros(2)) is None
    # Control: los Muros del Edificio 1, donde el borrador lleva 0.3, sí lo dicen.
    assert _ya_lleva(html, arena, g.muros(1)) == "ya lleva 0.3 m3"


# Lo que falta en la lista y en la tabla de lotes.


def _falta_en_la_lista(html: str, insumo) -> str:
    fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-falta]"))


def _tabla_de_lotes(html: str, insumo) -> list[str]:
    """Cada renglón de la tabla de lotes del insumo, como se lee: «nombre · lo que falta»."""
    tabla = elemento(_de_insumo(html, insumo), "[data-lotes]")
    return [
        f"{texto(elemento(fila, '[data-nombre]'))} · {texto(elemento(fila, '[data-falta]'))}"
        for fila in elementos(tabla, "[data-lote]")
    ]


def test_la_lista_y_la_tabla_de_lotes_dicen_lo_que_falta_del_cemento(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _falta_en_la_lista(html, cemento) == "faltan 195.6061"
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 195.6061 bulto",
        "Entrega de Edificio 1 · 65.202 bulto",
        "Entrega de Edificio 2 · 65.202 bulto",
        "Entrega de Edificio 3 · 65.202 bulto",
    ]


def test_con_4_ya_enviados_a_muros_faltan_4_menos_en_la_lista_y_en_el_edificio_1(client, g):
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.muros(1), cemento, "4"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _falta_en_la_lista(html, cemento) == "faltan 191.6061"
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 191.6061 bulto",
        "Entrega de Edificio 1 · 61.202 bulto",
        "Entrega de Edificio 2 · 65.202 bulto",
        "Entrega de Edificio 3 · 65.202 bulto",
    ]


def test_con_solo_el_edificio_2_falta_lo_de_un_lote(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g, 2)).text

    assert _falta_en_la_lista(html, cemento) == "faltan 65.202"
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 1 · 65.202 bulto",
        "Entrega de Edificio 2 · 65.202 bulto",
    ]


def test_la_lista_dice_en_cuantos_lotes_y_partidas_tiene_celdas_cada_insumo(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    _enviada(g, (g.muros(1), arena, "0.8"), (g.cimentacion(1), arena, "0.240008"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [arena, cemento], _lotes(g, 1, 2)).text

    def cuenta(insumo):
        fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
        return texto(elemento(fila, "[data-cuenta]"))

    assert cuenta(cemento) == "2 lotes · 2 partidas"
    assert cuenta(arena) == "1 lote · 2 partidas"


def _partidas_con_todos_los_lotes(html: str, insumo) -> list[str]:
    tbody = elemento(_de_insumo(html, insumo), "[data-si-lote=todos]")
    return [
        f"{texto(elemento(fila, '[data-nombre]'))} {texto(elemento(fila, '[data-falta]'))}"
        for fila in elementos(tbody, "[data-partida]")
    ]


def test_con_todos_los_lotes_cada_partida_dice_lo_que_le_falta_en_total(client, g):
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.muros(1), cemento, "4"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    # En el orden del árbol: la Cimentación de cada edificio es su Indice 1 en Opus y los Muros,
    # el 2 (`opus_sintetico.renglones`).
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 3 lotes faltan 183.6061 bulto",
        "Muros · 2 lotes faltan 8 bulto",
    ]
    # Con todos los lotes no se captura: sus renglones no traen celda (el campo de «a cada lote»,
    # #644, no lleva nombre: escribe en las celdas de cada lote y no viaja).
    todos = elemento(_de_insumo(html, cemento), "[data-si-lote=todos]")
    assert "data-a-cada-lote" in todos
    assert 'name="' not in todos


def test_sin_la_cimentacion_del_edificio_1_las_partidas_siguen_en_el_orden_del_arbol(client, g):
    """El primer lote ya no trae «Cimentación»: aun así va antes que «Muros», como en el árbol, y
    no en el orden de su primera celda."""
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.cimentacion(1), cemento, "61.20204"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 2 lotes faltan 122.4041 bulto",
        "Muros · 3 lotes faltan 12 bulto",
    ]


# Sin JavaScript: un insumo y un lote a la vez, elegidos en la dirección.


def _escondido(html: str) -> bool:
    """¿La etiqueta de apertura del elemento lleva `hidden`?"""
    return re.match(r"<[^>]*\bhidden\b", html) is not None


def _visibles(html: str, insumo) -> list[str]:
    """Los `data-si-lote` del insumo que se ven."""
    seccion = _de_insumo(html, insumo)
    return [
        re.match(r'<tbody data-si-lote="([^"]*)"', tbody)[1]
        for tbody in elementos(seccion, "[data-si-lote]")
        if not _escondido(tbody)
    ]


def test_todas_las_celdas_van_en_un_formulario_y_se_ve_el_primer_insumo_en_todos_sus_lotes(
    client, g
):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [arena, cemento], _lotes(g)).text

    formulario = elemento(html, "[data-captura-por-insumo]")
    campos = re.findall(r'<input type="text"[^>]* name="(q-\d+-\d+)"', formulario)
    partidas = [p for n in (1, 2, 3) for p in (g.cimentacion(n), g.muros(n))]
    assert sorted(campos) == sorted(f"q-{i.pk}-{p.pk}" for i in (arena, cemento) for p in partidas)
    # Sin nada en la dirección, el primero, en «Todos los lotes».
    assert not _escondido(_de_insumo(html, arena))
    assert _escondido(_de_insumo(html, cemento))
    assert _visibles(html, arena) == ["todos"]
    lista = elemento(html, "[data-insumos]")
    assert 'aria-current="true"' in elemento(lista, f"[data-insumo={arena.pk}]")
    assert 'aria-current="true"' not in elemento(lista, f"[data-insumo={cemento.pk}]")


def test_la_direccion_elige_el_insumo_y_el_lote_que_se_capturan(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lote = g.muros(2).lote

    html = _paso(client, borrador, [arena, cemento], _lotes(g), ver=cemento.pk, en=lote.pk).text

    assert _escondido(_de_insumo(html, arena))
    assert not _escondido(_de_insumo(html, cemento))
    assert _visibles(html, cemento) == [str(lote.pk)]
    tabla = elemento(_de_insumo(html, cemento), "[data-lotes]")
    assert 'aria-current="true"' in elemento(tabla, f"[data-lote={lote.pk}]")
    assert 'aria-current="true"' not in elemento(tabla, "[data-lote=todos]")
    # Las celdas que se ven son las del Edificio 2.
    visible = elemento(_de_insumo(html, cemento), f"[data-si-lote={lote.pk}]")
    assert f"q-{cemento.pk}-{g.muros(2).pk}" in visible
    assert f"q-{cemento.pk}-{g.cimentacion(2).pk}" in visible


def test_las_ligas_del_insumo_y_del_lote_conservan_lo_marcado(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lotes = _lotes(g, 1, 2)

    html = _paso(client, borrador, [arena, cemento], lotes, agrupar="etapa").text

    fila = elemento(
        elemento(_de_insumo(html, cemento), "[data-lotes]"), f"[data-lote={lotes[1].pk}]"
    )
    (liga,) = re.findall(r'href="\?([^"]*)"', fila)
    marcado = parse_qs(unescape(liga))
    assert marcado == {
        "insumo": [str(arena.pk), str(cemento.pk)],
        "lote": [str(lote.pk) for lote in lotes],
        "cantidades": ["1"],
        "agrupar": ["etapa"],
        "ver": [str(cemento.pk)],
        "en": [str(lotes[1].pk)],
    }
    del_insumo = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={cemento.pk}]")
    (liga,) = re.findall(r'href="\?([^"]*)"', del_insumo)
    assert parse_qs(unescape(liga))["ver"] == [str(cemento.pk)]
    assert "en" not in parse_qs(unescape(liga))


# «Agregar a la requisición».


def _campo(insumo, partida) -> str:
    return f"q-{insumo.pk}-{partida.pk}"


def _agregar(client, requisicion, insumos, lotes, escrito: dict, **mas):
    """Manda el formulario del paso como lo manda el navegador sin JavaScript: todas sus celdas,
    vacías salvo las de `escrito` ({campo: lo escrito})."""
    url = f"{_url(requisicion)}?{urlencode(_en_la_direccion(insumos, lotes, **mas), doseq=True)}"
    abierto = client.get(url).text
    campos = re.findall(r'name="(q-\d+-\d+)"', elemento(abierto, "[data-captura-por-insumo]"))
    assert set(escrito) <= set(campos), "Lo escrito va en celdas que la pantalla trae"
    return client.post(url, {campo: escrito.get(campo, "") for campo in campos}, follow=True)


def _renglones(requisicion) -> set[tuple]:
    """Los renglones de la requisición: (clave del insumo, partida, cantidad, unidad)."""
    return {
        (r.insumo.clave, r.partida.nombre, r.lote.nombre, r.cantidad.normalize(), r.unidad)
        for r in requisicion.renglones.select_related("insumo", "partida", "lote__renglon")
    }


def test_agregar_lo_escrito_deja_un_renglon_por_celda_y_vuelve_a_la_requisicion(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        borrador,
        [arena, cemento],
        _lotes(g),
        {
            _campo(cemento, g.muros(1)): "2",
            _campo(cemento, g.cimentacion(2)): "10",
            _campo(arena, g.muros(1)): "0.5",
        },
    )

    assert respuesta.redirect_chain == [(reverse("compras:requisicion", args=[borrador.pk]), 302)]
    assert mensajes(respuesta.text) == ["2 insumos agregados."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto"),
        ("MAT-CEM", "Cimentación", "Entrega de Edificio 2", D("10"), "bulto"),
        ("MAT-ARE", "Muros", "Entrega de Edificio 1", D("0.5"), "m3"),
    }


def test_agregar_un_solo_insumo_lo_nombra(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        borrador,
        [arena, cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "2", _campo(cemento, g.muros(3)): "1.5"},
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto"),
        ("MAT-CEM", "Muros", "Entrega de Edificio 3", D("1.5"), "bulto"),
    }


def test_agregar_donde_el_borrador_ya_lleva_suma_a_ese_renglon(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    _agregar(
        client,
        borrador,
        [cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "2", _campo(cemento, g.muros(2)): "1"},
    )

    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("3"), "bulto"),
        ("MAT-CEM", "Muros", "Entrega de Edificio 2", D("1"), "bulto"),
    }
    assert borrador.renglones.count() == 2


def test_agregar_lo_que_agota_el_saldo_de_la_obra_lo_avisa(client, g):
    """194 de los 195.60612 bulto de cemento de la obra se compraron antes del corte, sin partida:
    quedan 1.6061. Agregar 2 lo agota. La arena, sin compras previas, no."""
    previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": 194,
            "unidad": "bulto",
            "precio": 200,
            "fecha": datetime.date(2026, 8, 1),
        },
    )
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        borrador,
        [arena, cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "2", _campo(arena, g.muros(1)): "0.5"},
    )

    assert mensajes(respuesta.text) == [
        "2 insumos agregados.",
        "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha de "
        "corte ya cubren su explosión.",
    ]


def _no_se_agrego(respuesta, borrador):
    """La pantalla de nuevo (no se fue a la requisición) y el borrador sin renglones."""
    assert respuesta.redirect_chain == []
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "Las cantidades"
    assert not borrador.renglones.exists()


def _escrito(html: str, insumo, partida) -> str:
    (valor,) = re.findall(r'value="([^"]*)"', _celda(html, insumo, partida))
    return valor


def test_una_cantidad_mal_escrita_no_agrega_nada_y_conserva_lo_escrito(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lote = g.muros(1).lote

    respuesta = _agregar(
        client,
        borrador,
        [cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "abc", _campo(cemento, g.cimentacion(1)): "2"},
        ver=cemento.pk,
        en=lote.pk,
    )

    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    assert _escrito(html, cemento, g.muros(1)) == "abc"
    assert _escrito(html, cemento, g.cimentacion(1)) == "2"
    assert texto(elemento(_celda(html, cemento, g.muros(1)), "[data-error]")) == (
        "No es una cantidad."
    )
    assert "data-error" not in _celda(html, cemento, g.cimentacion(1))
    assert texto(elemento(html, "[data-error-de-la-captura]")) == (
        "No se agregó nada: revisa la cantidad de Cemento gris en Muros · Entrega de Edificio 1."
    )
    # Se vuelve al lote donde se escribía.
    assert _visibles(html, cemento) == [str(lote.pk)]


def test_sin_ninguna_cantidad_lo_pide(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(client, borrador, [cemento], _lotes(g), {})

    _no_se_agrego(respuesta, borrador)
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        "Escribe la cantidad de al menos un insumo."
    )


def test_lo_que_rebasa_lo_que_falta_no_se_agrega_y_pide_el_motivo(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        borrador,
        [cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "4.0001", _campo(cemento, g.muros(2)): "2"},
    )

    _no_se_agrego(respuesta, borrador)
    # Arriba, cuál rebasa; en su motivo (#643), por cuánto.
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    )
    assert texto(elemento(_de_insumo(respuesta.text, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo."
    )
    assert _escrito(respuesta.text, cemento, g.muros(1)) == "4.0001"
    assert _escrito(respuesta.text, cemento, g.muros(2)) == "2"
    # El insumo lo dice en la lista.
    lista = elemento(respuesta.text, "[data-insumos]")
    assert "rebasa lo que falta" in texto(elemento(lista, f"[data-insumo={cemento.pk}]"))


def test_si_un_insumo_rebasa_no_se_agrega_ninguno_y_el_que_rebasa_lo_dice(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        borrador,
        [arena, cemento],
        _lotes(g),
        {_campo(cemento, g.muros(1)): "4.0001", _campo(arena, g.muros(1)): "0.5"},
    )

    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    assert texto(elemento(html, "[data-error-de-la-captura]")) == (
        "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    )
    lista = elemento(html, "[data-insumos]")
    del_cemento = elemento(lista, f"[data-insumo={cemento.pk}]")
    assert texto(elemento(del_cemento, "[data-pide-motivo]")) == "rebasa lo que falta"
    assert "data-pide-motivo" not in elemento(lista, f"[data-insumo={arena.pk}]")
    assert texto(elemento(_de_insumo(html, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo."
    )
    assert "data-falta-motivo" not in _de_insumo(html, arena)
    assert _escrito(html, arena, g.muros(1)) == "0.5"


def test_si_otro_agota_la_celda_mientras_se_captura_lo_escrito_no_se_pierde(client, g):
    """Entre abrir el paso y agregar, otra requisición se lleva los 4 bulto de los Muros del
    Edificio 1: lo escrito ahí rebasa, pide motivo y sigue en su celda."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    datos = _en_la_direccion([cemento], _lotes(g))
    url = f"{_url(borrador)}?{urlencode(datos, doseq=True)}"
    campos = re.findall(r'name="(q-\d+-\d+)"', client.get(url).text)
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    enviada = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("4"))
    requisiciones.enviar(otro, enviada)
    escrito = {_campo(cemento, g.muros(1)): "2", _campo(cemento, g.muros(2)): "1"}

    respuesta = client.post(url, {c: escrito.get(c, "") for c in campos}, follow=True)

    _no_se_agrego(respuesta, borrador)
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    )
    assert texto(elemento(_de_insumo(respuesta.text, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 2 bulto: escribe el motivo."
    )
    assert _escrito(respuesta.text, cemento, g.muros(1)) == "2"
    assert "data-sin-saldo" not in respuesta.text
    # Control: abierta de nuevo, sin lo escrito, esa celda ya no sale.
    assert g.muros(1).pk not in _celdas(client.get(url).text, cemento)


def _consultas(client, requisicion, insumos, lotes) -> tuple[int, str]:
    with CaptureQueriesContext(connection) as hechas:
        respuesta = _paso(client, requisicion, insumos, lotes)
    assert respuesta.status_code == 200
    return len(hechas), respuesta.text


def test_abrir_el_paso_con_un_lote_o_con_tres_hace_las_mismas_consultas(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    con_uno, html_de_uno = _consultas(client, borrador, [arena, cemento], _lotes(g, 1))
    con_tres, html_de_tres = _consultas(client, borrador, [arena, cemento], _lotes(g))

    assert con_tres == con_uno
    # Control: con tres lotes salen el triple de celdas.
    assert len(_celdas(html_de_uno, cemento)) == 2
    assert len(_celdas(html_de_tres, cemento)) == 6
    assert len(_celdas(html_de_tres, arena)) == 6


def test_abrir_el_paso_con_un_insumo_o_con_dos_hace_las_mismas_consultas(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    con_uno, _ = _consultas(client, borrador, [cemento], _lotes(g))
    con_dos, html = _consultas(client, borrador, [arena, cemento], _lotes(g))

    assert con_dos == con_uno
    # Control: los dos traen sus celdas.
    assert len(_celdas(html, cemento)) == 6
    assert len(_celdas(html, arena)) == 6


def test_la_sugerencia_va_hacia_abajo_y_capturarla_no_pide_motivo(client, g):
    """Con 0.00006 bulto ya enviados a la Cimentación del Edificio 1 le faltan 61.20198: al medio
    hacia arriba serían 61.202, que rebasa; la sugerencia es 61.2019."""
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (g.cimentacion(1), cemento, "0.00006"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text
    respuesta = _agregar(
        client, borrador, [cemento], _lotes(g), {_campo(cemento, g.cimentacion(1)): "61.2019"}
    )

    assert _sugiere(html, cemento, g.cimentacion(1)) == "61.2019"
    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Cimentación", "Entrega de Edificio 1", D("61.2019"), "bulto")
    }


def test_lo_que_falta_justo_se_agrega_sin_motivo(client, g):
    """El control de la anterior: 4 en los Muros del Edificio 1, que es lo que le falta."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _agregar(client, borrador, [cemento], _lotes(g), {_campo(cemento, g.muros(1)): "4"})

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("4"), "bulto")}


# El saldo de la obra en el encabezado del insumo (#723). Una compra previa a la fecha de corte de
# 194 bulto de cemento, sin partida de control, deja el saldo de la obra en 1.60612 bulto: 1.6061
# bulto, 80.306 kilo (1 kilo = 0.02 bulto) o 0.2294 caja (1 caja = 7 bulto).


def _compra_previa(g, **cambios):
    """Como `_compra` de test_pantallas_de_previas: 194 bulto de cemento, sin partida de control,
    salvo lo que digan `cambios`."""
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 194,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, 1),
        **cambios,
    }
    return previas.guardar(g.compras, g.obra, datos)


def _kilo_y_caja(g, cemento):
    return (
        unidades.definir(g.compras, cemento, "kilo", D("0.02")),
        unidades.definir(g.compras, cemento, "caja", D("7")),
    )


def _cab(html: str, insumo) -> str:
    """El encabezado del insumo: su nombre, su unidad, el saldo de la obra y su aviso."""
    return elemento(_de_insumo(html, insumo), "[data-encabezado-del-insumo]")


def _saldo_de_la_obra(html: str, insumo) -> str:
    """Lo que el encabezado del insumo dice del saldo de la obra: «Saldo de la obra: 1.6061
    bulto»."""
    return texto(elemento(_cab(html, insumo), "[data-saldo-de-la-obra]"))


def _total_en_la_lista(html: str, insumo) -> str:
    """Lo que le falta al insumo en su renglón de la lista, con su unidad: «faltan 195.6061
    bulto»."""
    fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-total]"))


def _en_unidad(insumo, unidad) -> dict:
    """La unidad del insumo en la dirección, como la deja «Ver»."""
    return {f"unidad-{insumo.pk}": unidad.pk}


def _por_requisitar_en_la_obra(client, borrador, insumo) -> str:
    """Lo que el paso 1 dice del saldo del insumo: «Por requisitar en la obra: 0.6061 bulto»."""
    lista = elemento(client.get(_url(borrador)).text, "[data-lista-de-insumos]")
    fila = elemento(lista, f"[data-insumo={insumo.pk}]")
    saldo = texto(elemento(fila, "[data-saldo]"))
    if "data-agotado" in fila:
        return f"{saldo} · {texto(elemento(fila, '[data-agotado]'))}"
    return saldo


def test_el_encabezado_del_insumo_con_compras_previas_sin_partida_dice_el_saldo_de_la_obra(
    client, g
):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 1.6061 bulto"
    # Lo demás sigue igual: lo que falta y lo que sugiere cada celda.
    assert _total_en_la_lista(html, cemento) == "faltan 195.6061 bulto"
    assert _sugiere(html, cemento, g.cimentacion(1)) == "61.202"
    assert _sugiere(html, cemento, g.muros(1)) == "4"


def test_el_saldo_de_la_obra_va_en_la_unidad_elegida_y_en_cada_una_del_selector(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    kilo, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    en_kilo = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, kilo)).text
    en_caja = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, caja)).text

    assert _saldo_de_la_obra(en_kilo, cemento) == "Saldo de la obra: 80.306 kilo"
    assert _saldo_de_la_obra(en_caja, cemento) == "Saldo de la obra: 0.2294 caja"
    # Las de las otras unidades, para el script de la unidad.
    (cifra,) = elementos(
        elemento(_cab(en_kilo, cemento), "[data-saldo-de-la-obra]"), "[data-por-unidad]"
    )
    (en_cada_una,) = re.findall(r'data-por-unidad="([^"]*)"', cifra)
    assert json.loads(unescape(en_cada_una)) == {
        "": "1.6061 bulto",
        str(kilo.pk): "80.306 kilo",
        str(caja.pk): "0.2294 caja",
    }


def test_en_una_unidad_de_compra_el_saldo_de_la_obra_va_hacia_abajo_como_su_tope(client, g):
    """Con 1 bulto en el borrador quedan 0.60612: 0.086588… caja, que hacia abajo es 0.0865 (al
    medio hacia arriba sería 0.0866)."""
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    kilo, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    en_caja = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, caja)).text
    en_kilo = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, kilo)).text

    assert _saldo_de_la_obra(en_caja, cemento) == "Saldo de la obra: 0.0865 caja"
    assert _saldo_de_la_obra(en_kilo, cemento) == "Saldo de la obra: 30.306 kilo"


def test_el_saldo_de_la_obra_cuenta_lo_que_la_requisicion_ya_lleva_como_el_paso_1(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 0.6061 bulto"
    assert _por_requisitar_en_la_obra(client, borrador, cemento) == (
        "Por requisitar en la obra: 0.6061 bulto"
    )


def test_agotado_el_saldo_de_la_obra_lo_dice_como_el_paso_1(client, g):
    """195.60612 - 194 - 2 = -0.39388."""
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: -0.3939 bulto · Agotado"
    assert _por_requisitar_en_la_obra(client, borrador, cemento) == (
        "Por requisitar en la obra: -0.3939 bulto · Agotado"
    )


def test_agotado_en_una_unidad_de_compra_el_encabezado_dice_el_saldo_negativo_hacia_abajo(
    client, g
):
    """Los -0.39388 bulto de arriba, en caja (-0.0562685…, hacia abajo -0.0563) y en kilo
    (-19.694): lo que en Opus no se lee 0 se lee hacia abajo, con su signo (#740), y no el tope
    del aviso, que es cero."""
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    kilo, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    client.force_login(g.residente)

    en_caja = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, caja)).text
    en_kilo = _paso(client, borrador, [cemento], _lotes(g), **_en_unidad(cemento, kilo)).text

    assert _saldo_de_la_obra(en_caja, cemento) == "Saldo de la obra: -0.0563 caja · Agotado"
    assert _saldo_de_la_obra(en_kilo, cemento) == "Saldo de la obra: -19.694 kilo · Agotado"


def test_sin_compras_previas_sin_partida_el_encabezado_no_dice_el_saldo_de_la_obra(client, g):
    _compra_previa(g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [arena, cemento], _lotes(g)).text

    assert "Saldo de la obra" not in _de_insumo(html, arena)
    assert "data-rebasa-la-obra" not in _de_insumo(html, arena)
    # Control: el cemento, en la misma pantalla, sí.
    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 1.6061 bulto"


def test_con_la_compra_previa_cargada_a_una_partida_no_dice_el_saldo_de_la_obra(client, g):
    _compra_previa(g, cantidad=3, partida=g.muros(2))
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert "Saldo de la obra" not in _de_insumo(html, cemento)
    # Control: la compra previa sí descuenta, de su partida.
    assert _total_en_la_lista(html, cemento) == "faltan 192.6061 bulto"


def test_la_arena_con_compras_previas_sin_partida_dice_las_suyas(client, g):
    """3.120024 - 3 = 0.120024 m3."""
    _compra_previa(g)
    _compra_previa(g, clave="MAT-ARE", unidad="m3", cantidad=3)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [arena, cemento], _lotes(g)).text

    assert _saldo_de_la_obra(html, arena) == "Saldo de la obra: 0.12 m3"
    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 1.6061 bulto"


def test_con_compras_previas_sin_partida_uno_o_dos_insumos_hacen_las_mismas_consultas(client, g):
    _compra_previa(g)
    _compra_previa(g, clave="MAT-ARE", unidad="m3", cantidad=3)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    con_uno, _ = _consultas(client, borrador, [cemento], _lotes(g))
    con_dos, html = _consultas(client, borrador, [arena, cemento], _lotes(g))

    assert con_dos == con_uno
    # Control: los dos dicen su saldo de la obra.
    assert _saldo_de_la_obra(html, arena) == "Saldo de la obra: 0.12 m3"
    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 1.6061 bulto"


def _aviso_de_la_obra(html: str, insumo) -> tuple[bool, dict, dict]:
    """El aviso de rebasar el saldo de la obra, en el encabezado del insumo: si sale escondido (lo
    muestra la suma en vivo), y su tope y su texto en cada unidad del selector."""
    aviso = elemento(_cab(html, insumo), "[data-rebasa-la-obra]")
    (etiqueta,) = re.findall(r"<p [^>]*>", aviso)
    en_cada_una = {
        nombre: json.loads(unescape(valor))
        for nombre, valor in re.findall(r'data-(topes|por-unidad)="([^"]*)"', etiqueta)
    }
    return " hidden" in etiqueta, en_cada_una["topes"], en_cada_una["por-unidad"]


def test_el_aviso_de_rebasar_el_saldo_de_la_obra_trae_su_tope_y_su_texto_en_cada_unidad(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    kilo, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    escondido, topes, avisos = _aviso_de_la_obra(html, cemento)
    assert escondido
    assert topes == {"": "1.6061", str(kilo.pk): "80.306", str(caja.pk): "0.2294"}
    assert avisos == {
        "": "Rebasa el saldo de la obra: 1.6061 bulto.",
        str(kilo.pk): "Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus.",
        str(caja.pk): "Rebasa el saldo de la obra: 0.2294 caja = 1.6061 bulto de Opus.",
    }


def test_el_tope_del_aviso_va_hacia_abajo_y_agotado_es_cero(client, g):
    """Con 1 bulto en el borrador quedan 0.60612 (0.0865 caja hacia abajo); con 2, -0.39388."""
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    kilo, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    _, con_uno, avisos_con_uno = _aviso_de_la_obra(
        _paso(client, borrador, [cemento], _lotes(g)).text, cemento
    )
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    _, agotado, avisos_agotado = _aviso_de_la_obra(
        _paso(client, borrador, [cemento], _lotes(g)).text, cemento
    )

    assert con_uno == {"": "0.6061", str(kilo.pk): "30.306", str(caja.pk): "0.0865"}
    assert avisos_con_uno[str(caja.pk)] == (
        "Rebasa el saldo de la obra: 0.0865 caja = 0.6061 bulto de Opus."
    )
    assert agotado == {"": "0", str(kilo.pk): "0", str(caja.pk): "0"}
    assert avisos_agotado[""] == "Rebasa el saldo de la obra: 0 bulto."


def _agregados(requisicion) -> list[tuple]:
    """(partida, lote, cantidad, unidad, motivo de exceso) de cada renglón, en orden."""
    return sorted(
        (r.partida.nombre, r.lote.nombre, r.cantidad.normalize(), r.unidad, r.motivo_de_exceso)
        for r in requisicion.renglones.select_related("partida", "lote__renglon")
    )


def test_lo_que_falta_en_todos_sus_lotes_se_agrega_sin_motivo_aunque_rebase_la_obra(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lo_que_falta = {_campo(cemento, g.cimentacion(n)): "61.202" for n in (1, 2, 3)} | {
        _campo(cemento, g.muros(n)): "4" for n in (1, 2, 3)
    }

    respuesta = _agregar(client, borrador, [cemento], _lotes(g), lo_que_falta)

    assert mensajes(respuesta.text) == [
        "Cemento gris agregado.",
        "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha de "
        "corte ya cubren su explosión.",
    ]
    assert sum(r.cantidad for r in borrador.renglones.all()) == D("195.606")
    assert borrador.renglones.count() == 6


def test_lo_que_rebasa_lo_que_falta_pide_motivo_con_o_sin_el_saldo_de_la_obra(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cinco = {_campo(cemento, g.muros(1)): "5"}

    respuesta = _agregar(client, borrador, [cemento], _lotes(g), cinco)

    _no_se_agrego(respuesta, borrador)
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
        "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    )
    assert texto(elemento(_de_insumo(respuesta.text, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo."
    )
    assert _escrito(respuesta.text, cemento, g.muros(1)) == "5"
    assert _saldo_de_la_obra(respuesta.text, cemento) == "Saldo de la obra: 1.6061 bulto"

    # Con el motivo, como lo manda el navegador: solo las celdas llenas.
    url = f"{_url(borrador)}?{urlencode(_en_la_direccion([cemento], _lotes(g)), doseq=True)}"
    client.post(url, cinco | {f"motivo-{cemento.pk}": "Colado extra"})

    assert _agregados(borrador) == [
        ("Muros", "Entrega de Edificio 1", D("5"), "bulto", "Colado extra")
    ]


def test_sin_javascript_dice_el_saldo_de_la_obra_y_agrega_sin_pedir_motivo(client, g):
    _compra_previa(g)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text
    respuesta = _agregar(client, borrador, [cemento], _lotes(g), {_campo(cemento, g.muros(1)): "2"})

    assert _saldo_de_la_obra(html, cemento) == "Saldo de la obra: 1.6061 bulto"
    assert mensajes(respuesta.text) == [
        "Cemento gris agregado.",
        "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha de "
        "corte ya cubren su explosión.",
    ]
    assert _agregados(borrador) == [("Muros", "Entrega de Edificio 1", D("2"), "bulto", "")]


def test_la_arena_sin_compras_previas_se_agrega_sin_el_aviso_de_que_se_agota(client, g):
    """El control de las anteriores: el cemento tiene compras previas sin partida; la arena no."""
    _compra_previa(g)
    arena = g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lo_que_falta = {_campo(arena, g.cimentacion(n)): "0.24" for n in (1, 2, 3)} | {
        _campo(arena, g.muros(n)): "0.8" for n in (1, 2, 3)
    }

    respuesta = _agregar(client, borrador, [arena], _lotes(g), lo_que_falta)

    assert mensajes(respuesta.text) == ["Arena agregado."]
    assert borrador.renglones.count() == 6


# «Fuera de los lotes» (#732): las partidas de la posición con todas fuera de los lotes, en un lote
# más, después de los del presupuesto. «Arboleda sintético» con la Cimentación del Edificio 1
# fuera y sin réplicas (`unica_cimentacion_fuera_de_los_lotes`), si no se dice otra cosa.


def _control():
    return get_user_model().objects.get(username="control")


def _con_fuera(g, *edificios, fuera=True) -> dict:
    """Lo que el paso 2 manda con esos lotes (los tres sin `edificios`) y, con `fuera`, con
    «Fuera de los lotes» de «Arboleda sintético» marcado."""
    lotes = _lotes(g, *edificios) if edificios != (None,) else []
    return {"lotes": lotes, "fuera": [g.presupuesto.pk] if fuera else []}


def _paso_con_fuera(client, borrador, insumos, g, *edificios, fuera=True):
    marcado = _con_fuera(g, *edificios, fuera=fuera)
    return _paso(client, borrador, insumos, marcado["lotes"], fuera=marcado["fuera"])


def _de_fuera(html: str, insumo, presupuesto) -> list[tuple[int, str, str]]:
    """Las celdas del insumo en «Fuera de los lotes» del presupuesto (`data-si-lote`, la clave de
    lo sin lote): su partida, su nombre y su sugerencia, en su orden."""
    tbody = elemento(_de_insumo(html, insumo), f'[data-si-lote="presupuesto-{presupuesto.pk}"]')
    celdas = []
    for celda in elementos(tbody, "[data-celda]"):
        pk = int(re.match(rf'<tr data-celda="q-{insumo.pk}-(\d+)"', celda)[1])
        (sugerencia,) = re.findall(r'placeholder="([^"]*)"', celda)
        celdas.append((pk, texto(elemento(celda, "[data-nombre]")), sugerencia))
    return celdas


def _cuenta(html: str, insumo) -> str:
    fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-cuenta]"))


def _guardados(requisicion) -> set[tuple]:
    """Los renglones guardados: (pk de la partida, pk del lote o None, cantidad)."""
    return {(r.partida_id, r.lote_id, r.cantidad.normalize()) for r in requisicion.renglones.all()}


def test_con_todo_marcado_fuera_de_los_lotes_trae_la_cimentacion_despues_de_los_tres_lotes(
    client, g
):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso_con_fuera(client, borrador, [cemento], g).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 4 · 73.202 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
        "Fuera de los lotes · 61.202 bulto",
    ]
    assert _falta_en_la_lista(html, cemento) == "faltan 73.202"
    assert _cuenta(html, cemento) == "4 lotes · 2 partidas"
    assert _de_fuera(html, cemento, g.presupuesto) == [(fuera.pk, "Cimentación", "61.202")]


def test_lo_escrito_en_fuera_de_los_lotes_se_agrega_a_esa_partida_sin_lote(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    respuesta = _agregar(
        client,
        borrador,
        [cemento],
        _lotes(g),
        {_campo(cemento, fuera): "10"},
        fuera=[g.presupuesto.pk],
    )

    assert respuesta.redirect_chain == [(reverse("compras:requisicion", args=[borrador.pk]), 302)]
    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _guardados(borrador) == {(fuera.pk, None, D("10"))}
    assert borrador.renglones.get().unidad == "bulto"


@pytest.fixture
def dos_fuera(g):
    """Control de obra quitó solo la Cimentación del Edificio 3 y la versión sube la del 1 y la del
    2: su posición se queda con dos partidas, las dos fuera de los lotes. Devuelve las dos, en el
    orden del árbol."""
    partidas.quitar(_control(), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    (posicion,) = [p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Cimentación"]
    assert {p.pk for p in posicion.partidas} == {partida_de_opus(13).pk, partida_de_opus(23).pk}
    assert posicion.solo_fuera_de_los_lotes
    return posicion.partidas


def test_dos_de_la_misma_posicion_fuera_son_dos_celdas_en_el_orden_del_arbol(client, g, dos_fuera):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso_con_fuera(client, borrador, [cemento], g).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 4 · 134.4041 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
        "Fuera de los lotes · 122.4041 bulto",
    ]
    assert _de_fuera(html, cemento, g.presupuesto) == [
        (partida.pk, "Cimentación", "61.202") for partida in dos_fuera
    ]
    # En «Todos los lotes», la posición cuenta sus celdas, como hoy.
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 2 lotes faltan 122.4041 bulto",
        "Muros · 3 lotes faltan 12 bulto",
    ]


def test_en_caja_fuera_de_los_lotes_dice_lo_que_suman_las_sugerencias_de_sus_celdas(
    client, g, dos_fuera
):
    """#740 con el lote «Fuera de los lotes»: cada Cimentación sugiere 61.20204 ÷ 7 = 8.743148…
    hacia abajo, 8.7431, y las dos suman 17.4862 (redondeado sobre la suma, 17.4863). «Todos los
    lotes» suma además los Muros, 0.5714 en cada lote: 19.2004 (redondeado, 19.2006)."""
    cemento = g.insumo("MAT-CEM")
    _, caja = _kilo_y_caja(g, cemento)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(
        client,
        borrador,
        [cemento],
        _lotes(g),
        fuera=[g.presupuesto.pk],
        **_en_unidad(cemento, caja),
    ).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 4 · 19.2004 caja",
        "Entrega de Edificio 1 · 0.5714 caja",
        "Entrega de Edificio 2 · 0.5714 caja",
        "Entrega de Edificio 3 · 0.5714 caja",
        "Fuera de los lotes · 17.4862 caja",
    ]
    assert _de_fuera(html, cemento, g.presupuesto) == [
        (partida.pk, "Cimentación", "8.7431") for partida in dos_fuera
    ]


def test_lo_escrito_en_cada_una_de_las_dos_fuera_va_a_la_suya(client, g, dos_fuera):
    del_1, del_2 = partida_de_opus(23), partida_de_opus(13)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    _agregar(
        client,
        borrador,
        [cemento],
        _lotes(g),
        {_campo(cemento, del_1): "10", _campo(cemento, del_2): "5"},
        fuera=[g.presupuesto.pk],
    )

    assert _guardados(borrador) == {(del_1.pk, None, D("10")), (del_2.pk, None, D("5"))}


def test_solo_fuera_de_los_lotes_marcado_trae_solo_su_celda(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso_con_fuera(client, borrador, [cemento], g, None).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 1 · 61.202 bulto",
        "Fuera de los lotes · 61.202 bulto",
    ]
    assert _celdas(html, cemento) == {fuera.pk}


def test_fuera_de_los_lotes_desmarcado_no_trae_su_fila_ni_su_celda(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso_con_fuera(client, borrador, [cemento], g, fuera=False).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 12 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
    ]
    assert fuera.pk not in _celdas(html, cemento)
    assert f"presupuesto-{g.presupuesto.pk}" not in _de_insumo(html, cemento)


# La que no se ofrece: la posición con partidas en sus lotes y otra fuera.


def _no_se_ofrecen(html: str, insumo) -> list[str]:
    return [texto(linea) for linea in elementos(_de_insumo(html, insumo), "[data-no-se-ofrece]")]


UNA_DE_LA_CIMENTACION = (
    "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del presupuesto y "
    "está pendiente para control de obra: no sale aquí."
)


def test_con_la_del_2_fuera_las_celdas_siguen_como_hoy_y_el_detalle_avisa_de_ella(client, g):
    fuera, en_sus_lotes = cimentacion_fuera_de_los_lotes(g.obra, 2)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")

    html = _paso(client, borrador, [arena, cemento], _lotes(g)).text

    assert _celdas(html, cemento) == {p.pk for p in en_sus_lotes} | {
        g.muros(n).pk for n in (1, 2, 3)
    }
    assert fuera.pk not in _celdas(html, cemento)
    assert _tabla_de_lotes(html, cemento)[1:] == [
        "Entrega de Edificio 1 · 65.202 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 65.202 bulto",
    ]
    # Una línea, de la Cimentación: «Muros» no lo dice.
    assert _no_se_ofrecen(html, cemento) == [UNA_DE_LA_CIMENTACION]
    assert _no_se_ofrecen(html, arena) == [UNA_DE_LA_CIMENTACION]


def test_el_aviso_sale_solo_en_los_insumos_que_pide_la_posicion(client, g):
    """La grava solo la pide el firme de la «Urbanización sintética», en la misma obra
    (`con_grava_en_el_firme`): la Cimentación de «Arboleda sintético», con la del 2 fuera, no la
    pide, y su detalle no dice la que no se ofrece; el del cemento, que la Cimentación sí pide,
    sí."""
    cimentacion_fuera_de_los_lotes(g.obra, 2)
    urbanizacion = publicar_sintetico(g.obra, con_grava_en_el_firme()).presupuesto
    partidas.elegir(_control(), urbanizacion, [renglon_de_opus(urbanizacion, 20)], {})
    (calle,) = vigente.partidas(urbanizacion)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento, grava = g.insumo("MAT-CEM"), g.insumo("MAT-GRA")

    html = _paso(client, borrador, [cemento, grava], _lotes(g), [urbanizacion]).text

    assert _no_se_ofrecen(html, grava) == []
    # Control: el detalle de la grava salió, con la celda de la urbanización, y el del cemento
    # avisa de la Cimentación.
    assert _celdas(html, grava) == {calle.pk}
    assert _no_se_ofrecen(html, cemento) == [UNA_DE_LA_CIMENTACION]


def test_con_la_del_1_y_la_del_2_fuera_lo_dice_en_plural_y_el_paso_2_no_ofrece_fuera(client, g):
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text
    lotes = client.get(_url(borrador), {"insumo": cemento.pk, "lotes": "1"}).text

    assert _no_se_ofrecen(html, cemento) == [
        "2 partidas de «Cimentación» quedaron fuera de los lotes tras una versión nueva del "
        "presupuesto y están pendientes para control de obra: no salen aquí."
    ]
    assert "data-fuera-de-los-lotes" not in lotes
    # Control: el paso 2 salió, con sus lotes.
    assert len(elementos(elemento(lotes, "[data-lotes-a-elegir]"), "[data-lote]")) == 3


def test_con_solo_el_edificio_1_marcado_el_aviso_de_la_del_2_sale_igual(client, g):
    cimentacion_fuera_de_los_lotes(g.obra, 2)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g, 1)).text

    assert _no_se_ofrecen(html, cemento) == [UNA_DE_LA_CIMENTACION]


def test_con_solo_la_urbanizacion_marcada_no_avisa_de_la_del_2(client, g):
    """En la misma obra, la «Urbanización sintética», sin lotes, con su partida del renglón 20."""
    cimentacion_fuera_de_los_lotes(g.obra, 2)
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    partidas.elegir(_control(), urbanizacion, [renglon_de_opus(urbanizacion, 20)], {})
    (calle,) = vigente.partidas(urbanizacion)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], [], [urbanizacion]).text

    assert _no_se_ofrecen(html, cemento) == []
    assert "data-no-se-ofrece" not in html
    # Control: el detalle del cemento salió, con la celda de la urbanización.
    assert _celdas(html, cemento) == {calle.pk}


def test_sin_nada_fuera_de_los_lotes_no_avisa(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert "data-no-se-ofrece" not in html
    # Control: sus seis celdas salen.
    assert len(_celdas(html, cemento)) == 6


def test_cruce_la_cimentacion_toda_fuera_se_ofrece_y_avisa_solo_de_los_muros_del_2(client, g):
    """Control de obra quitó la Cimentación del 3; una versión sube la del 1, la del 2 y los Muros
    del 2 (renglones 23, 13 y 11)."""
    partidas.quitar(_control(), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(11, 13, 23))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    lotes = client.get(_url(borrador), {"insumo": cemento.pk, "lotes": "1"}).text
    html = _paso(
        client, borrador, [cemento], [g.muros(1).lote, g.muros(3).lote], fuera=[g.presupuesto.pk]
    ).text
    con_el_2 = _paso(
        client, borrador, [cemento], vigente.lotes(g.presupuesto), fuera=[g.presupuesto.pk]
    ).text

    assert f'data-fuera-de-los-lotes="{g.presupuesto.pk}"' in lotes
    esperada = [
        "Todos los lotes 3 · 130.4041 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
        "Fuera de los lotes · 122.4041 bulto",
    ]
    assert _tabla_de_lotes(html, cemento) == esperada
    # El Edificio 2 marcado no sale: no le queda ninguna celda.
    assert _tabla_de_lotes(con_el_2, cemento) == esperada
    assert _no_se_ofrecen(con_el_2, cemento) == [
        "1 partida de «Muros» quedó fuera de los lotes tras una versión nueva del presupuesto y "
        "está pendiente para control de obra: no sale aquí."
    ]


# Lo que cambia mientras se captura y lo que ya no tiene saldo.


def test_si_control_de_obra_la_quita_mientras_se_captura_no_se_agrega_nada(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    datos = _en_la_direccion([cemento], _lotes(g), fuera=[g.presupuesto.pk])
    url = f"{_url(borrador)}?{urlencode(datos, doseq=True)}"
    campos = re.findall(r'name="(q-\d+-\d+)"', client.get(url).text)
    assert _campo(cemento, fuera) in campos
    partidas.quitar(_control(), fuera)

    escrito = {_campo(cemento, fuera): "10"}
    respuesta = client.post(url, {c: escrito.get(c, "") for c in campos}, follow=True)

    _no_se_agrego(respuesta, borrador)
    assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == LA_LISTA_CAMBIO


@pytest.mark.parametrize("enviado", ["61.20204", "61.202"])
def test_la_de_fuera_sin_saldo_no_sale_y_cuenta_en_sin_saldo(client, g, enviado):
    """Con 61.202 enviados le quedan 0.00004, que no se pueden pedir (#689)."""
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    cemento = g.insumo("MAT-CEM")
    _enviada(g, (fuera, cemento, enviado))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_con_fuera(client, borrador, [cemento], g).text

    assert fuera.pk not in _celdas(html, cemento)
    assert texto(elemento(html, "[data-sin-saldo]")) == "1 sin saldo no sale"
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 12 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
    ]


def test_marcar_fuera_de_los_lotes_no_suma_consultas_al_paso_3(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    def consultas(**mas):
        with CaptureQueriesContext(connection) as hechas:
            respuesta = _paso(client, borrador, [cemento], _lotes(g), **mas)
        assert respuesta.status_code == 200
        return len(hechas), respuesta.text

    sin_ella, _ = consultas()
    con_ella, html = consultas(fuera=[g.presupuesto.pk])

    assert con_ella == sin_ella
    # Control: con ella marcada, su celda sí sale.
    assert fuera.pk in _celdas(html, cemento)
