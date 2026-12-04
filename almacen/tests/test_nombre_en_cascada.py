"""«¿A qué partida?» de una salida del almacén dibuja el nombre de la partida en cascada, como
«¿Para qué partida?» de la requisición: en la lista de posiciones, el agrupador una vez sobre sus
partidas seguidas; en «De su requisición», que no va en el orden del árbol, el agrupador se repite
donde sus partidas no quedan seguidas.

Los datos: la cimentación de `con_cimentacion_y_losas` en dos edificios, con la excavación, las
contraligas (de varios conceptos) y la losa plana en «CIMENTACION EDIFICIO», y la malla de la
«LOSA N1»."""

import pytest
from django.urls import reverse

from almacen import salidas
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import Insumo
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EXCAVACION,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from tests.elementos import abarca, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def datos():
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    control, almacenista = crear_usuario("control"), crear_usuario("almacenista")
    asignar(control, "control-de-obra", obra)
    asignar(almacenista, "almacenista", obra)

    def de_opus(*ids):
        return [renglon_de_opus(presupuesto, i) for i in ids]

    def elegir(*ids):
        return partidas.elegir(control, presupuesto, de_opus(*ids)).creadas

    cimentacion = [concepto_de_la_cimentacion(1, c) for c in CONTRALIGAS]
    p = {
        "contraligas": partidas.juntar(
            control, presupuesto, de_opus(*cimentacion), "Contraligas"
        ).creadas,
        "excavacion": elegir(concepto_de_la_cimentacion(1, EXCAVACION)),
        "losa_plana": elegir(concepto_de_la_cimentacion(1, LOSA_PLANA)),
        "malla": elegir(concepto_de_la_losa(1, 1, MALLA_DE_LOSA)),
    }
    return obra, almacenista, p


@pytest.fixture
def de_su_requisicion(datos):
    """Las propuestas de «De su requisición», en un orden que no es el del árbol: la losa plana
    del Edificio 2, la malla y las contraligas del 2."""
    _, _, p = datos
    propuestas = [p["losa_plana"][1], p["malla"][1], p["contraligas"][1]]
    salidas.registrar_propuestas("prueba-en-cascada", lambda insumo: propuestas)
    yield propuestas
    salidas.registrar_propuestas("prueba-en-cascada", None)


def _pagina(client, obra, almacenista, *, otro_concepto=False) -> str:
    """«¿A qué partida?»; con propuestas se llega por «Agregar otra partida» (`otro_concepto`)
    desde la captura por concepto (spec #667)."""
    insumo = Insumo.objects.filter(obra=obra, clave="MAT-CONCRETO").get()
    client.force_login(almacenista)
    url = reverse("almacen:nueva_salida", args=[obra.pk]) + f"?insumo={insumo.pk}"
    return client.get(url + ("&otro=1" if otro_concepto else "")).text


def test_en_las_posiciones_el_agrupador_sale_una_vez_sobre_sus_partidas(client, datos):
    obra, almacenista, p = datos

    html = _pagina(client, obra, almacenista)
    excavacion, contraligas, losa_plana = (
        elemento(html, f'[data-posicion="{p[c][0].pk}"]')
        for c in ("excavacion", "contraligas", "losa_plana")
    )
    agrupador = elemento(excavacion, "[data-agrupador]")

    assert (texto(agrupador), abarca(agrupador)) == ("CIMENTACION EDIFICIO", 3)
    assert "data-agrupador" not in contraligas
    assert "data-agrupador" not in losa_plana
    assert texto(elemento(contraligas, "[data-partida]")) == "CIMENTACION EDIFICIO › Contraligas"
    # Control: la malla, sola en su agrupador, lleva el suyo.
    malla = elemento(html, f'[data-posicion="{p["malla"][0].pk}"]')
    assert texto(elemento(malla, "[data-agrupador]")) == "LOSA N1"


def test_en_de_su_requisicion_el_agrupador_se_repite_si_sus_partidas_no_van_seguidas(
    client, datos, de_su_requisicion
):
    obra, almacenista, _ = datos

    html = _pagina(client, obra, almacenista, otro_concepto=True)
    filas = [elemento(html, f'[data-propuesta="{p.pk}"]') for p in de_su_requisicion]
    agrupadores = [elemento(fila, "[data-agrupador]") for fila in filas]

    assert [texto(a) for a in agrupadores] == [
        "CIMENTACION EDIFICIO",
        "LOSA N1",
        "CIMENTACION EDIFICIO",
    ]
    assert [abarca(a) for a in agrupadores] == [1, 1, 1]
    assert [texto(elemento(f, "[data-partida]")) for f in filas] == [
        p.nombre for p in de_su_requisicion
    ]
    # La liga de cada propuesta lleva a su partida, la del Edificio 2.
    assert f"p={de_su_requisicion[2].pk}" in elemento(filas[2], "[data-partida]")
    # Control: fuera de «De su requisición», la lista de posiciones sigue completa.
    assert len(elementos(html, "[data-posicion]")) == 4
