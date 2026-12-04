"""El alcance de un contrato que dirección ve en el celular, en Chromium (fixture `navegador`,
ventana de 390 px): el pie de cada grupo baja sus montos a un segundo renglón, rotulados
«Subtotal» y «Opus», y la página no se ensancha (spec #403, historias 37 y 38). En un destajo, el
renglón y el pie rotulan su Opus «Opus mano de obra» (spec #824)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from presupuesto import partidas
from subcontratos.tests.utiles import con_alcance, contrato
from tests.navegador import CELULAR, abrir, ancho_de_la_pagina, dentro_de, en_un_renglon

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Montos de millones, como los de un contrato real: en un renglón, el pie no cabe en 390 px.
PRECIOS = {"Muro N2": D("1234567.89"), "Muro PB": D("2345678.91"), "Muro N1": D("987654.32")}
LOTES = {"Muro N2": (1, 2), "Muro PB": (1, 2, 3), "Muro N1": (1, 2, 3)}


@pytest.fixture
def abrir_el_alcance(navegador, obra, control, direccion, presupuesto, muros):
    """Abre en el celular el detalle de un contrato del `tipo` que se pida, con dos grupos: N1
    (Muro N1 y Muro N2, que lleva la etiqueta N1) y todo el edificio (PB)."""

    def abrir_el_de(tipo: str):
        partidas.etiquetar(
            control,
            presupuesto,
            {muros["Muro N2"].partidas[0]: "N1", muros["Muro PB"].partidas[0]: ""},
        )
        elegido = contrato(obra, control, tipo=tipo)
        for nombre, precio in PRECIOS.items():
            con_alcance(elegido, muros[nombre], precio, *LOTES[nombre])
        ruta = reverse("subcontratos:contrato", args=[elegido.pk])
        return abrir(navegador, direccion, ruta, CELULAR)

    return abrir_el_de


@pytest.fixture
def alcance(abrir_el_alcance):
    return abrir_el_alcance("subcontrato")


def _antes(celda) -> str:
    return celda.evaluate("e => getComputedStyle(e, '::before').content")


def test_en_el_celular_el_pie_de_cada_grupo_rotula_sus_montos_en_otro_renglon(alcance):
    pies = alcance.locator("[data-alcance] [data-subtotal-de-grupo]")
    assert pies.count() == 2
    assert [p.locator("[data-subtotal-monto]").inner_text() for p in pies.all()] == [
        "$5,432,098.74",  # N1: 3 × 987,654.32 + 2 × 1,234,567.89
        "$7,037,036.73",  # PB: 3 × 2,345,678.91
    ]

    for pie in pies.all():
        nombre = pie.locator("th").bounding_box()
        subtotal = pie.locator("[data-subtotal-monto]")
        opus = pie.locator("[data-etiqueta=Opus]")
        assert subtotal.bounding_box()["y"] >= nombre["y"] + nombre["height"]
        assert _antes(subtotal) == '"Subtotal"'
        assert _antes(opus) == '"Opus"'
        # Los dos montos, enteros dentro del pie y en un mismo renglón.
        assert en_un_renglon(pie.locator("td[data-etiqueta]"))
        assert dentro_de(subtotal, pie)
        assert dentro_de(opus, pie)
        assert dentro_de(pie.locator("[data-segundo-subtotal]"), opus)
        assert dentro_de(pie, alcance.locator("[data-alcance]"))
    assert ancho_de_la_pagina(alcance) <= CELULAR


def test_en_el_celular_un_destajo_rotula_opus_mano_de_obra_en_el_renglon_y_en_el_pie(
    abrir_el_alcance,
):
    alcance = abrir_el_alcance("destajo")

    de_los_renglones = alcance.locator("[data-alcance] [data-opus-del-renglon]")
    assert de_los_renglones.count() == 3
    assert [_antes(celda) for celda in de_los_renglones.all()] == ['"Opus mano de obra"'] * 3
    pies = alcance.locator("[data-alcance] [data-subtotal-de-grupo]")
    assert pies.count() == 2
    for pie in pies.all():
        subtotal = pie.locator("[data-subtotal-monto]")
        opus = pie.locator("td", has=alcance.locator("[data-segundo-subtotal]"))
        assert _antes(subtotal) == '"Subtotal"'
        assert _antes(opus) == '"Opus mano de obra"'
        # El rótulo es más largo que «Opus»: los dos montos siguen en un renglón, dentro del pie.
        assert en_un_renglon(pie.locator("td[data-etiqueta]"))
        assert dentro_de(subtotal, pie)
        assert dentro_de(opus, pie)
    assert ancho_de_la_pagina(alcance) <= CELULAR
