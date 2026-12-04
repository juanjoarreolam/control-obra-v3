"""«Por agrupador | Cada partida» en la requisición sin enviar (#632).

En el sintético, «Muros» de cada edificio se llama aquí «MURO N1» y trae dos conceptos de muro,
elegidos como partidas con nombre corto «Malla» y «Concreto» (40 m2 cada uno: 4 bulto de cemento
por lote); «Cimentación», un agrupador, va antes en el árbol y es su propio agrupador."""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import archivo_sintetico, renglon_de_opus
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

EDIFICIOS = {1: 20, 2: 10, 3: 30}  # el renglón de Opus de cada «Entrega de Edificio n»


def _con_muro_de_dos_conceptos() -> bytes:
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["Descripcion"] == "Muros":
            renglon["Descripcion"] = "MURO N1"
    segundos = []
    for rid in EDIFICIOS.values():
        primero = next(r for r in renglones if r["RenglonDePresupuestoId"] == rid + 2)
        segundos.append({**primero, "RenglonDePresupuestoId": rid + 5, "Indice": 2})
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("67298.40")}
    return archivo_sintetico(renglones=[*renglones, *segundos], proyecto=proyecto)


class Obra:
    def __init__(self):
        self.g = arboleda(contenido=_con_muro_de_dos_conceptos(), con_partidas=False)
        control = get_user_model().objects.get(username="control")
        presupuesto = self.g.presupuesto
        malla, concreto = (renglon_de_opus(presupuesto, EDIFICIOS[1] + i) for i in (2, 5))
        cimentacion = renglon_de_opus(presupuesto, EDIFICIOS[1] + 3)
        partidas.elegir(
            control,
            presupuesto,
            [cimentacion, malla, concreto],
            nombres={malla: "Malla", concreto: "Concreto"},
        )
        self.partidas = {(p.nombre, p.lote.nombre): p for p in vigente.partidas(presupuesto)}

    def partida(self, nombre: str, edificio: int):
        return self.partidas[(nombre, f"Entrega de Edificio {edificio}")]


@pytest.fixture
def o():
    return Obra()


def _borrador(o, *, con_el_2=False):
    cemento = o.g.insumo("MAT-CEM")
    borrador = requisiciones.crear(o.g.residente, o.g.obra)
    requisiciones.agregar(borrador, [o.partida("MURO N1 › Malla", 1)], cemento, D("2"))
    requisiciones.agregar(borrador, [o.partida("MURO N1 › Concreto", 1)], cemento, D("3"))
    requisiciones.agregar(borrador, [o.partida("Cimentación", 1)], cemento, D("1"))
    if con_el_2:
        requisiciones.agregar(borrador, [o.partida("MURO N1 › Malla", 2)], cemento, D("4"))
    return borrador


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(url, en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _partidas(html: str) -> list[tuple[str, str]]:
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(html, "[data-partidas]"), "[data-partida]")
    ]


def _agrupadores(html: str) -> list[tuple[str, str]]:
    return [
        (texto(elemento(uno, "[data-nombre]")), texto(elemento(uno, "[data-cantidad]")))
        for uno in elementos(elemento(html, "[data-partidas]"), "[data-agrupador]")
    ]


def _tenues(html: str) -> list[str]:
    """Lo tenue antes de «›» en cada partida de la tabla."""
    return [
        texto(elemento(una, "[data-su-agrupador]")) if "data-su-agrupador" in una else ""
        for una in elementos(elemento(html, "[data-partidas]"), "[data-partida]")
    ]


def test_cada_partida_lista_las_partidas_con_su_agrupador_tenue(client, o):
    borrador = _borrador(o)
    client.force_login(o.g.residente)

    html = _pantalla(client, borrador, insumo=o.g.insumo("MAT-CEM").pk)

    assert _partidas(html) == [
        ("Cimentación · 1 lote", "1 bulto"),
        ("MURO N1 › Malla · 1 lote", "2 bulto"),
        ("MURO N1 › Concreto · 1 lote", "3 bulto"),
    ]
    # «Cimentación» es agrupador: su nombre solo, sin «›».
    assert _tenues(html) == ["", "MURO N1 ›", "MURO N1 ›"]
    assert _agrupadores(html) == []


def test_por_agrupador_suma_las_partidas_de_cada_agrupador(client, o):
    borrador = _borrador(o)
    client.force_login(o.g.residente)

    html = _pantalla(client, borrador, insumo=o.g.insumo("MAT-CEM").pk, vista="agrupador")

    # «Cimentación», que es agrupador, es su propio agrupador.
    assert _agrupadores(html) == [
        ("Cimentación · 1 partida", "1 bulto"),
        ("MURO N1 · 2 partidas", "5 bulto"),
    ]
    assert _partidas(html) == []


