"""El exceso en una celda con dos renglones de antes del ADR 0026 (#761): si dos renglones sin
enviar comparten insumo, partida de control y lote, el exceso va primero a los que tienen motivo
escrito y luego, como hoy, del más reciente al más antiguo. El motivo de la app no cuenta como
escrito.

Caso base: en Arboleda, Muros del Edificio 1 pide 4 bulto de cemento. «A» es el renglón más
antiguo y «B» el más reciente de esa celda, los dos de antes del ADR 0026 (`renglon_repetido`) y
sin enviar."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import propuestas, requisiciones
from compras.models import RenglonDeRequisicion
from compras.propuestas import Propuesto
from compras.tests.utiles import (
    arboleda,
    lo_que_dice_el_renglon,
    otro_residente,
    renglon_repetido,
)
from tests.elementos import elemento, elementos, texto_corrido

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _a_y_b(g, requisicion, a: str, b: str, *, motivo_de_a: str = ""):
    """A y B, en ese orden, en Muros del Edificio 1; A con `motivo_de_a` escrito."""
    cemento = g.insumo("MAT-CEM")
    renglon_a = renglon_repetido(requisicion, g.muros(1), cemento, D(a))
    renglon_b = renglon_repetido(requisicion, g.muros(1), cemento, D(b))
    if motivo_de_a:
        renglon_a.motivo_de_exceso = motivo_de_a
        renglon_a.save(update_fields=["motivo_de_exceso"])
    return renglon_a, renglon_b


def _otra_enviada(g, cantidad: str) -> None:
    """Otro residente envía una requisición con `cantidad` bulto de cemento en Muros del
    Edificio 1."""
    otro = otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(1)], g.insumo("MAT-CEM"), D(cantidad))
    requisiciones.enviar(otro, suya)


def _como_quedo(*renglones) -> list[tuple[D, D | None, str]]:
    """(cantidad, exceso, motivo) de cada renglón, leído de la base."""
    for renglon in renglones:
        renglon.refresh_from_db()
    return [(r.cantidad, r.exceso, r.motivo_de_exceso) for r in renglones]


def _antes_de_enviar(client, requisicion) -> dict[int, str]:
    """{pk: lo que dice el renglón} de la tabla de «Antes de enviar», si la pide."""
    respuesta = client.post(reverse("compras:enviar", args=[requisicion.pk]))
    assert respuesta.status_code == 200  # no se envió: pide motivos
    return {
        int(re.search(r'name="motivo-(\d+)"', fila).group(1)): texto_corrido(fila)
        for fila in elementos(elemento(respuesta.text, "[data-renglones]"), "[data-clave]")
    }


# ───────────── El exceso va primero al que tiene motivo escrito ─────────────


def test_lo_agregado_con_motivo_al_mas_antiguo_se_envia_sin_pedir_el_motivo_del_otro(g):
    """A = 3 y B = 1 (faltan 4); se agrega 1 con «Merma», que suma a A (4). Hoy «Antes de enviar»
    pide el motivo de B y, al enviar, el «Merma» de A se borra."""
    borrador = requisiciones.crear(g.residente, g.obra)
    a, b = _a_y_b(g, borrador, "3", "1")
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Merma")
    assert _como_quedo(a, b) == [(D("4"), None, "Merma"), (D("1"), None, "")]  # suma a A

    requisiciones.enviar(g.residente, borrador)  # sin pedir motivos

    assert _como_quedo(a, b) == [(D("4"), D("1"), "Merma"), (D("1"), None, "")]


def test_sin_enviar_el_renglon_del_motivo_es_el_que_dice_que_rebasa(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    a, b = _a_y_b(g, borrador, "3", "1")
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"), motivo="Merma")
    client.force_login(g.residente)

    html = client.get(
        reverse("compras:requisicion", args=[borrador.pk]),
        {"insumo": cemento.pk, "lote": g.muros(1).lote_id},
    ).text

    assert "Rebasa el saldo por 1 bulto. Motivo: Merma" in lo_que_dice_el_renglon(html, a)
    del_b = lo_que_dice_el_renglon(html, b)
    assert "Muros" in del_b  # control: es el renglón
    assert "Rebasa el saldo" not in del_b


def test_lo_que_el_escrito_no_cubre_sigue_al_mas_reciente(client, g):
    """A = 1 con «Merma» y B = 3 sin motivo; otra requisición enviada lleva 2 ahí (faltan 2). Hoy B
    lleva 2 y el «Merma» de A se borra."""
    borrador = requisiciones.crear(g.residente, g.obra)
    a, b = _a_y_b(g, borrador, "1", "3", motivo_de_a="Merma")
    _otra_enviada(g, "2")
    client.force_login(g.residente)

    assert _antes_de_enviar(client, borrador) == {
        b.pk: "Cemento gris: 3 bulto · rebasa por 1 bulto"
    }

    requisiciones.enviar(g.residente, borrador, motivos={b.pk: "Urge"})

    assert _como_quedo(a, b) == [(D("1"), D("1"), "Merma"), (D("3"), D("1"), "Urge")]


@pytest.fixture
def p_y_m(g, time_machine):
    """Una propuesta de antes: P = 4 propuesto en Muros del Edificio 1 (faltan 4) y M = 1 agregado
    a mano con «Urge» en la misma celda."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento = g.insumo("MAT-CEM")
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("4"))],
        necesidades={},
    )
    (p,) = propuesta.renglones.all()
    m = renglon_repetido(propuesta, g.muros(1), cemento, D("1"))
    m.motivo_de_exceso = "Urge"
    m.save(update_fields=["motivo_de_exceso"])
    return propuesta, p, m


def test_con_lo_propuesto_el_exceso_va_al_del_motivo_escrito(g, p_y_m):
    """P es el más antiguo: igual que hoy. Con «al renglón al que agregar suma» iría a P."""
    propuesta, p, m = p_y_m
    assert requisiciones.motivo_de_la_app(propuesta, p)  # control: P tiene el de la app

    requisiciones.enviar(g.residente, propuesta)

    assert _como_quedo(p, m) == [(D("4"), None, ""), (D("1"), D("1"), "Urge")]


def test_el_motivo_de_la_app_no_cuenta_como_escrito(g, p_y_m):
    """M con un pk menor que P, como si se hubiera capturado antes: el más reciente es P, con el
    motivo de la app, y aun así el exceso va a M, que lo tiene escrito."""
    propuesta, p, m = p_y_m
    RenglonDeRequisicion.objects.filter(pk=m.pk).update(id=p.pk - 1)
    m = RenglonDeRequisicion.objects.get(pk=p.pk - 1)

    requisiciones.enviar(g.residente, propuesta)

    assert _como_quedo(p, m) == [(D("4"), None, ""), (D("1"), D("1"), "Urge")]


# ───────────── Sin motivo escrito, todo queda como hoy ─────────────


def test_sin_motivo_escrito_el_exceso_va_al_mas_reciente(client, g):
    """A = 3 y B = 1, sin motivo; otra requisición enviada lleva 1 ahí (faltan 3)."""
    borrador = requisiciones.crear(g.residente, g.obra)
    a, b = _a_y_b(g, borrador, "3", "1")
    _otra_enviada(g, "1")
    client.force_login(g.residente)

    assert _antes_de_enviar(client, borrador) == {
        b.pk: "Cemento gris: 1 bulto · rebasa por 1 bulto"
    }

    requisiciones.enviar(g.residente, borrador, motivos={b.pk: "Urge"})

    assert _como_quedo(a, b) == [(D("3"), None, ""), (D("1"), D("1"), "Urge")]
