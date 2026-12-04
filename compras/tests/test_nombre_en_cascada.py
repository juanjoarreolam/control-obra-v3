"""«¿Para qué partida?» dibuja el nombre de la partida en cascada: el agrupador en su columna, una
sola vez sobre sus partidas seguidas, y cada partida con lo suyo; el lector de pantalla oye el
nombre entero.

Los datos: la cimentación de `con_cimentacion_y_losas` en dos edificios, con tres partidas en
«CIMENTACION EDIFICIO» (la excavación y la losa plana, de un concepto; las contraligas, de varios
conceptos, ADR 0020), la malla de la «LOSA N1», sola en su agrupador, y la «LOSA N2» entera, una
partida de agrupador, sin «›»."""

import re
from html import unescape

import pytest
from django.urls import reverse

from compras import requisiciones
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from tests.elementos import a_la_vista, abarca, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def pagina(client):
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)

    def de_opus(*ids):
        return [renglon_de_opus(presupuesto, i) for i in ids]

    cimentacion = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    elegidas = {
        "contraligas": partidas.juntar(control, presupuesto, de_opus(*cimentacion), "Contraligas"),
        "excavacion": partidas.elegir(
            control, presupuesto, de_opus(concepto_de_la_cimentacion(1, EXCAVACION))
        ),
        "losa_plana": partidas.elegir(
            control, presupuesto, de_opus(concepto_de_la_cimentacion(1, LOSA_PLANA))
        ),
        "malla": partidas.elegir(
            control, presupuesto, de_opus(concepto_de_la_losa(1, 1, MALLA_DE_LOSA))
        ),
        "losa_n2": partidas.elegir(control, presupuesto, de_opus(losa(1, 2))),
    }
    # La del Edificio 1 de cada una: la que identifica su posición.
    de_cada_una = {clave: e.creadas[0] for clave, e in elegidas.items()}
    requisicion = requisiciones.crear(residente, obra)
    client.force_login(residente)
    html = client.get(reverse("compras:agregar", args=[requisicion.pk])).text
    return html, de_cada_una


def _fila(html: str, partida) -> str:
    return elemento(html, f"[data-posicion={partida.pk}]")


def test_el_agrupador_sale_una_vez_sobre_sus_partidas_seguidas(pagina):
    html, p = pagina

    de_la_cimentacion = [_fila(html, p[c]) for c in ("excavacion", "contraligas", "losa_plana")]
    primera, *las_demas = de_la_cimentacion
    agrupador = elemento(primera, "[data-agrupador]")

    assert texto(agrupador) == "CIMENTACION EDIFICIO"
    assert abarca(agrupador) == 3
    # Las que siguen no repiten el agrupador.
    for fila in las_demas:
        assert "data-agrupador" not in fila
    # Control: un agrupador con una sola partida también lleva su celda, que abarca solo esa.
    de_la_malla = elemento(_fila(html, p["malla"]), "[data-agrupador]")
    assert (texto(de_la_malla), abarca(de_la_malla)) == ("LOSA N1", 1)


def test_cada_partida_muestra_lo_suyo_y_el_lector_oye_el_nombre_entero(pagina):
    html, p = pagina

    contraligas = elemento(_fila(html, p["contraligas"]), "[data-partida]")
    losa_plana = elemento(_fila(html, p["losa_plana"]), "[data-partida]")

    assert a_la_vista(contraligas) == "Contraligas"
    assert texto(contraligas) == "CIMENTACION EDIFICIO › Contraligas" == p["contraligas"].nombre
    # La de un concepto, con la descripción de Opus del concepto.
    assert texto(losa_plana) == p["losa_plana"].nombre
    assert a_la_vista(losa_plana) == p["losa_plana"].nombre.removeprefix("CIMENTACION EDIFICIO › ")
    # La celda del agrupador no se lee: el nombre entero ya está en la de la partida.
    assert 'aria-hidden="true"' in elemento(_fila(html, p["excavacion"]), "[data-agrupador]")


def test_la_partida_de_un_agrupador_ocupa_las_dos_columnas(pagina):
    html, p = pagina

    fila = _fila(html, p["losa_n2"])
    celda = elemento(fila, "[data-partida]")

    assert "data-agrupador" not in fila
    assert 'colspan="2"' in celda
    assert texto(celda) == a_la_vista(celda) == p["losa_n2"].nombre
    # Control: la de un concepto no ocupa las dos.
    assert 'colspan="2"' not in elemento(_fila(html, p["malla"]), "[data-partida]")


def test_la_liga_de_cada_partida_sigue_llevando_a_sus_lotes(pagina):
    html, p = pagina

    def liga(partida):
        celda = elemento(_fila(html, partida), "[data-partida]")
        return unescape(re.search(r'href="([^"]+)"', celda)[1])

    assert liga(p["contraligas"]) == f"?p={p['contraligas'].pk}&lotes=1"
    assert liga(p["losa_n2"]) == f"?p={p['losa_n2'].pk}&lotes=1"
    # Una liga por partida: el agrupador no abre nada.
    assert len(elementos(html, "[data-partida]")) == len(elementos(html, "[data-posicion]")) == 5
