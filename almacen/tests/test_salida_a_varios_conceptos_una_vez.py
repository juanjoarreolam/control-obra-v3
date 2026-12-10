"""La salida del almacén a varios conceptos enviada dos veces registra sus salidas una sola vez
(spec #61, ticket #67; ADR 0032), y el segundo envío lleva a la lista de salidas de la obra con
el mensaje. Datos y ayudas: `almacen.tests.salida_una_vez`; aquí el cemento llegó con
requisiciones a las tres partidas de Muros, así que su salida nueva es la de varios conceptos."""

from decimal import Decimal as D

import pytest

from almacen import libro
from almacen.forms import LA_LISTA_CAMBIO
from almacen.tests.salida_una_vez import (
    TRES_REGISTRADAS,
    YA_ENVIADAS,
    a_varios_conceptos,
    abierta,
    cantidades,
    con_requisiciones,
    en_la_lista,
    errores,
    manda,
    mensajes,
    registradas,
)
from almacen.tests.test_salidas import obra_con_almacen
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico

pytestmark = pytest.mark.django_db

SIN_EXISTENCIA = (
    "Entre todas las partidas salen 6 bulto y hay 0 bulto en el almacén: no se registró ninguna."
)
SIN_CANTIDADES = "Escribe cuánto sale a al menos una partida."


@pytest.fixture
def g():
    g = obra_con_almacen()
    with con_requisiciones(g):
        yield g


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "12")


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


def _abierta(client, g, cemento, por_edificio: dict[int, str]) -> dict:
    """Una apertura de la salida del cemento a varios conceptos, con {edificio: cantidad}."""
    return abierta(client, a_varios_conceptos(g, cemento), cantidades(g, por_edificio))


TRES_DOS_UNO = {1: "3", 2: "2", 3: "1"}


def test_dos_envios_del_mismo_formulario_registran_sus_salidas_una_vez(almacenista, g, cemento):
    url = a_varios_conceptos(g, cemento)
    envio = _abierta(almacenista, g, cemento, TRES_DOS_UNO)

    primero = manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio)

    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]
    assert libro.existencia(cemento) == D("6")
    assert en_la_lista(primero, g.obra) and mensajes(primero) == [TRES_REGISTRADAS]
    assert en_la_lista(segundo, g.obra) and mensajes(segundo) == [YA_ENVIADAS]


def test_el_segundo_envio_sin_existencia_ve_el_mensaje_y_no_el_rechazo(almacenista, g):
    cemento = g.entra("MAT-CEM", "6")
    url = a_varios_conceptos(g, cemento)
    envio = _abierta(almacenista, g, cemento, TRES_DOS_UNO)

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio)

    assert en_la_lista(segundo, g.obra) and mensajes(segundo) == [YA_ENVIADAS]
    assert SIN_EXISTENCIA not in segundo.content.decode()
    assert len(registradas(g)) == 3
    assert libro.existencia(cemento) == 0
    # Control: un formulario nuevo con lo mismo sí ve el rechazo, sin registrar.
    otro = manda(almacenista, url, _abierta(almacenista, g, cemento, TRES_DOS_UNO))
    assert errores(otro) == [SIN_EXISTENCIA]
    assert len(registradas(g)) == 3


def test_atras_con_otras_cantidades_no_cambia_nada(almacenista, g, cemento):
    url = a_varios_conceptos(g, cemento)
    envio = _abierta(almacenista, g, cemento, TRES_DOS_UNO)

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio, cantidades(g, {1: "4", 2: "2", 3: "1"}))

    assert en_la_lista(segundo, g.obra) and mensajes(segundo) == [YA_ENVIADAS]
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]
    assert libro.existencia(cemento) == D("6")


def test_el_segundo_envio_sin_cantidades_ve_el_mensaje_y_la_lista(almacenista, g, cemento):
    url = a_varios_conceptos(g, cemento)
    envio = _abierta(almacenista, g, cemento, TRES_DOS_UNO)

    manda(almacenista, url, envio)
    segundo = manda(almacenista, url, envio, cantidades(g, {1: "", 2: "", 3: ""}))

    assert en_la_lista(segundo, g.obra) and mensajes(segundo) == [YA_ENVIADAS]
    assert SIN_CANTIDADES not in segundo.content.decode()
    assert len(registradas(g)) == 3
    assert libro.existencia(cemento) == D("6")
    # Control: un formulario nuevo sin cantidades sí ve el rechazo, sin registrar.
    otro = manda(
        almacenista,
        url,
        _abierta(almacenista, g, cemento, TRES_DOS_UNO),
        cantidades(g, {1: "", 2: "", 3: ""}),
    )
    assert errores(otro) == [SIN_CANTIDADES]
    assert len(registradas(g)) == 3


def test_el_segundo_envio_tras_quitar_una_partida_ve_el_mensaje_y_no_que_la_lista_cambio(
    almacenista, g, cemento
):
    url = a_varios_conceptos(g, cemento)
    envio = _abierta(almacenista, g, cemento, TRES_DOS_UNO)
    antes_del_cambio = _abierta(almacenista, g, cemento, {3: "1"})
    manda(almacenista, url, envio)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    segundo = manda(almacenista, url, envio)

    assert en_la_lista(segundo, g.obra) and mensajes(segundo) == [YA_ENVIADAS]
    assert LA_LISTA_CAMBIO not in segundo.content.decode()
    assert len(registradas(g)) == 3
    # Control: otro formulario, abierto antes del cambio y enviado por primera vez, se rechaza
    # como hoy, sin registrar.
    rechazado = manda(almacenista, url, antes_del_cambio)
    assert rechazado.redirect_chain == []
    assert errores(rechazado) == [LA_LISTA_CAMBIO]
    assert len(registradas(g)) == 3
    assert libro.existencia(cemento) == D("6")


def test_el_formulario_abierto_de_nuevo_registra_otras_tres_salidas(almacenista, g, cemento):
    url = a_varios_conceptos(g, cemento)
    manda(almacenista, url, _abierta(almacenista, g, cemento, TRES_DOS_UNO))

    otro = manda(almacenista, url, _abierta(almacenista, g, cemento, TRES_DOS_UNO))

    # 3 y 3 rebasan los 4 de la explosión de Muros del Edificio 1: esa queda fuera.
    assert en_la_lista(otro, g.obra) and mensajes(otro) == [
        TRES_REGISTRADAS,
        (
            "Quedó fuera de explosión la de «Muros · Entrega de Edificio 1»: con ella, lo cargado "
            "a la partida rebasa su explosión (o el insumo no está en ella).",
            "warning",
        ),
    ]
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)] * 2
    assert libro.existencia(cemento) == 0
