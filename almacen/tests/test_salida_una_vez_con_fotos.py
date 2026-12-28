"""Una salida rechazada se corrige y se manda otra vez desde la misma pantalla, con sus fotos (spec
#61, ticket #67; ADR 0032): un rechazo no aparta el token, así que el mismo formulario, vuelto a
pintar con el mismo token, se registra al corregirlo, sin el mensaje de ya enviado. Las fotos
siguen opcionales, y una ficha que ya lleva otra salida sirve igual: no hace de token. Datos y
ayudas: `almacen.tests.salida_una_vez`; el bucket de fotos es el doble en memoria
(`archivos_en_memoria`)."""

import json
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas
from almacen.tests.salida_una_vez import (
    REGISTRADA,
    TRES_REGISTRADAS,
    a_la_partida,
    a_varios_conceptos,
    abierta,
    cantidades,
    con_requisiciones,
    en_la_lista,
    en_la_salida,
    errores,
    fuera_de_explosion,
    manda,
    mensajes,
    registradas,
)
from almacen.tests.test_salidas import obra_con_almacen
from tests.envio import PROTEGIDO, como_datos, lo_que_manda
from tests.fotos import subida_por_la_pantalla

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff cemento en el frente"
SIN_ALMACENAMIENTO = (
    "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


def _subida(g) -> str:
    return reverse("almacen:subida_de_foto", args=[g.obra.pk])


def _subir_foto(client, g, archivos_en_memoria) -> str:
    """Lo que hace static/js/fotos-de-avance.js: pide la subida, sube la foto y da su ficha."""
    return subida_por_la_pantalla(client, _subida(g), archivos_en_memoria, FOTO)


def _lo_que_manda(respuesta) -> dict[str, list[str]]:
    """Lo que manda el formulario que se volvió a pintar, como lo manda el navegador al reenviarlo:
    el mismo token, lo capturado y las fotos que volvieron."""
    return como_datos(lo_que_manda(respuesta.content.decode(), PROTEGIDO))


def _claves(salida) -> list[str]:
    return [foto.clave for foto in salida.fotos.all()]


def test_la_salida_rechazada_se_corrige_y_se_registra_sin_el_mensaje_de_ya_enviado(almacenista, g):
    cemento = g.entra("MAT-CEM", "2")
    url = a_la_partida(g, cemento, g.muros(1))
    envio = abierta(almacenista, url, {"cantidad": "3"})

    rechazada = manda(almacenista, url, envio)

    assert rechazada.redirect_chain == []
    assert errores(rechazada) == ["Cemento gris: Sale más de la existencia: hay 2 bulto."]
    assert not salidas.de_la_obra(g.obra).exists()
    otra_vez = _lo_que_manda(rechazada)
    assert otra_vez["token"] == envio["token"]  # el mismo formulario
    corregida = manda(almacenista, url, otra_vez, {"cantidad": "2"})
    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(corregida, salida) and mensajes(corregida) == [REGISTRADA]
    assert (salida.cantidad, libro.existencia(cemento)) == (2, 0)


def test_la_salida_rechazada_conserva_su_foto_y_al_corregirla_queda_con_ella(
    almacenista, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "2")
    url = a_la_partida(g, cemento, g.muros(1))
    ficha = _subir_foto(almacenista, g, archivos_en_memoria)
    envio = abierta(almacenista, url, {"cantidad": "3", "foto": [ficha]})

    rechazada = manda(almacenista, url, envio)

    assert errores(rechazada) == ["Cemento gris: Sale más de la existencia: hay 2 bulto."]
    otra_vez = _lo_que_manda(rechazada)
    assert (otra_vez["token"], otra_vez["foto"]) == (envio["token"], [ficha])
    corregida = manda(almacenista, url, otra_vez, {"cantidad": "2"})
    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(corregida, salida) and mensajes(corregida) == [REGISTRADA]
    assert _claves(salida) == list(archivos_en_memoria.objetos) and len(_claves(salida)) == 1


def test_la_foto_que_no_termino_de_subirse_se_rechaza_y_al_terminar_el_mismo_formulario_registra(
    almacenista, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    url = a_la_partida(g, cemento, g.muros(1))
    pedida = almacenista.post(_subida(g), {"tipo": "image/jpeg", "tamano": len(FOTO)})
    subida = json.loads(pedida.content)  # la URL firmada, sin subir aún la foto
    envio = abierta(almacenista, url, {"cantidad": "3", "foto": [subida["ficha"]]})

    sin_terminar = manda(almacenista, url, envio)

    assert errores(sin_terminar) == ["La foto no terminó de subirse: vuelve a intentarlo."]
    assert not salidas.de_la_obra(g.obra).exists()
    archivos_en_memoria.subir(subida["url"], FOTO, subida["cabeceras"])
    registrada = manda(almacenista, url, envio)
    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(registrada, salida) and mensajes(registrada) == [REGISTRADA]
    assert _claves(salida) == list(archivos_en_memoria.objetos) and len(_claves(salida)) == 1
    assert libro.existencia(cemento) == D("7")


def test_sin_almacenamiento_vuelve_sin_la_foto_y_el_mismo_formulario_registra_al_volver(
    almacenista, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    url = a_la_partida(g, cemento, g.muros(1))
    ficha = _subir_foto(almacenista, g, archivos_en_memoria)
    envio = abierta(almacenista, url, {"cantidad": "3", "foto": [ficha]})
    archivos_en_memoria.caido = True

    caido = manda(almacenista, url, envio)

    assert errores(caido) == [SIN_ALMACENAMIENTO]
    otra_vez = _lo_que_manda(caido)
    assert otra_vez["token"] == envio["token"] and "foto" not in otra_vez
    archivos_en_memoria.caido = False
    registrada = manda(almacenista, url, otra_vez)
    (salida,) = salidas.de_la_obra(g.obra)
    assert en_la_salida(registrada, salida) and mensajes(registrada) == [REGISTRADA]
    assert _claves(salida) == []
    assert libro.existencia(cemento) == D("7")


def test_a_varios_conceptos_sin_cantidades_se_rechaza_y_el_mismo_formulario_las_registra(
    almacenista, g
):
    cemento = g.entra("MAT-CEM", "12")
    with con_requisiciones(g):
        url = a_varios_conceptos(g, cemento)
        envio = abierta(almacenista, url, {})

        sin_cantidades = manda(almacenista, url, envio)

        assert errores(sin_cantidades) == ["Escribe cuánto sale a al menos una partida."]
        otra_vez = _lo_que_manda(sin_cantidades)
        assert otra_vez["token"] == envio["token"]
        con_cantidades = manda(almacenista, url, otra_vez, cantidades(g, {1: "3", 2: "2", 3: "1"}))

    assert en_la_lista(con_cantidades, g.obra) and mensajes(con_cantidades) == [TRES_REGISTRADAS]
    assert registradas(g) == [(g.muros(1), 3), (g.muros(2), 2), (g.muros(3), 1)]
    assert libro.existencia(cemento) == D("6")


def test_el_formulario_abierto_de_nuevo_con_una_foto_que_ya_lleva_otra_salida_registra(
    almacenista, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    url = a_la_partida(g, cemento, g.muros(1))
    ficha = _subir_foto(almacenista, g, archivos_en_memoria)
    manda(almacenista, url, abierta(almacenista, url, {"cantidad": "3", "foto": [ficha]}))

    otra = manda(almacenista, url, abierta(almacenista, url, {"cantidad": "3", "foto": [ficha]}))

    primera, segunda = salidas.de_la_obra(g.obra).order_by("pk")
    assert en_la_salida(otra, segunda)
    assert mensajes(otra) == [REGISTRADA, fuera_de_explosion("6")]
    (clave,) = archivos_en_memoria.objetos
    assert (_claves(primera), _claves(segunda)) == ([clave], [clave])
    assert libro.existencia(cemento) == D("4")
