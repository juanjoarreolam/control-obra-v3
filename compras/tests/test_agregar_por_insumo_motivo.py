"""«Agregar por insumo», paso 3 (#643): un motivo por insumo. Si alguna celda del insumo rebasa su
saldo por requisitar, el insumo pide un motivo, uno para todas sus celdas; sin él no se agrega
nada, de ningún insumo, y la pantalla lo pide en cada insumo que rebasa, conservando lo escrito.
El motivo se guarda en los renglones del insumo que rebasan; los demás quedan sin motivo.

En la obra sintética (`arboleda()`), «Muros» pide por lote 4 bulto de cemento gris (MAT-CEM) y
0.8 m3 de arena (MAT-ARE)."""

import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url(requisicion, insumos, lotes, **mas) -> str:
    datos = {
        "insumo": [i.pk for i in insumos],
        "lote": [lote.pk for lote in lotes],
        "cantidades": "1",
        **mas,
    }
    return (
        f"{reverse('compras:agregar_por_insumo', args=[requisicion.pk])}?"
        f"{urlencode(datos, doseq=True)}"
    )


def _lotes(g, *edificios):
    return [g.muros(n).lote for n in edificios or (1, 2, 3)]


def _campo(insumo, partida) -> str:
    return f"q-{insumo.pk}-{partida.pk}"


def _motivo(insumo) -> str:
    return f"motivo-{insumo.pk}"


def _de_insumo(html: str, insumo) -> str:
    return elemento(html, f"[data-de-insumo={insumo.pk}]")


def _del_motivo(html: str, insumo) -> str:
    """El campo del motivo del insumo, en su encabezado."""
    return elemento(_de_insumo(html, insumo), f"[data-motivo-de={insumo.pk}]")


def _valor(html: str, nombre: str) -> str:
    (valor,) = re.findall(rf'name="{nombre}"[^>]*value="([^"]*)"', html)
    return valor


def _mandar(client, url, escrito: dict):
    """Manda el formulario del paso como el navegador sin JavaScript: sus celdas y sus motivos,
    vacíos salvo los de `escrito` ({campo: lo escrito})."""
    abierto = elemento(client.get(url).text, "[data-captura-por-insumo]")
    campos = re.findall(r'<input[^>]*name="((?:q|motivo)-\d+(?:-\d+)?)"', abierto)
    assert set(escrito) <= set(campos), "Lo escrito va en campos que la pantalla trae"
    return client.post(url, {campo: escrito.get(campo, "") for campo in campos}, follow=True)


def _renglones(requisicion) -> set[tuple]:
    """(clave del insumo, partida, lote, cantidad, motivo de exceso)."""
    return {
        (
            r.insumo.clave,
            r.partida.nombre,
            r.lote.nombre,
            r.cantidad.normalize(),
            r.motivo_de_exceso,
        )
        for r in requisicion.renglones.select_related("insumo", "partida", "lote__renglon")
    }


def _no_se_agrego(respuesta, borrador):
    assert respuesta.redirect_chain == []
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "Las cantidades"
    assert not borrador.renglones.exists()


def test_cada_insumo_trae_su_campo_de_motivo_en_el_encabezado(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_url(borrador, [arena, cemento], _lotes(g))).text

    for insumo in (cemento, arena):
        del_motivo = _del_motivo(html, insumo)
        assert texto(del_motivo) == (
            "Alguna celda rebasa lo que falta: escribe el motivo (uno para todo el insumo)"
        )
        assert f'name="{_motivo(insumo)}"' in del_motivo


# Si alguna celda del insumo rebasa lo que falta, pide un motivo para el insumo.


def test_4_bulto_en_muros_del_edificio_1_se_agrega_sin_motivo(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _mandar(
        client, _url(borrador, [cemento], _lotes(g)), {_campo(cemento, g.muros(1)): "4"}
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("4"), "")}


def test_4_0001_sin_motivo_no_agrega_nada_y_el_cemento_lo_pide(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    lote = g.muros(1).lote

    respuesta = _mandar(
        client,
        _url(borrador, [cemento], _lotes(g), ver=cemento.pk, en=lote.pk),
        {_campo(cemento, g.muros(1)): "4.0001"},
    )

    _no_se_agrego(respuesta, borrador)
    del_motivo = _del_motivo(respuesta.text, cemento)
    assert texto(elemento(del_motivo, "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo."
    )
    assert 'aria-invalid="true"' in del_motivo
    assert _valor(respuesta.text, _campo(cemento, g.muros(1))) == "4.0001"


def test_con_merma_el_renglon_que_rebasa_lleva_el_motivo_y_el_que_no_queda_sin_el(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _mandar(
        client,
        _url(borrador, [cemento], _lotes(g)),
        {
            _campo(cemento, g.muros(1)): "4.0001",
            _campo(cemento, g.muros(2)): "2",
            _motivo(cemento): "Merma",
        },
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("4.0001"), "Merma"),
        ("MAT-CEM", "Muros", "Entrega de Edificio 2", D("2"), ""),
    }


# Con varios insumos, si a uno le falta su motivo no se agrega ninguno.


def _cemento_y_arena_que_rebasan(g, **motivos) -> dict:
    """4.0001 bulto de cemento y 0.9 m3 de arena en «Muros» del Edificio 1 (pide 4 y 0.8)."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    return {
        _campo(cemento, g.muros(1)): "4.0001",
        _campo(arena, g.muros(1)): "0.9",
        **{_motivo(g.insumo(clave)): motivo for clave, motivo in motivos.items()},
    }


def test_si_la_arena_rebasa_sin_motivo_no_se_agrega_ninguno_y_la_arena_pide_el_suyo(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [arena, cemento], _lotes(g), ver=arena.pk, en=g.muros(1).lote.pk)

    respuesta = _mandar(client, url, _cemento_y_arena_que_rebasan(g, **{"MAT-CEM": "Merma"}))

    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    assert texto(elemento(html, "[data-error-de-la-captura]")) == (
        "Arena rebasa el saldo por requisitar: escribe el motivo."
    )
    assert texto(elemento(_del_motivo(html, arena), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 0.1 m3: escribe el motivo."
    )
    # El cemento trae su motivo: no lo pide, y lo escrito sigue ahí.
    assert "data-falta-motivo" not in _del_motivo(html, cemento)
    assert _valor(html, _motivo(cemento)) == "Merma"
    assert _valor(html, _motivo(arena)) == ""
    assert _valor(html, _campo(cemento, g.muros(1))) == "4.0001"
    assert _valor(html, _campo(arena, g.muros(1))) == "0.9"


def test_con_derrame_en_la_arena_se_agregan_los_dos_cada_uno_con_su_motivo(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _mandar(
        client,
        _url(borrador, [arena, cemento], _lotes(g)),
        _cemento_y_arena_que_rebasan(g, **{"MAT-CEM": "Merma", "MAT-ARE": "Derrame"}),
    )

    assert mensajes(respuesta.text) == ["2 insumos agregados."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Muros", "Entrega de Edificio 1", D("4.0001"), "Merma"),
        ("MAT-ARE", "Muros", "Entrega de Edificio 1", D("0.9"), "Derrame"),
    }
