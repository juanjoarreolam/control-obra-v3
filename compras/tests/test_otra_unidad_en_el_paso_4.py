"""«Otra unidad…» junto al selector de unidad de cada insumo del paso 4 de la requisición
(`almacen/_selector_de_unidad.html`). Con JavaScript abre la ventana (las pruebas en navegador:
`test_ventana_de_unidad_en_navegador.py`); sin él, es un enlace a la página de unidades que
regresa al paso 4.

El máx de la unidad que se da de alta con la página abierta: su molde lleva una parte por lote, y
la ruta de convertir da lo mismo que la página al recargarla. Los lotes son Muros de los edificios
1 y 2: en cada uno, 4 bulto de cemento MAT-CEM y 0.8 m3 de arena MAT-ARE."""

import datetime
import html
import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from almacen import unidades
from compras import previas, requisiciones
from compras.tests.utiles import arboleda, por_motivar
from tests.capturas import capturas
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _paso_4(g, requisicion, *insumos, lotes=(1,)) -> str:
    url = reverse("compras:agregar", args=[requisicion.pk])
    partidas = "&".join(f"p={g.muros(lote).pk}" for lote in lotes)
    return f"{url}?{partidas}" + "".join(f"&insumo={i.pk}" for i in insumos)


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def _atributo(etiqueta: str, nombre: str) -> str:
    return html.unescape(re.search(rf'{nombre}="([^"]*)"', etiqueta).group(1))


def _bloque(pagina: str, insumo) -> str:
    return elemento(pagina, f"[data-insumo={insumo.pk}]")


def _al_darla_de_alta(client, pagina: str, insumo, unidad) -> dict:
    """Los máx que static/js/capturas.js le pide al almacén para `unidad`, que `pagina` aún no
    trae: la ruta y los decimales del selector del bloque del insumo y la consulta de su molde."""
    bloque = _bloque(pagina, insumo)
    selector = elemento(bloque, f"[data-selector-de-unidad={insumo.pk}]")
    molde = elemento(bloque, "[data-molde-de-unidad]")
    eleccion = urlencode({"a": unidad.pk, "decimales": _atributo(selector, "data-decimales")})
    ruta = _atributo(selector, "data-convertir")
    respuesta = client.get(f"{ruta}?{_atributo(molde, 'data-en-opus')}&{eleccion}")
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()["topes"]


def _al_recargar(client, url: str, insumo, unidad) -> tuple[str, str]:
    """El máx y lo más sin motivo de `unidad` en el bloque del insumo, como trae la página."""
    (captura,) = capturas(_bloque(client.get(url).text, insumo))
    (suya,) = [u for u in captura if u["opcion"] == str(unidad.pk)]
    return suya["tope"], suya["sin-motivo"]


def _pide_motivo(client, url: str, insumo, unidad, cantidad: str) -> bool:
    """Captura `cantidad` del insumo en `unidad`, sin motivo. ¿La rechaza por falta de motivo? Si
    no, el renglón queda agregado."""
    datos = {f"cantidad-{insumo.pk}": cantidad, f"unidad-{insumo.pk}": unidad.pk}
    respuesta = client.post(url, datos)
    if respuesta.status_code == 302:
        return False
    assert respuesta.status_code == 200
    assert "Rebasa el saldo por requisitar" in elemento(
        _bloque(respuesta.text, insumo), "[data-motivo]"
    )
    return True


