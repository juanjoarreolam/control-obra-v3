"""Lo cargado sin lote en un presupuesto con lotes va bajo su sub-banda «Fuera de los lotes»,
después de los lotes de su partida, también de los retirados, en las listas por partida › lote
(`presupuesto.por_partida`): Compras previas y «Antes de enviar» (ticket #818, ADR 0027). En un
presupuesto sin lotes, lo de la partida va sin sub-banda.

Caso base: Arboleda con «Cimentación» y «Muros» elegidas en el Edificio 1 y replicadas; la
«Cimentación» del Edificio 1 sube arriba del nivel de lotificación. Sin réplicas
(`unica_cimentacion_fuera_de_los_lotes`), la posición se queda sin partida en un lote."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import previas, requisiciones, saldo
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.tests.utiles import (
    cimentacion_del_3_en_el_edificio_4,
    cimentacion_fuera_de_los_lotes,
    partida_de_opus,
    publicar_sintetico,
    unica_cimentacion_fuera_de_los_lotes,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CIMENTACION = "Arboleda sintético · Cimentación"
MUROS = "Arboleda sintético · Muros"
FUERA = "Fuera de los lotes"


@pytest.fixture
def g():
    return arboleda()


def _control():
    return get_user_model().objects.get(username="control")


def _sin_cuenta(banda: str) -> str:
    """El texto de la banda sin su cuenta."""
    return texto(re.sub(r"<span[^>]*data-cuenta[^>]*>.*?</span>", "", banda, flags=re.S))


def _bandas(
    html: str, *, dentro: str, renglon: str
) -> list[tuple[str | None, str | None, list[str]]]:
    """Cada <tbody data-grupo> dentro de `dentro`: (la banda de la partida si la lleva, la del
    lote si la lleva, lo que `renglon`, una expresión con un grupo, lee de cada renglón)."""
    bloques = []
    for bloque in elementos(elemento(html, dentro), "[data-grupo]"):
        bandas = elementos(bloque, "[data-banda]")
        lotes = elementos(bloque, "[data-sub-banda]")
        renglones = re.findall(renglon, bloque)
        bloques.append(
            (
                _sin_cuenta(bandas[0]) if bandas else None,
                _sin_cuenta(lotes[0]) if lotes else None,
                renglones,
            )
        )
    return bloques


# Compras previas.


def _compra(g, partida, dia: int):
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 1,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, dia),
        "partida": partida,
    }
    return previas.guardar(g.compras, g.obra, datos)


def _previas(client, g):
    client.force_login(g.compras)
    pantalla = client.get(reverse("compras:previas", args=[g.obra.pk])).text
    return _bandas(pantalla, dentro="[data-cargadas]", renglon=r'datetime="([^"]+)"')


def test_compras_previas_pone_lo_de_fuera_de_los_lotes_bajo_su_sub_banda(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    _compra(g, g.muros(1), 2)
    _compra(g, fuera, 3)

    assert _previas(client, g) == [
        (CIMENTACION, FUERA, ["2026-08-03"]),
        (MUROS, "Entrega de Edificio 1", ["2026-08-02"]),
    ]


def test_fuera_de_los_lotes_va_despues_de_los_lotes_de_su_partida(client, g):
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    _compra(g, fuera, 2)
    _compra(g, g.cimentacion(2), 3)

    assert _previas(client, g) == [
        (CIMENTACION, "Entrega de Edificio 2", ["2026-08-03"]),
        (None, FUERA, ["2026-08-02"]),
    ]


def test_fuera_de_los_lotes_va_despues_del_lote_retirado(client, g):
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    _compra(g, fuera, 2)
    _compra(g, g.cimentacion(3), 4)
    _compra(g, g.cimentacion(2), 3)
    publicar_sintetico(g.obra, cimentacion_del_3_en_el_edificio_4(arriba=23))

    assert _previas(client, g) == [
        (CIMENTACION, "Entrega de Edificio 2", ["2026-08-03"]),
        (None, "Entrega de Edificio 3 · retirado", ["2026-08-04"]),
        (None, FUERA, ["2026-08-02"]),
    ]


def test_lo_cargado_sin_lote_sigue_fuera_de_los_lotes_si_otra_version_regresa_la_partida(client, g):
    """Se decide por la fila, no por el lote de hoy de la partida: la compra cargada a la
    «Cimentación» del Edificio 1 mientras estuvo fuera de los lotes sigue bajo «Fuera de los lotes»
    cuando otra versión la regresa a su lote, después de lo que se le carga ya con él."""
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    _compra(g, fuera, 2)
    publicar_sintetico(g.obra)
    de_vuelta = g.cimentacion(1)
    assert de_vuelta.pk == fuera.pk  # Control: es la misma partida, otra vez en su lote.
    _compra(g, de_vuelta, 3)

    assert _previas(client, g) == [
        (CIMENTACION, "Entrega de Edificio 1", ["2026-08-03"]),
        (None, FUERA, ["2026-08-02"]),
    ]


def test_en_una_urbanizacion_la_compra_va_bajo_su_partida_sin_sub_banda(client):
    g = arboleda(nivel_de_lotificacion=None)
    _compra(g, partida_de_opus(20), 2)

    assert _previas(client, g) == [
        ("Arboleda sintético · Entrega de Edificio 1", None, ["2026-08-02"]),
    ]


# «Antes de enviar».


def _antes_de_enviar(client, g, cargos: list[tuple[object, str]]):
    """El residente agrega cemento a cada partida de `cargos`; antes de enviar, otra requisición
    se envía con todo el cemento de esas partidas. Lo que «Antes de enviar» agrupa y los renglones
    de la del residente, en el orden de `cargos`."""
    cemento = g.insumo("MAT-CEM")
    mia = requisiciones.crear(g.residente, g.obra)
    mios = [requisiciones.agregar(mia, [p], cemento, D(c))[0] for p, c in cargos]
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    suya = requisiciones.crear(otro, g.obra)
    for partida, _ in cargos:
        todo = saldo.de(partida, cemento).explosion
        requisiciones.agregar(suya, [partida], cemento, todo, motivo="Prueba")
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(reverse("compras:enviar", args=[mia.pk]))

    assert respuesta.status_code == 200
    return _bandas(
        respuesta.text, dentro="[data-renglones]", renglon=r'<textarea name="([^"]+)"'
    ), mios


def test_antes_de_enviar_pone_lo_de_fuera_de_los_lotes_bajo_su_sub_banda(client, g):
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())

    bandas, (de_fuera, de_muros) = _antes_de_enviar(client, g, [(fuera, "2"), (g.muros(1), "3")])

    assert bandas == [
        ("Cimentación", FUERA, [f"motivo-{de_fuera.pk}"]),
        ("Muros", "Entrega de Edificio 1", [f"motivo-{de_muros.pk}"]),
    ]


def test_en_una_urbanizacion_antes_de_enviar_no_pone_sub_banda(client):
    g = arboleda(nivel_de_lotificacion=None)

    bandas, (renglon,) = _antes_de_enviar(client, g, [(partida_de_opus(20), "2")])

    assert bandas == [("Entrega de Edificio 1", None, [f"motivo-{renglon.pk}"])]
