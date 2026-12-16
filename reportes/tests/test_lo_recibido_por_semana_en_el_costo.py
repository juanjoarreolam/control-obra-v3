"""El real por semana del reporte de costo lleva lo recibido de la bolsa de la obra y de indirectos
con la regla del reporte de la bolsa (spec #94, ticket #106): cada semana, el acumulado al centavo a
su fin menos el de la semana anterior, así que las semanas suman lo recibido de la vista de la obra.

La obra es la de `test_costo` sin nada más (sin costo en estas semanas), con su fecha de corte el
jueves 1 oct, semanas que empiezan en lunes y hoy el martes 20 oct. Compras pide el jueves 1 a
Cemex, con sus renglones, 3 pza a $33.3334 (un renglón de $100.00), y se recibe 1 pza los lunes 5,
12 y 19. Dirección ve la bolsa de la obra; control de obra, no.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa
from compras.models import BolsaDelArticulo
from reportes.tests import test_costo as base
from reportes.tests import test_lo_recibido_de_la_bolsa_al_centavo as de_la_bolsa
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_hoy, g, pedir, _octubre = base._hoy, base.g, de_la_bolsa.pedir, de_la_bolsa._octubre
almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto

LUNES = (5, 12, 19)


def _semanas(client, quien, obra) -> list[tuple[str, str, str]]:
    """Las semanas del reporte por semana que ve `quien`, sin la de antes de la app: el día y mes
    en que empiezan, su real y su real acumulado."""
    client.force_login(quien)
    respuesta = client.get(reverse("reportes:semanas", args=[obra.pk]))
    assert respuesta.status_code == 200
    return [
        (
            re.search(r"Del (\d\d/\d\d)/", fila)[1],
            texto(elemento(fila, "[data-etiqueta=Real]")),
            texto(elemento(fila, '[data-etiqueta="Real acumulado"]')),
        )
        for fila in elementos(respuesta.text, "[data-fila-de-semana]")
        if not elementos(fila, "[data-antes-de-la-app]")
    ]


def _reales(semanas) -> list[str]:
    return [real for _, real, _ in semanas]


def _articulo(g, que: str, cantidad: str, de: str):
    return bolsa.pedir(g.residente, g.obra, que, "pza", D(cantidad), bolsa=de)


def _una_por_semana(pedir, articulo) -> None:
    del_pedido = pedir((articulo, "3", "33.3334"))
    for lunes in LUNES:
        del_pedido.llegan({articulo: "1"}, _octubre(lunes))


def test_las_semanas_de_lo_recibido_de_la_bolsa_suman_el_real_de_la_vista_de_la_obra(
    client, g, pedir
):
    _una_por_semana(pedir, _articulo(g, "Conectores de cobre", "3", BolsaDelArticulo.OBRA))

    semanas = _semanas(client, g.direccion, g.obra)

    # Hoy: $33.33 tres veces, y $99.99 acumulados.
    assert semanas == [
        ("05/10", "$33.33", "$33.33"),
        ("12/10", "$33.34", "$66.67"),
        ("19/10", "$33.33", "$100.00"),
    ]
    de_la_obra = client.get(reverse("reportes:obra", args=[g.obra.pk])).text
    real = elemento(elemento(de_la_obra, "[data-renglon-de-la-bolsa]"), "[data-etiqueta=Real]")
    assert texto(real) == "$100.00" == semanas[-1][2]


def test_control_de_obra_no_ve_lo_recibido_de_la_bolsa_en_ninguna_semana(client, g, pedir):
    _una_por_semana(pedir, _articulo(g, "Conectores de cobre", "3", BolsaDelArticulo.OBRA))

    semanas = _semanas(client, base._control(g), g.obra)

    assert not {"$33.33", "$33.34"} & set(_reales(semanas))
    assert _reales(_semanas(client, g.direccion, g.obra))  # control: dirección sí las ve


def test_lo_de_indirectos_si_lo_ve_control_de_obra_y_direccion_lo_suma_a_la_bolsa(client, g, pedir):
    _una_por_semana(pedir, _articulo(g, "Conectores de cobre", "3", BolsaDelArticulo.OBRA))
    cafe = _articulo(g, "Café para la oficina", "1", BolsaDelArticulo.INDIRECTOS)
    pedir((cafe, "1", "10.00")).llegan({cafe: "1"}, _octubre(12))

    de_control = _semanas(client, base._control(g), g.obra)
    de_direccion = _semanas(client, g.direccion, g.obra)

    assert [(semana, real) for semana, real, _ in de_control] == [
        ("12/10", "$10.00"),
        ("19/10", "$0.00"),
    ]
    assert not {"$33.33", "$33.34"} & set(_reales(de_control))
    assert _reales(de_direccion) == ["$33.33", "$43.34", "$33.33"]


def test_lo_recibido_de_indirectos_una_por_semana_va_igual_para_los_dos(client, g, pedir):
    _una_por_semana(pedir, _articulo(g, "Garrafones de agua", "3", BolsaDelArticulo.INDIRECTOS))

    for quien in (base._control(g), g.direccion):
        # Hoy: $33.33 tres veces.
        assert _reales(_semanas(client, quien, g.obra)) == ["$33.33", "$33.34", "$33.33"], quien
