"""«Agregar por insumo», paso 3 (#690): si lo escrito va en una partida que dejó de ser celda del
insumo entre abrir el paso y agregar, no se agrega nada y la pantalla lo dice con el mensaje de
la salida por partida. Lo demás escrito se conserva y, enviado de nuevo, se agrega. La celda que
dejó de estar sin nada escrito no detiene nada, y la que se quedó sin saldo sigue pidiendo motivo.

En la obra sintética (`arboleda()`), tres lotes («Entrega de Edificio 1», «2» y «3»): en cada uno
la «Cimentación» pide 61.20204 bulto de cemento gris (MAT-CEM) y 0.240008 m3 de arena (MAT-ARE);
los «Muros», 4 bulto y 0.8 m3. La rama modelo es el Edificio 1: quitar la Cimentación del
Edificio 2 quita solo esa réplica. Cada prueba abre el paso, cambia el presupuesto y luego envía
lo que la pantalla abierta traía."""

import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests.test_agregar_otra_partida import _url
from compras.tests.test_agregar_por_insumo_cantidades import (
    _campo,
    _celdas,
    _de_insumo,
    _escrito,
    _lotes,
    _no_se_agrego,
    _renglones,
)
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import cimentacion_fuera_de_los_lotes
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

LA_LISTA_CAMBIO = (
    "La lista de partidas cambió mientras capturabas: revisa las cantidades y vuelve a enviar."
)


@pytest.fixture
def g():
    return arboleda()


def _lo_que_trae(html: str) -> dict:
    """Lo que manda el formulario de la pantalla `html` tal como está, sin JavaScript: todas sus
    celdas y sus motivos con lo que traen escrito, y la unidad de cada insumo escondida."""
    abierto = elemento(html, "[data-captura-por-insumo]")
    campos = dict(
        re.findall(r'<input[^>]*name="((?:q|motivo)-\d+(?:-\d+)?)"[^>]*value="([^"]*)"', abierto)
    )
    escondidas = dict(
        re.findall(r'<input type="hidden" name="(unidad-\d+)" value="([^"]*)"', abierto)
    )
    return escondidas | campos


def _lo_que_manda(html: str, escrito: dict) -> dict:
    """Lo que manda la pantalla `html` con `escrito` ({campo: lo escrito}) en sus celdas y las
    demás vacías."""
    trae = _lo_que_trae(html)
    assert set(escrito) <= set(trae), "Lo escrito va en celdas que la pantalla trae"
    return {c: (escrito.get(c, "") if c.startswith("q-") else v) for c, v in trae.items()}


def _error(html: str) -> str:
    return texto(elemento(html, "[data-error-de-la-captura]"))


def _quitar_la_cimentacion_del_2(g):
    """Control de obra quita la Cimentación del Edificio 2 de las partidas de control: una
    réplica, que se va sola."""
    control = get_user_model().objects.get(username="control")  # el de `arboleda`
    quitadas = partidas.quitar(control, g.cimentacion(2))
    assert len(quitadas) == 1


def _enviar_antes_cambiando(client, url, escrito, cambio, **mas):
    """Abre el paso, escribe `escrito`, el presupuesto cambia (`cambio()`) y se envía lo que la
    pantalla abierta traía, con `mas` tal cual (lo que se elige o se oprime)."""
    abierto = client.get(url).text
    datos = _lo_que_manda(abierto, escrito) | mas
    cambio()
    return client.post(url, datos, follow=True)


# Lo escrito en una partida que dejó de ser celda: no se agrega nada y lo dice.


