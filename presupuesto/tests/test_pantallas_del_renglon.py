"""El renglón del presupuesto dice de qué partida de control es cada fila (spec #329, historias
26 a 29): la que es partida, con su lote y su etiqueta; la que cuelga de una, «en» y su nombre;
el concepto suelto, «sin partida». Solo en la versión vigente.

El prototipo de muros de dos edificios: en el Edificio 1 (rama modelo, replicada al 2) son
partida el agrupador «MURO N1» (etiqueta N1) y la malla del «MURO N2» (etiqueta N2, nombre corto
«Fierro»). La versión vigente (la 2) le agrega a los dos muros del Edificio 1 un curado nuevo:
el del «MURO N1» cuelga de esa partida y el del «MURO N2» está sin partida."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CURADO,
    MALLA,
    con_muros_de_conceptos,
    concepto_del_muro,
    muro,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def muros(client):
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=2)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, muro(1, 1)), renglon_de_opus(presupuesto, malla(1))],
    )
    fierro = PartidaDeControl.objects.get(renglon__opus_id=malla(1))
    partidas.nombrar(control, presupuesto, {fierro: "Fierro"})
    publicar_sintetico(obra, con_muros_de_conceptos(2, con_curado_en=(1,)))
    client.force_login(control)
    return presupuesto


def malla(edificio):
    return concepto_del_muro(edificio, 2, MALLA)


def _pantalla(client, presupuesto, opus_id, version=None) -> str:
    url = reverse("presupuesto:renglon", args=[presupuesto.pk, _pk(presupuesto, opus_id)])
    respuesta = client.get(url if version is None else f"{url}?version={version}")
    assert respuesta.status_code == 200
    return respuesta.text


def _pk(presupuesto, opus_id) -> int:
    return renglon_de_opus(presupuesto, opus_id).pk


def _fila(html, presupuesto, opus_id) -> str:
    return elemento(html, f"[data-fila={_pk(presupuesto, opus_id)}]")


def test_cada_fila_dice_si_es_partida_o_esta_sin_partida(client, muros):
    pantalla = _pantalla(client, muros, muro(1, 2))

    fierro = _fila(pantalla, muros, malla(1))
    cimbra = _fila(pantalla, muros, concepto_del_muro(1, 2, CIMBRA))
    curado = _fila(pantalla, muros, concepto_del_muro(1, 2, CURADO))

    marca = elemento(fierro, "[data-es-partida]")
    assert re.sub(r"<[^>]+>", " ", marca).split()[0] == "partida"  # el texto, no el atributo
    assert "Entrega de Edificio 1" in marca
    assert "N2" in marca
    assert "sin partida" not in fierro
    assert "sin partida" in elemento(cimbra, "[data-sin-partida]")
    assert "sin partida" in elemento(curado, "[data-sin-partida]")
    # «Nuevo en esta versión» es otra marca, y solo la lleva el curado.
    assert "nuevo en esta versión" in elemento(curado, "[data-nuevo]")
    assert "nuevo en esta versión" not in cimbra
    assert "nuevo en esta versión" not in elemento(curado, "[data-sin-partida]")


def test_un_concepto_que_cuelga_de_una_partida_dice_en_cual(client, muros):
    pantalla = _pantalla(client, muros, muro(1, 1))

    cimbra = _fila(pantalla, muros, concepto_del_muro(1, 1, CIMBRA))
    curado = _fila(pantalla, muros, concepto_del_muro(1, 1, CURADO))

    assert "en MURO N1" in elemento(cimbra, "[data-en-partida]")
    assert "en MURO N1" in elemento(curado, "[data-en-partida]")
    assert "nuevo en esta versión" in elemento(curado, "[data-nuevo]")
    assert "sin partida" not in curado
    assert "data-es-partida" not in cimbra


def test_el_lote_marca_su_agrupador_partida_y_no_el_que_solo_contiene_una(client, muros):
    pantalla = _pantalla(client, muros, 1000)

    n1 = _fila(pantalla, muros, muro(1, 1))
    n2 = _fila(pantalla, muros, muro(1, 2))

    assert "N1" in elemento(n1, "[data-es-partida]")
    # «MURO N2» no es partida pero contiene una: ni «sin partida» ni «en».
    assert "MURO N2" in n2
    assert "data-es-partida" not in n2
    assert "data-sin-partida" not in n2
    assert "data-en-partida" not in n2


def test_el_titulo_dice_la_partida_del_renglon_con_su_lote_y_su_etiqueta(client, muros):
    fierro = elemento(_pantalla(client, muros, malla(1)), "[data-partida-del-titulo]")
    dentro = elemento(
        _pantalla(client, muros, concepto_del_muro(2, 1, CONCRETO)), "[data-partida-del-titulo]"
    )
    suelto = _pantalla(client, muros, muro(1, 2))

    assert "MURO N2 › Fierro" in fierro
    assert "Entrega de Edificio 1" in fierro
    assert "N2" in fierro
    # El concreto del Edificio 2 está dentro de la réplica de «MURO N1» de su lote.
    assert "MURO N1" in dentro
    assert "Entrega de Edificio 2" in dentro
    assert "Entrega de Edificio 1" not in dentro
    assert "N1" in dentro
    assert "data-partida-del-titulo" not in suelto
    assert "data-partida-del-titulo" in _pantalla(client, muros, muro(1, 1))  # control


def test_una_version_que_no_es_la_vigente_no_rotula_nada(client, muros):
    anterior = _pantalla(client, muros, muro(1, 2), version=1)
    de_la_partida = _pantalla(client, muros, malla(1), version=1)
    vigente = _pantalla(client, muros, muro(1, 2))

    assert "Malla electrosoldada en muro" in anterior
    assert "Cimbra de muro" in anterior
    for pantalla in (anterior, de_la_partida):
        assert "data-es-partida" not in pantalla
        assert "data-sin-partida" not in pantalla
        assert "data-en-partida" not in pantalla
        assert "data-partida-del-titulo" not in pantalla
    # Control: la misma pantalla en la vigente sí rotula.
    assert "data-es-partida" in vigente
    assert "data-sin-partida" in vigente
