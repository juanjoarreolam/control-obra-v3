"""Las listas de pk que «Agregar por partida» y «Agregar por insumo» leen de la dirección (`?p=`,
`?insumo=`, `?lote=`, `?presupuesto=`, `?fuera=`) con un pk de 4,301 cifras: se ignora, como un pk
que no existe, y el bueno de la misma lista sí cuenta. Antes del lector común (`cuentas.enviados`,
tarjeta 10 de la revisión del 9 dic 2026), `int` no leía más de 4,300 cifras: error 500."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import EDIFICIOS, arboleda, tres_presupuestos
from presupuesto.tests.utiles import unica_cimentacion_fuera_de_los_lotes
from tests.elementos import elemento, elementos, texto
from tests.enviados import MUY_LARGO

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _con_el_largo(pks: list[int]) -> list[str]:
    """La lista de la dirección con el pk bueno y, después, uno de 4,301 cifras."""
    return [*map(str, pks), MUY_LARGO]


def _bloques(html: str) -> list[int]:
    """Los insumos del paso de las cantidades de «Agregar por partida», en su orden."""
    return [int(re.search(r'data-insumo="(\d+)"', b)[1]) for b in elementos(html, "[data-bloque]")]


@pytest.mark.parametrize("lista", ["p", "insumo"])
def test_agregar_por_partida_ignora_el_pk_de_4301_cifras_y_cuenta_el_bueno(client, g, lista):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    en_la_direccion = {"p": [g.muros(1).pk], "insumo": [cemento.pk]}
    en_la_direccion[lista] = _con_el_largo(en_la_direccion[lista])

    respuesta = client.get(reverse("compras:agregar", args=[borrador.pk]), en_la_direccion)

    assert respuesta.status_code == 200
    # Control: con la partida y el insumo buenos llega al paso de las cantidades, del cemento.
    assert _bloques(respuesta.text) == [cemento.pk]


def _por_insumo(client, requisicion, en_la_direccion):
    return client.get(reverse("compras:agregar_por_insumo", args=[requisicion.pk]), en_la_direccion)


def _marcados(html: str) -> list[int]:
    """Los insumos que el paso 1 de «Agregar por insumo» trae marcados."""
    lista = elemento(html, "[data-lista-de-insumos]")
    return [
        int(re.search(r'data-insumo="(\d+)"', fila)[1])
        for fila in elementos(lista, "[data-insumo]")
        if " checked" in fila
    ]


def _celdas(html: str, insumo) -> set[int]:
    """Las partidas con una celda del insumo en el paso de las cantidades."""
    de_insumo = elemento(html, f"[data-de-insumo={insumo.pk}]")
    return {int(pk) for pk in re.findall(rf'data-celda="q-{insumo.pk}-(\d+)"', de_insumo)}


def test_agregar_por_insumo_ignora_el_insumo_de_4301_cifras_en_los_tres_pasos(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    insumos = _con_el_largo([cemento.pk])
    lote = g.muros(1).lote

    paso_1 = _por_insumo(client, borrador, {"insumo": insumos})
    paso_2 = _por_insumo(client, borrador, {"insumo": insumos, "lotes": "1"})
    paso_3 = _por_insumo(
        client, borrador, {"insumo": insumos, "lote": [lote.pk], "cantidades": "1"}
    )

    assert paso_1.status_code == paso_2.status_code == paso_3.status_code == 200
    # Control: el cemento cuenta en cada paso.
    assert _marcados(paso_1.text) == [cemento.pk]
    assert texto(elemento(paso_2.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _celdas(paso_3.text, cemento) == {g.cimentacion(1).pk, g.muros(1).pk}


def test_agregar_por_insumo_ignora_el_lote_de_4301_cifras(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    respuesta = _por_insumo(
        client,
        borrador,
        {"insumo": [cemento.pk], "lote": _con_el_largo([g.muros(2).lote.pk]), "cantidades": "1"},
    )

    assert respuesta.status_code == 200
    # Control: el lote bueno cuenta, y solo él.
    assert _celdas(respuesta.text, cemento) == {g.cimentacion(2).pk, g.muros(2).pk}


def test_agregar_por_insumo_ignora_el_presupuesto_sin_lotes_de_4301_cifras(client):
    t = tres_presupuestos()
    borrador = requisiciones.crear(t.residente, t.obra)
    client.force_login(t.residente)
    cemento = t.insumo("MAT-CEM")
    accesos = t.presupuestos["Accesos"]

    respuesta = _por_insumo(
        client,
        borrador,
        {"insumo": [cemento.pk], "presupuesto": _con_el_largo([accesos.pk]), "cantidades": "1"},
    )

    assert respuesta.status_code == 200
    # Control: «Accesos», el presupuesto sin lotes marcado, trae sus partidas.
    assert _celdas(respuesta.text, cemento) == {t.partida("Accesos", e).pk for e in EDIFICIOS}


def test_agregar_por_insumo_ignora_fuera_de_los_lotes_de_4301_cifras(client, g):
    control = get_user_model().objects.get(username="control")
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, control)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")

    respuesta = _por_insumo(
        client,
        borrador,
        {"insumo": [cemento.pk], "fuera": _con_el_largo([g.presupuesto.pk]), "cantidades": "1"},
    )

    assert respuesta.status_code == 200
    # Control: «Fuera de los lotes» del presupuesto bueno trae la Cimentación que quedó fuera.
    assert _celdas(respuesta.text, cemento) == {fuera.pk}