def _primer_caso(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    cim_2 = _campo(cemento, g.cimentacion(2))
    escrito = {_campo(cemento, g.muros(1)): "2", cim_2: "10"}
    respuesta = _enviar_antes_cambiando(
        client, url, escrito, lambda: _quitar_la_cimentacion_del_2(g)
    )
    return cemento, borrador, url, cim_2, respuesta


def test_quitada_la_cimentacion_del_2_con_10_escrito_no_se_agrega_nada_y_lo_dice(client, g):
    _, borrador, _, _, respuesta = _primer_caso(client, g)

    _no_se_agrego(respuesta, borrador)
    assert _error(respuesta.text) == LA_LISTA_CAMBIO


def test_la_cimentacion_del_1_fuera_de_los_lotes_con_61_202_escrito_no_se_agrega_nada(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    cim_1 = _campo(cemento, g.cimentacion(1))
    escrito = {cim_1: "61.202", _campo(cemento, g.muros(1)): "4"}

    respuesta = _enviar_antes_cambiando(
        client, url, escrito, lambda: cimentacion_fuera_de_los_lotes(g.obra, 1)
    )

    _no_se_agrego(respuesta, borrador)
    assert _error(respuesta.text) == LA_LISTA_CAMBIO
    assert cim_1 not in respuesta.text
    # Control: los Muros del Edificio 1 siguen con su 4.
    assert _escrito(respuesta.text, cemento, g.muros(1)) == "4"


def _caso_de_la_arena(client, g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [arena, cemento], _lotes(g))
    escrito = {_campo(arena, g.muros(1)): "0.5", _campo(cemento, g.cimentacion(2)): "10"}
    respuesta = _enviar_antes_cambiando(
        client, url, escrito, lambda: _quitar_la_cimentacion_del_2(g)
    )
    return arena, borrador, url, respuesta


def test_con_la_arena_tampoco_se_agrega_la_arena_si_el_cemento_va_en_la_quitada(client, g):
    _, borrador, _, respuesta = _caso_de_la_arena(client, g)

    _no_se_agrego(respuesta, borrador)
    assert _error(respuesta.text) == LA_LISTA_CAMBIO


def test_si_lo_unico_escrito_va_en_la_quitada_dice_que_cambio_la_lista_y_no_que_falta(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))

    respuesta = _enviar_antes_cambiando(
        client,
        url,
        {_campo(cemento, g.cimentacion(2)): "10"},
        lambda: _quitar_la_cimentacion_del_2(g),
    )

    _no_se_agrego(respuesta, borrador)
    assert _error(respuesta.text) == LA_LISTA_CAMBIO
    assert "Escribe la cantidad de al menos un insumo." not in respuesta.text


def _con_los_muros_del_1_en_otra_partida(client, g, en_la_cimentacion_del_2: str):
    """Una requisición enviada ya lleva los 4 bulto de los Muros del Edificio 1: se ofrecen en
    «Agregar otra partida». Con `en_la_cimentacion_del_2` escrito, se quita la Cimentación del
    Edificio 2, se eligen los Muros y se oprime «Agregar»."""
    cemento = g.insumo("MAT-CEM")
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("4"))
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    assert g.muros(1).pk not in _celdas(client.get(url).text, cemento)
    respuesta = _enviar_antes_cambiando(
        client,
        url,
        {_campo(cemento, g.cimentacion(2)): en_la_cimentacion_del_2},
        lambda: _quitar_la_cimentacion_del_2(g),
        otra=f"{cemento.pk}-{g.muros(1).pk}",
        **{"agregar-otra": cemento.pk},
    )
    return cemento, borrador, respuesta


def test_agregar_otra_partida_con_10_en_la_quitada_vuelve_con_los_muros_y_lo_dice(client, g):
    cemento, borrador, respuesta = _con_los_muros_del_1_en_otra_partida(client, g, "10")

    _no_se_agrego(respuesta, borrador)
    assert g.muros(1).pk in _celdas(respuesta.text, cemento)
    assert _error(respuesta.text) == LA_LISTA_CAMBIO


# Lo demás escrito se conserva y, enviado de nuevo, se agrega.


def test_tras_el_mensaje_los_muros_siguen_con_2_y_enviados_de_nuevo_se_agregan(client, g):
    cemento, borrador, url, cim_2, respuesta = _primer_caso(client, g)

    html = respuesta.text
    assert _escrito(html, cemento, g.muros(1)) == "2"
    assert cim_2 not in html

    otra_vez = client.post(url, _lo_que_trae(html), follow=True)

    assert otra_vez.redirect_chain[-1][0] == reverse("compras:requisicion", args=[borrador.pk])
    assert mensajes(otra_vez.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto")}


def test_tras_el_mensaje_la_arena_sigue_con_0_5_y_enviada_de_nuevo_se_agrega(client, g):
    arena, borrador, url, respuesta = _caso_de_la_arena(client, g)

    html = respuesta.text
    assert _escrito(html, arena, g.muros(1)) == "0.5"

    otra_vez = client.post(url, _lo_que_trae(html), follow=True)

    assert mensajes(otra_vez.text) == ["Arena agregado."]
    assert _renglones(borrador) == {("MAT-ARE", "Muros", "Entrega de Edificio 1", D("0.5"), "m3")}


# La que dejó de ser celda sin nada escrito no detiene nada; la que se quedó sin saldo sigue
# pidiendo motivo.


@pytest.mark.parametrize("en_la_quitada", ["", "  "], ids=["vacia", "con_espacios"])
def test_sin_javascript_la_quitada_vacia_no_detiene_lo_demas(client, g, en_la_quitada):
    """Lo que solo trae espacios tampoco es algo escrito."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))

    # Viajan todas las celdas, vacías salvo los Muros del Edificio 1 (la Cimentación del 2, vacía).
    respuesta = _enviar_antes_cambiando(
        client,
        url,
        {_campo(cemento, g.muros(1)): "2", _campo(cemento, g.cimentacion(2)): en_la_quitada},
        lambda: _quitar_la_cimentacion_del_2(g),
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto")}
    assert "La lista de partidas cambió" not in respuesta.text


def test_la_que_se_quedo_sin_saldo_sigue_pidiendo_motivo_sin_el_mensaje_de_la_lista(client, g):
    """Guarda: lo mismo que ya vigilaba
    test_agregar_por_insumo_cantidades::test_si_otro_agota_la_celda_mientras_se_captura..., más
    que no lleva el mensaje de la lista."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))

    def otro_se_lleva_los_muros_del_1():
        otro = crear_usuario("otro-residente")
        asignar(otro, "residente", g.obra)
        enviada = requisiciones.crear(otro, g.obra)
        requisiciones.agregar(enviada, [g.muros(1)], cemento, D("4"))
        requisiciones.enviar(otro, enviada)

    respuesta = _enviar_antes_cambiando(
        client,
        url,
        {_campo(cemento, g.muros(1)): "2", _campo(cemento, g.muros(2)): "1"},
        otro_se_lleva_los_muros_del_1,
    )

    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    assert _error(html) == "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    assert texto(elemento(_de_insumo(html, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 2 bulto: escribe el motivo."
    )
    assert "La lista de partidas cambió" not in html
    assert _escrito(html, cemento, g.muros(1)) == "2"