def test_sin_javascript_otra_unidad_lleva_a_la_pagina_de_unidades_y_regresa_al_paso_4(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    paso_4 = _paso_4(g, requisicion, cemento, arena)
    client.force_login(g.residente)

    selector = elemento(client.get(paso_4).text, f"[data-selector-de-unidad={arena.pk}]")
    enlace = elemento(selector, "[data-otra-unidad]")
    assert "Otra unidad…" in enlace
    respuesta = client.post(_href(enlace), {"nombre": "PZA", "factor": "0.0005"})

    assert respuesta.url == paso_4
    de_vuelta = client.get(paso_4).text
    assert "1 PZA = 0.0005 m3" in elemento(de_vuelta, f"#id_unidad-{arena.pk}")
    # Control: el cemento es de otra clave, y su «Otra unidad…» lleva a su propia página.
    assert "PZA" not in elemento(de_vuelta, f"#id_unidad-{cemento.pk}")
    del_cemento = elemento(
        elemento(de_vuelta, f"[data-selector-de-unidad={cemento.pk}]"), "[data-otra-unidad]"
    )
    assert _href(del_cemento).startswith(reverse("compras:unidades", args=[cemento.pk]) + "?")


def test_el_max_de_la_recien_dada_de_alta_baja_cada_lote_como_al_recargar(client, g):
    """Quedan 0.33335 m3 de arena en cada lote, el campo es de 4 decimales y PZA = 0.00672 m3: cada
    lote baja a 49.6056 PZA. Bajar la suma daría 99.2113; bajar los máx ya bajados en m3, 99.1964,
    y 99.2 pediría un motivo que el servidor no pide."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    for lote in (1, 2):
        ya_van = [requisiciones.PorAgregar(arena, D("0.46665"))]
        requisiciones.agregar_varios(requisicion, [g.muros(lote)], ya_van)
    url = _paso_4(g, requisicion, cemento, arena, lotes=(1, 2))
    client.force_login(g.residente)
    pagina = client.get(url).text
    pza = unidades.definir(g.compras, arena, "PZA", D("0.00672"))

    assert _al_darla_de_alta(client, pagina, arena, pza) == {
        "tope": {"campo": "99.2112", "texto": "99.2112"},
        "sin-motivo": {"campo": "99.2112", "texto": "99.2112"},
    }
    assert _al_recargar(client, url, arena, pza) == ("99.2112", "99.2112")
    assert _pide_motivo(client, url, arena, pza, "99.22")  # control
    assert not _pide_motivo(client, url, arena, pza, "99.2")
    # Cada lote ya tenía su renglón de arena en m3: los 49.6 PZA se le suman en m3 (ADR 0026),
    # 0.333312 m3 a 4 decimales.
    assert sorted((r.unidad, r.cantidad) for r in requisicion.renglones.filter(insumo=arena)) == [
        ("m3", D("0.79995")),
        ("m3", D("0.79995")),
    ]
    assert por_motivar(requisicion) == []


def test_si_el_saldo_de_la_obra_limita_el_max_el_umbral_del_motivo_es_el_de_los_lotes(client, g):
    """194 de los 195.60612 bulto de la obra se compraron antes del corte, sin partida: quedan
    1.60612 en la obra y 8 en los dos lotes. En PZA, el saldo de la obra baja de una vez a 239.0059
    (bajado antes a 4 decimales en bulto daría 239.0029) y los lotes, cada uno a 595.238, suman
    1190.476 (bajados juntos, 1190.4761)."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    compra = {
        "clave": "MAT-CEM",
        "cantidad": 194,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, 1),
    }
    previas.guardar(g.compras, g.obra, compra)
    requisicion = requisiciones.crear(g.residente, g.obra)
    url = _paso_4(g, requisicion, arena, cemento, lotes=(1, 2))
    client.force_login(g.residente)
    pagina = client.get(url).text
    pza = unidades.definir(g.compras, cemento, "PZA", D("0.00672"))

    assert _al_darla_de_alta(client, pagina, cemento, pza) == {
        "tope": {"campo": "239.0059", "texto": "239.0059"},
        "sin-motivo": {"campo": "1190.476", "texto": "1,190.476"},
    }
    assert _al_recargar(client, url, cemento, pza) == ("239.0059", "1190.476")
    assert _pide_motivo(client, url, cemento, pza, "1190.48")  # control
    assert not _pide_motivo(client, url, cemento, pza, "1190.4")  # rebasa el máx, no los lotes
    assert por_motivar(requisicion) == []


@pytest.mark.parametrize("escrito", ["1.0", "1"])
def test_el_max_de_la_recien_dada_de_alta_se_escribe_con_los_decimales_de_sus_partes(
    client, g, escrito
):
    """Los dos lotes de 0.8 m3 son 0.5 caja cada uno: el máx es «1.0». Con «1», en enteros no
    cabe sin pasar a un lote de lo suyo, y `repartir` baja a décimos: cada lote recibe 0.5 caja,
    sin motivo (spec #753, A6)."""
    arena = g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    url = _paso_4(g, requisicion, arena, lotes=(1, 2))
    client.force_login(g.residente)
    pagina = client.get(url).text
    caja = unidades.definir(g.compras, arena, "caja", D("1.6"))

    assert _al_darla_de_alta(client, pagina, arena, caja) == {
        "tope": {"campo": "1.0", "texto": "1"},
        "sin-motivo": {"campo": "1.0", "texto": "1"},
    }
    assert _al_recargar(client, url, arena, caja) == ("1.0", "1.0")
    datos = {f"cantidad-{arena.pk}": "1.1", f"unidad-{arena.pk}": caja.pk}
    con_1_1 = client.post(url, datos)  # control
    assert "Rebasa el saldo por requisitar por 0.1 caja: escribe el motivo." in elemento(
        _bloque(con_1_1.text, arena), "[data-motivo]"
    )
    assert not _pide_motivo(client, url, arena, caja, escrito)
    assert sorted((r.unidad, r.cantidad) for r in requisicion.renglones.all()) == [
        ("caja", D("0.5")),
        ("caja", D("0.5")),
    ]
    assert por_motivar(requisicion) == []
