"""Elegir la posición del alcance con presupuestos de los dos tipos (spec #525, punto 3): con
vivienda y urbanización en la obra, los presupuestos van bajo su tipo, la vivienda primero; cada
encabezado dice su tipo, y la columna «Lotes» de una posición de urbanización no habla de lotes."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from presupuesto import vigente
from subcontratos import contratos
from subcontratos.tests.utiles import con_alcance, contrato
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


def _pantalla(client, control, elegido) -> str:
    client.force_login(control)
    return elemento(
        client.get(reverse("subcontratos:alcance", args=[elegido.pk])).text, "#contenido"
    )


def _encabezado(seccion: str) -> str:
    return texto(re.search(r"<h2[^>]*>(.*?)</h2>", seccion, re.S)[1])


def _presupuestos(html: str) -> list[int]:
    return [int(pk) for pk in re.findall(r'data-presupuesto="(\d+)"', html)]


def _lotes(html: str) -> dict[str, str]:
    """Lo que dice la columna «Lotes» de cada posición, por su nombre."""
    return {
        texto(elemento(fila, "[data-partida]")): texto(elemento(fila, "[data-lotes]"))
        for fila in elementos(html, "[data-posicion]")
    }


def test_con_los_dos_tipos_la_vivienda_va_primero_y_cada_presupuesto_bajo_el_suyo(
    client, obra, control, presupuesto, accesos
):
    # El dato: «Accesos» va antes en el alfabeto; ordenar solo por nombre lo pondría primero.
    assert accesos.nombre < presupuesto.nombre

    html = _pantalla(client, control, contrato(obra, control))

    vivienda, urbanizacion = elementos(html, "[data-tipo-de-presupuesto]")
    assert texto(elemento(vivienda, "[data-encabezado-de-tipo]")) == "Vivienda"
    assert texto(elemento(urbanizacion, "[data-encabezado-de-tipo]")) == "Urbanización"
    assert _presupuestos(vivienda) == [presupuesto.pk]
    assert _presupuestos(urbanizacion) == [accesos.pk]


def test_el_encabezado_de_cada_presupuesto_dice_su_tipo(
    client, obra, control, presupuesto, accesos
):
    html = _pantalla(client, control, contrato(obra, control))

    assert [_encabezado(s) for s in elementos(html, "[data-presupuesto]")] == [
        f"{presupuesto.nombre} · Vivienda",
        "Accesos · Urbanización",
    ]


def test_con_un_solo_tipo_no_hay_encabezados_de_tipo(client, obra, control, presupuesto):
    html = _pantalla(client, control, contrato(obra, control))

    assert elementos(html, "[data-encabezado-de-tipo]") == []
    # Control positivo: la pantalla sí trae el presupuesto, con su tipo en su encabezado.
    (seccion,) = elementos(html, "[data-presupuesto]")
    assert _encabezado(seccion) == f"{presupuesto.nombre} · Vivienda"


def test_una_posicion_de_urbanizacion_no_habla_de_lotes(
    client, obra, control, presupuesto, accesos, muros
):
    elegido = contrato(obra, control)
    edificio_1, _ = vigente.posiciones(accesos)
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Entra(edificio_1.clave, edificio_1.partidas, D("250")),
    )
    con_alcance(elegido, muros["Muro N2"], D("100"), 1, 2)

    html = _pantalla(client, control, elegido)

    urbanizacion = _lotes(elemento(html, f"[data-presupuesto={accesos.pk}]"))
    assert list(urbanizacion.values()) == ["en el contrato", ""]
    assert "sin lotes" not in html.lower()
    # Control positivo: la vivienda sí cuenta sus lotes, en el contrato y fuera de él.
    vivienda = _lotes(elemento(html, f"[data-presupuesto={presupuesto.pk}]"))
    assert vivienda["Muro N2"] == "en el contrato · 2 lotes"
    assert vivienda["Muro PB"] == "3 lotes"


def test_una_posicion_de_vivienda_en_el_contrato_dice_cuantos_lotes_tiene_ahi(
    client, obra, control, presupuesto, muros
):
    elegido = con_alcance(contrato(obra, control), muros["Muro N1"], D("10"), 3)

    vivienda = _lotes(_pantalla(client, control, elegido))

    assert vivienda == {
        "Muro PB": "3 lotes",
        "Muro N1": "en el contrato · 1 lote",
        "Muro N2": "3 lotes",
        "Muro N3": "3 lotes",
    }