def test_agregar_otra_partida_con_la_quitada_vacia_vuelve_con_los_muros_sin_el_mensaje(client, g):
    cemento, borrador, respuesta = _con_los_muros_del_1_en_otra_partida(client, g, "")

    _no_se_agrego(respuesta, borrador)
    assert g.muros(1).pk in _celdas(respuesta.text, cemento)
    assert "La lista de partidas cambió" not in respuesta.text
    assert "data-error-de-la-captura" not in respuesta.text


# Lo que no cuenta.


def test_lo_escrito_para_un_insumo_que_no_esta_en_la_captura_no_cuenta(client, g):
    """Con solo el cemento en la captura, llega escrita una celda de la arena (que la pantalla no
    trae): se ignora y el cemento se agrega."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    datos = _lo_que_manda(client.get(url).text, {_campo(cemento, g.muros(1)): "2"})
    assert _campo(arena, g.muros(1)) not in datos

    respuesta = client.post(url, datos | {_campo(arena, g.muros(1)): "0.5"}, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto")}
    assert "La lista de partidas cambió" not in respuesta.text


def test_lo_escrito_de_un_insumo_marcado_que_la_captura_ya_no_trae_no_cuenta(client, g):
    """Marcado en la dirección junto al cemento, el vibrador (EQ-VIB, sin explosión en la obra)
    no sale en la captura, como el insumo que una versión quita de toda la obra a media captura:
    lo escrito en su campo se ignora y el cemento se agrega."""
    cemento = g.insumo("MAT-CEM")
    vibrador = g.insumo("EQ-REV")
    vibrador.pk, vibrador.clave, vibrador.descripcion = None, "EQ-VIB", "Vibrador"
    vibrador.save()
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento, vibrador], _lotes(g))
    abierto = client.get(url).text
    assert f"q-{vibrador.pk}-" not in abierto
    # Control: el cemento sí trae sus celdas.
    assert g.muros(1).pk in _celdas(abierto, cemento)
    datos = _lo_que_manda(abierto, {_campo(cemento, g.muros(1)): "2"})

    respuesta = client.post(url, datos | {_campo(vibrador, g.muros(1)): "5"}, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto")}
    assert "La lista de partidas cambió" not in respuesta.text


def test_el_campo_de_un_insumo_de_4301_cifras_no_cuenta_como_el_que_no_es_de_una_celda(client, g):
    """`q-<4,301 cifras>-1` (más cifras de las que `int` lee) daba error 500 al leerle el insumo
    (tarjeta 10 de la revisión de arquitectura del 9 dic 2026): no se lee, así que no es el campo
    de una celda; se ignora y el cemento se agrega. Va como lo manda el formulario, sin
    `enctype`: en multipart un nombre de ese largo no llega a la vista."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    datos = _lo_que_manda(client.get(url).text, {_campo(cemento, g.muros(1)): "2"})
    datos |= {f"q-{'1' * 4301}-{g.muros(1).pk}": "9"}

    respuesta = client.post(
        url, urlencode(datos), content_type="application/x-www-form-urlencoded", follow=True
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {("MAT-CEM", "Muros", "Entrega de Edificio 1", D("2"), "bulto")}
    assert "La lista de partidas cambió" not in respuesta.text