def test_por_agrupador_vale_con_todos_los_lotes_y_con_un_lote_elegido(client, o):
    borrador = _borrador(o, con_el_2=True)
    cemento = o.g.insumo("MAT-CEM")
    client.force_login(o.g.residente)

    todos = _pantalla(client, borrador, insumo=cemento.pk, vista="agrupador")
    el_2 = _pantalla(
        client,
        borrador,
        insumo=cemento.pk,
        lote=o.partida("MURO N1 › Malla", 2).lote_id,
        vista="agrupador",
    )

    # «Malla» en dos lotes sigue siendo una partida.
    assert _agrupadores(todos) == [
        ("Cimentación · 1 partida", "1 bulto"),
        ("MURO N1 · 2 partidas", "9 bulto"),
    ]
    assert _agrupadores(el_2) == [("MURO N1 · 1 partida", "4 bulto")]


def test_con_un_lote_elegido_cada_partida_lleva_su_agrupador_tenue(client, o):
    borrador = _borrador(o)
    client.force_login(o.g.residente)

    html = _pantalla(
        client,
        borrador,
        insumo=o.g.insumo("MAT-CEM").pk,
        lote=o.partida("Cimentación", 1).lote_id,
    )

    assert _partidas(html) == [
        ("Cimentación", "1 bulto"),
        ("MURO N1 › Malla", "2 bulto"),
        ("MURO N1 › Concreto", "3 bulto"),
    ]
    assert _tenues(html) == ["", "MURO N1 ›", "MURO N1 ›"]


def _vista_elegida(html: str) -> str:
    vistas = elemento(html, "[data-vistas]")
    (elegida,) = [
        texto(una)
        for una in elementos(vistas, "[data-vista]")
        if 'aria-current="page"' in una.split(">", 1)[0]
    ]
    return elegida


def _enlace(html: str, donde: str, marca: str) -> str:
    """El href del enlace dentro del elemento `marca` de `donde`."""
    return re.search(r'href="([^"]+)"', elemento(elemento(html, donde), marca)).group(1)


def test_sin_vista_en_la_direccion_es_cada_partida(client, o):
    borrador = _borrador(o)
    client.force_login(o.g.residente)

    html = _pantalla(client, borrador)

    assert _vista_elegida(html) == "Cada partida"
    # Control: la otra se elige con la dirección.
    assert _vista_elegida(_pantalla(client, borrador, vista="agrupador")) == "Por agrupador"


def test_por_agrupador_se_conserva_al_elegir_otro_insumo_y_despues_un_lote(client, o):
    borrador = _borrador(o)
    arena = o.g.insumo("MAT-ARE")
    requisiciones.agregar(borrador, [o.partida("MURO N1 › Malla", 1)], arena, D("0.1"))
    client.force_login(o.g.residente)
    url = reverse("compras:requisicion", args=[borrador.pk])

    # Abre la arena, el primer insumo, y elige «Por agrupador» con su enlace.
    html = _pantalla(client, borrador)
    por_agrupador = _enlace(html, "[data-vistas]", '[data-vista="agrupador"]')
    html = client.get(url + unescape(por_agrupador)).text
    assert _vista_elegida(html) == "Por agrupador"

    # Elige el cemento en la lista y después el Edificio 1 en la tabla de lotes.
    cemento = o.g.insumo("MAT-CEM")
    otro = _enlace(html, "[data-insumos]", f'[data-insumo="{cemento.pk}"]')
    html = client.get(url + unescape(otro)).text
    assert _vista_elegida(html) == "Por agrupador"
    assert _agrupadores(html) == [
        ("Cimentación · 1 partida", "1 bulto"),
        ("MURO N1 · 2 partidas", "5 bulto"),
    ]
    lote = o.partida("Cimentación", 1).lote_id
    un_lote = _enlace(html, "[data-lotes]", f'[data-lote="{lote}"]')
    html = client.get(url + unescape(un_lote)).text
    assert _vista_elegida(html) == "Por agrupador"
    assert "Entrega de Edificio 1" in elemento(html, "[data-partidas]")
    assert _agrupadores(html) == [
        ("Cimentación · 1 partida", "1 bulto"),
        ("MURO N1 · 2 partidas", "5 bulto"),
    ]

    # Y «Cada partida» vuelve a la misma lectura del lote, sin la vista.
    cada = _enlace(html, "[data-vistas]", '[data-vista="partida"]')
    html = client.get(url + unescape(cada)).text
    assert _vista_elegida(html) == "Cada partida"
    assert _partidas(html)[0] == ("Cimentación", "1 bulto")
