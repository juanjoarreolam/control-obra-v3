"""Recibir una sola vez (spec #61, ticket #72; ADR 0032): el formulario de Recibir lleva el token
del registro común de formularios ya enviados (`cuentas.doble_envio`). Su segundo envío no
registra otra recepción y no se ve como error: lleva a la recepción que registró el primero, con
un mensaje informativo. La foto de la remisión sigue sirviendo una sola vez, pero no hace de
token: tomar otra foto y mandar el mismo formulario no registra otra recepción.

Cada envío sale de la pantalla abierta, como lo manda el navegador sin JavaScript
(`tests.envio.envio_al_abrir`): cada apertura trae su token.

El pedido CA-1 de Arboleda trae 15 bultos de «Cemento gris», repartidos en Edificio 1 (4),
Edificio 2 (6) y Edificio 3 (5), y 0.8 m3 de arena (`cemento_en_tres_lotes`). El pedido CA-2 es
otro pedido emitido de la misma obra: 2 m3 de arena para los muros del Edificio 2.
"""

import json
import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from compras import empresas, pedidos, proveedores, recepciones
from compras.models import EstadoDePedido, Pedido
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import (
    arboleda,
    campos_por_insumo,
    casillas_de_directo,
    cemento_en_tres_lotes,
    requisitar,
)
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.models import FormularioEnviado
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.consultas import alrededor_del_candado, altas_de, anotar_consultas
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

REGISTRADA = "Recepción del pedido CA-1 registrada."
YA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otra recepción. Para registrar otra, abre "
    "el formulario de nuevo."
)
YA_SE_USO = "Esa foto de la remisión ya se usó en otra recepción: toma una nueva."
CERRADO = "El pedido CA-1 está cerrado."
YA_NO_TIENE = (
    "«Cemento gris» ya no tiene nada por recibir: recíbelo al almacén y dale salida a su lote "
    "desde Salidas."
)
MAS_DE_UN_LOTE = (
    "«Cemento gris» tiene más de un lote o partida por recibir y lo que llegó no es justo lo que "
    "falta: recíbelo al almacén y dale salida a su lote desde Salidas."
)
SIN_FOTO = "Falta la foto de la remisión: tómala antes de guardar."
NO_TERMINO = "Falta la foto de la remisión. La foto no terminó de subirse: vuelve a intentarlo."
SIN_ALMACENAMIENTO = (
    "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
)
NADA_ESCRITO = "Anota cuánto llegó de al menos un insumo."
CADUCO = "El formulario caducó: vuelve a abrirlo."


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def ca_1(g, cemex, robledo):
    cemento_en_tres_lotes(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert (pedido.folio, pedido.estado) == ("CA-1", EstadoDePedido.EMITIDO)
    return pedido


@pytest.fixture
def ca_2(g, cemex, robledo, ca_1):
    requisitar(g, (g.muros(2), "MAT-ARE", "2"))
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert (pedido.folio, pedido.estado) == ("CA-2", EstadoDePedido.EMITIDO)
    return pedido


class Recibir:
    """Recibir de `pedido` en la pantalla del almacenista (`client`, ya con su sesión)."""

    def __init__(self, client, pedido, archivos_en_memoria):
        self.client = client
        self.pedido = pedido
        self.url = reverse("compras:recibir", args=[pedido.pk])
        self._archivos = archivos_en_memoria
        # Los nombres de los campos de cada insumo no cambian de una apertura a otra.
        pantalla = client.get(self.url).content.decode()
        self.campos = campos_por_insumo(pantalla)
        self.casillas = casillas_de_directo(pantalla)

    def abrir(self) -> dict[str, list[str]]:
        """Lo que manda el formulario recién abierto, con su token."""
        return envio_al_abrir(self.client, self.url)

    def foto(self) -> str:
        """Una foto de la remisión nueva, ya subida: su ficha."""
        return base._subir_foto(self.client, self.pedido, self._archivos)

    def foto_a_medias(self) -> str:
        """La ficha de una foto cuya subida se pidió y que no llegó al bucket."""
        subida = self.client.post(
            reverse("compras:subida_de_remision", args=[self.pedido.pk]),
            {"tipo": "image/jpeg", "tamano": "100"},
        )
        return json.loads(subida.content)["ficha"]

    def llenar(self, envio, llegan: dict[str, str], *, foto: str, directo=()) -> dict:
        """`envio` con lo que llegó de cada insumo ({descripción: cantidad}), la casilla «Llegó
        directo al frente» de los insumos de `directo` marcada y la ficha de `foto`."""
        return (
            dict(envio)
            | {self.campos[d]: cantidad for d, cantidad in llegan.items()}
            | {self.casillas[d]: "on" for d in directo}
            | {"foto": foto}
        )

    def mandar(self, datos):
        """Manda `datos` y sigue a donde lleve."""
        return self.client.post(self.url, datos, follow=True)


@pytest.fixture
def recibir(client, almacenista, ca_1, archivos_en_memoria):
    client.force_login(almacenista)
    return Recibir(client, ca_1, archivos_en_memoria)


def _de_nuevo(rechazo) -> dict[str, list[str]]:
    """Lo que manda el formulario que la pantalla volvió a pintar tras un rechazo, tal cual."""
    return como_datos(lo_que_manda(rechazo.content.decode(), PROTEGIDO))


def _errores(respuesta) -> str:
    """Los errores generales del formulario de Recibir, como se leen."""
    return texto(elemento(respuesta.content.decode(), "[data-errores-de-la-recepcion]"))


def _recibido_del_cemento(g, pedido) -> D:
    llegado = recepciones.recibido(pedido)
    return sum(
        (
            llegado.get(r.pk, D(0))
            for r in pedido.renglones.all()
            if r.renglon_de_requisicion.insumo.clave == "MAT-CEM"
        ),
        D(0),
    )


def _a_donde(respuesta) -> str:
    """La dirección a la que llevó el envío (seguido con `follow`)."""
    assert respuesta.redirect_chain, "el envío no llevó a ningún lado"
    return respuesta.redirect_chain[-1][0]


def _la_recepcion(recepcion) -> str:
    return reverse("compras:recepcion", args=[recepcion.pk])


# El segundo envío lleva a la recepción que quedó, con el mensaje.


def test_el_segundo_envio_de_una_parcial_lleva_a_su_recepcion_sin_pedir_otra_foto(g, recibir):
    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto())

    primero = recibir.mandar(datos)
    segundo = recibir.mandar(datos)

    (recepcion,) = recibir.pedido.recepciones.all()
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")
    recibir.pedido.refresh_from_db()
    assert recibir.pedido.estado == EstadoDePedido.EMITIDO
    assert _a_donde(primero) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(primero.content.decode()) == [(REGISTRADA, "success")]
    assert _a_donde(segundo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert YA_SE_USO not in segundo.content.decode()


def test_el_segundo_envio_de_la_que_cierra_el_pedido_lleva_a_su_recepcion(g, recibir):
    llegan = {"Cemento gris": "15", "Arena": "0.8"}
    datos = recibir.llenar(recibir.abrir(), llegan, foto=recibir.foto())

    primero = recibir.mandar(datos)
    segundo = recibir.mandar(datos)

    (recepcion,) = recibir.pedido.recepciones.all()
    recibir.pedido.refresh_from_db()
    assert recibir.pedido.estado == EstadoDePedido.CERRADO
    assert mensajes_con_su_nivel(primero.content.decode()) == [(REGISTRADA, "success")]
    assert _a_donde(segundo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert CERRADO not in segundo.content.decode()


def test_el_segundo_envio_de_la_directo_al_frente_lleva_a_su_recepcion(g, recibir):
    # Los 15 bultos directo al frente y nada de arena: el pedido sigue emitido, y al cemento ya no
    # le queda nada por recibir.
    datos = recibir.llenar(
        recibir.abrir(), {"Cemento gris": "15"}, foto=recibir.foto(), directo=["Cemento gris"]
    )

    primero = recibir.mandar(datos)
    segundo = recibir.mandar(datos)

    (recepcion,) = recibir.pedido.recepciones.all()
    assert {r.directo_al_frente for r in recepcion.renglones.all()} == {True}
    recibir.pedido.refresh_from_db()
    assert recibir.pedido.estado == EstadoDePedido.EMITIDO
    assert mensajes_con_su_nivel(primero.content.decode()) == [(REGISTRADA, "success")]
    assert _a_donde(segundo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert YA_NO_TIENE not in segundo.content.decode()
    # Control: Recibir abierto de nuevo, con un bulto más directo al frente, sí lo rechaza.
    otra = recibir.mandar(
        recibir.llenar(
            recibir.abrir(), {"Cemento gris": "1"}, foto=recibir.foto(), directo=["Cemento gris"]
        )
    )
    cemento = por_insumo._insumos(otra.content.decode())["Cemento gris"]
    assert YA_NO_TIENE in texto(cemento)
    assert recibir.pedido.recepciones.count() == 1


def test_atras_con_otra_cantidad_no_cambia_nada(g, recibir):
    abierto, foto = recibir.abrir(), recibir.foto()
    recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=foto))

    segundo = recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "8"}, foto=foto))

    (recepcion,) = recibir.pedido.recepciones.all()
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")
    assert _a_donde(segundo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


def test_el_segundo_envio_sin_foto_lleva_a_su_recepcion(g, recibir):
    abierto = recibir.abrir()
    recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=recibir.foto()))

    segundo = recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=""))

    (recepcion,) = recibir.pedido.recepciones.all()
    assert _a_donde(segundo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert SIN_FOTO not in segundo.content.decode()


def test_el_segundo_envio_lleva_a_su_recepcion_y_no_a_la_ultima(g, recibir):
    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto())
    recibir.mandar(datos)
    de_siete = recibir.pedido.recepciones.get()
    # Entre los dos envíos, otro formulario, con otra foto, recibe 3.
    otro = recibir.mandar(
        recibir.llenar(recibir.abrir(), {"Cemento gris": "3"}, foto=recibir.foto())
    )
    assert mensajes_con_su_nivel(otro.content.decode()) == [(REGISTRADA, "success")]

    segundo = recibir.mandar(datos)

    assert recibir.pedido.recepciones.count() == 2
    assert _recibido_del_cemento(g, recibir.pedido) == D("10")
    assert _a_donde(segundo) == _la_recepcion(de_siete)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]


# Tomar otra foto y mandar el mismo formulario no registra otra recepción.


def test_otra_foto_con_el_mismo_formulario_no_registra_otra_recepcion_ni_gasta_la_foto(g, recibir):
    abierto, foto_a, foto_b = recibir.abrir(), recibir.foto(), recibir.foto()
    recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=foto_a))
    (de_la_a,) = recibir.pedido.recepciones.all()

    segundo = recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=foto_b))

    assert list(recibir.pedido.recepciones.all()) == [de_la_a]
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")
    assert _a_donde(segundo) == _la_recepcion(de_la_a)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]

    # Control: Recibir abierto de nuevo con la foto B y 3 bultos registra otra recepción.
    otra = recibir.mandar(recibir.llenar(recibir.abrir(), {"Cemento gris": "3"}, foto=foto_b))

    assert mensajes_con_su_nivel(otra.content.decode()) == [(REGISTRADA, "success")]
    assert recibir.pedido.recepciones.count() == 2
    assert _recibido_del_cemento(g, recibir.pedido) == D("10")


def test_una_foto_que_no_termino_de_subirse_con_el_mismo_formulario_lleva_a_su_recepcion(
    g, recibir
):
    abierto = recibir.abrir()
    recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=recibir.foto()))
    (de_siete,) = recibir.pedido.recepciones.all()

    segundo = recibir.mandar(
        recibir.llenar(abierto, {"Cemento gris": "7"}, foto=recibir.foto_a_medias())
    )

    assert _a_donde(segundo) == _la_recepcion(de_siete)
    assert mensajes_con_su_nivel(segundo.content.decode()) == [(YA_ENVIADO, "info")]
    assert NO_TERMINO not in segundo.content.decode()
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")
    # Control: Recibir abierto de nuevo con una foto a medias sí dice que no terminó de subirse.
    otra = recibir.mandar(
        recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto_a_medias())
    )
    assert _errores(otra) == NO_TERMINO
    assert list(recibir.pedido.recepciones.all()) == [de_siete]


# La misma foto sigue sirviendo una sola vez.


def test_recibir_abierto_de_nuevo_con_la_misma_foto_dice_que_ya_se_uso(g, recibir):
    foto = recibir.foto()
    recibir.mandar(recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=foto))

    otra = recibir.mandar(recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=foto))

    assert otra.redirect_chain == []
    assert _errores(otra) == YA_SE_USO
    assert YA_ENVIADO not in otra.content.decode()
    assert recibir.pedido.recepciones.count() == 1
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")


# El permiso va antes que la pregunta por el token.


def test_quien_solo_ve_el_almacen_no_llega_a_la_recepcion_con_el_token_ajeno(
    client, g, recibir, almacenista
):
    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto())
    recibir.mandar(datos)
    (recepcion,) = recibir.pedido.recepciones.all()
    solo_ve = con_rol(
        crear_administrador("admin-de-roles"), crear_usuario("solo-ve"), g.obra, Accion.VER_ALMACEN
    )
    client.force_login(solo_ve)

    respuesta = client.post(recibir.url, datos)

    assert respuesta.status_code == 403
    lista = client.get(reverse("compras:recepciones", args=[g.obra.pk]))
    assert lista.status_code == 200  # control: sí ve las recepciones
    assert YA_ENVIADO not in lista.content.decode()

    # Control: el almacenista con ese token llega a la recepción con el mensaje.
    client.force_login(almacenista)
    suyo = recibir.mandar(datos)
    assert _a_donde(suyo) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(suyo.content.decode()) == [(YA_ENVIADO, "info")]


# Una recepción rechazada se corrige y se manda otra vez con la misma foto.


def test_sin_foto_se_corrige_y_el_mismo_formulario_se_registra(g, recibir):
    abierto = recibir.abrir()

    rechazo = recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=""))

    assert rechazo.redirect_chain == []
    assert SIN_FOTO in texto(elemento(rechazo.content.decode(), "[data-foto-de-remision]"))
    assert not recibir.pedido.recepciones.exists()
    de_nuevo = _de_nuevo(rechazo)
    assert de_nuevo["token"] == abierto["token"]

    corregido = recibir.mandar(de_nuevo | {"foto": recibir.foto()})

    (recepcion,) = recibir.pedido.recepciones.all()
    assert _a_donde(corregido) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(corregido.content.decode()) == [(REGISTRADA, "success")]


def test_si_el_almacenamiento_no_responde_se_corrige_con_la_misma_foto(
    g, recibir, archivos_en_memoria
):
    abierto, foto = recibir.abrir(), recibir.foto()
    archivos_en_memoria.caido = True

    rechazo = recibir.mandar(recibir.llenar(abierto, {"Cemento gris": "7"}, foto=foto))

    assert _errores(rechazo) == SIN_ALMACENAMIENTO
    assert not recibir.pedido.recepciones.exists()
    de_nuevo = _de_nuevo(rechazo)
    assert (de_nuevo["token"], de_nuevo["foto"]) == (abierto["token"], [foto])

    archivos_en_memoria.caido = False
    corregido = recibir.mandar(de_nuevo)

    (recepcion,) = recibir.pedido.recepciones.all()
    assert _a_donde(corregido) == _la_recepcion(recepcion)
    assert mensajes_con_su_nivel(corregido.content.decode()) == [(REGISTRADA, "success")]
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")


def test_la_casilla_que_no_aplica_se_quita_y_el_mismo_formulario_se_registra(g, recibir):
    abierto, foto = recibir.abrir(), recibir.foto()

    rechazo = recibir.mandar(
        recibir.llenar(abierto, {"Cemento gris": "7"}, foto=foto, directo=["Cemento gris"])
    )

    cemento = por_insumo._insumos(rechazo.content.decode())["Cemento gris"]
    assert MAS_DE_UN_LOTE in texto(cemento)
    assert not recibir.pedido.recepciones.exists()
    de_nuevo = _de_nuevo(rechazo)
    assert de_nuevo["token"] == abierto["token"]
    del de_nuevo[recibir.casillas["Cemento gris"]]

    corregido = recibir.mandar(de_nuevo)

    (recepcion,) = recibir.pedido.recepciones.all()
    assert mensajes_con_su_nivel(corregido.content.decode()) == [(REGISTRADA, "success")]
    assert {r.directo_al_frente for r in recepcion.renglones.all()} == {False}
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")


def test_sin_ninguna_cantidad_se_corrige_y_el_mismo_formulario_se_registra(g, recibir):
    abierto, foto = recibir.abrir(), recibir.foto()

    rechazo = recibir.mandar(recibir.llenar(abierto, {}, foto=foto))

    assert _errores(rechazo) == NADA_ESCRITO
    assert not recibir.pedido.recepciones.exists()
    de_nuevo = _de_nuevo(rechazo)
    assert (de_nuevo["token"], de_nuevo["foto"]) == (abierto["token"], [foto])

    corregido = recibir.mandar(de_nuevo | {recibir.campos["Cemento gris"]: "7"})

    assert mensajes_con_su_nivel(corregido.content.decode()) == [(REGISTRADA, "success")]
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")


# Sin token, con uno ilegible o con el de otro formulario, «caducó» y no se registra nada.


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_con_uno_ilegible_el_formulario_caduco(g, recibir, token):
    foto = recibir.foto()
    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=foto)
    del datos["token"]
    if token is not None:
        datos["token"] = token

    respuesta = recibir.mandar(datos)

    assert respuesta.redirect_chain == []
    assert _errores(respuesta) == CADUCO
    assert not recibir.pedido.recepciones.exists()
    assert _recibido_del_cemento(g, recibir.pedido) == 0

    # Control: abierto de nuevo, se registra.
    otra = recibir.mandar(recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=foto))
    assert mensajes_con_su_nivel(otra.content.decode()) == [(REGISTRADA, "success")]
    assert _recibido_del_cemento(g, recibir.pedido) == D("7")


def test_el_token_que_ya_recibio_en_otro_pedido_caduca(
    client, g, recibir, ca_2, archivos_en_memoria
):
    en_ca_2 = Recibir(client, ca_2, archivos_en_memoria)
    del_ca_2 = en_ca_2.llenar(en_ca_2.abrir(), {"Arena": "2"}, foto=en_ca_2.foto())
    en_ca_2.mandar(del_ca_2)
    (recepcion_de_ca_2,) = ca_2.recepciones.all()

    datos = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto=recibir.foto())
    respuesta = recibir.mandar(datos | {"token": del_ca_2["token"]})

    assert respuesta.redirect_chain == []
    assert _errores(respuesta) == CADUCO
    assert YA_ENVIADO not in respuesta.content.decode()
    assert not recibir.pedido.recepciones.exists()
    assert ca_2.recepciones.count() == 1

    # Control: ese token en CA-2 lleva a su recepción con el mensaje.
    en_su_pedido = en_ca_2.mandar(del_ca_2)
    assert _a_donde(en_su_pedido) == _la_recepcion(recepcion_de_ca_2)
    assert mensajes_con_su_nivel(en_su_pedido.content.decode()) == [(YA_ENVIADO, "info")]


def test_el_token_de_otro_pedido_caduca_tambien_si_ademas_falta_la_foto(
    client, g, recibir, ca_2, archivos_en_memoria
):
    en_ca_2 = Recibir(client, ca_2, archivos_en_memoria)
    del_ca_2 = en_ca_2.llenar(en_ca_2.abrir(), {"Arena": "2"}, foto=en_ca_2.foto())
    en_ca_2.mandar(del_ca_2)
    sin_foto = recibir.llenar(recibir.abrir(), {"Cemento gris": "7"}, foto="")

    respuesta = recibir.mandar(sin_foto | {"token": del_ca_2["token"]})

    assert respuesta.redirect_chain == []
    assert _errores(respuesta) == CADUCO
    assert not recibir.pedido.recepciones.exists()
    # Control: con su propio token y sin foto, el rechazo es el de la foto, sin «caducó».
    con_el_suyo = recibir.mandar(sin_foto).content.decode()
    assert CADUCO not in con_el_suyo
    assert SIN_FOTO in texto(elemento(con_el_suyo, "[data-foto-de-remision]"))


def test_sin_token_a_un_pedido_ya_cerrado_dice_que_esta_cerrado(g, recibir):
    llegan = {"Cemento gris": "15", "Arena": "0.8"}
    # Abierto antes de que otro formulario cierre el pedido: ya cerrado, Recibir no se abre.
    datos = recibir.llenar(recibir.abrir(), llegan, foto=recibir.foto())
    del datos["token"]
    recibir.mandar(recibir.llenar(recibir.abrir(), llegan, foto=recibir.foto()))
    recibir.pedido.refresh_from_db()
    assert recibir.pedido.estado == EstadoDePedido.CERRADO

    respuesta = recibir.mandar(datos)

    assert _a_donde(respuesta) == reverse("compras:recepciones", args=[g.obra.pk])
    assert mensajes_con_su_nivel(respuesta.content.decode()) == [(CERRADO, "info")]
    assert recibir.pedido.recepciones.count() == 1


# La operación se sigue llamando sin token (las siembras, sus pruebas); con él, aparta y anota.


def _ficha(pedido, archivos_en_memoria, foto: bytes) -> str:
    """La ficha de `foto`, subida para la remisión de `pedido`."""
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(foto))
    archivos_en_memoria.subir(subida.url, foto, subida.cabeceras)
    return subida.ficha


def _cemento_de_e1(g, pedido):
    return pedido.renglones.get(
        renglon_de_requisicion__insumo__clave="MAT-CEM",
        renglon_de_requisicion__partida=g.muros(1),
    )


def test_la_operacion_sin_token_registra_cada_vez_y_el_registro_queda_vacio(
    g, almacenista, ca_1, archivos_en_memoria
):
    e1 = _cemento_de_e1(g, ca_1)

    for foto in (b"remision 1", b"remision 2"):
        recepciones.recibir(
            almacenista,
            ca_1,
            {e1: D("2")},
            ficha_de_la_foto=_ficha(ca_1, archivos_en_memoria, foto),
        )

    assert ca_1.recepciones.count() == 2
    assert _recibido_del_cemento(g, ca_1) == D("4")
    assert not FormularioEnviado.objects.exists()


def test_la_operacion_con_el_token_que_ya_recibio_no_registra_otra(
    g, almacenista, ca_1, archivos_en_memoria
):
    e1, token = _cemento_de_e1(g, ca_1), uuid.uuid4()
    primera = recepciones.recibir(
        almacenista,
        ca_1,
        {e1: D("2")},
        ficha_de_la_foto=_ficha(ca_1, archivos_en_memoria, b"remision 1"),
        token=token,
    )

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        recepciones.recibir(
            almacenista,
            ca_1,
            {e1: D("3")},
            ficha_de_la_foto=_ficha(ca_1, archivos_en_memoria, b"remision 2"),
            token=token,
        )

    assert ya.value.registrado == primera.pk
    assert list(ca_1.recepciones.all()) == [primera]
    assert _recibido_del_cemento(g, ca_1) == D("2")


def test_la_operacion_rechazada_no_aparta_su_token(g, almacenista, ca_1, archivos_en_memoria):
    e1, token = _cemento_de_e1(g, ca_1), uuid.uuid4()
    ficha = _ficha(ca_1, archivos_en_memoria, b"remision 1")
    with pytest.raises(recepciones.RecepcionRechazada, match="Anota cuánto llegó"):
        recepciones.recibir(almacenista, ca_1, {}, ficha_de_la_foto=ficha, token=token)

    # Control: corregida, con el mismo token, se registra.
    recepcion = recepciones.recibir(
        almacenista, ca_1, {e1: D("2")}, ficha_de_la_foto=ficha, token=token
    )

    assert list(ca_1.recepciones.all()) == [recepcion]


def test_la_operacion_aparta_el_token_despues_del_candado_del_pedido(
    g, almacenista, ca_1, archivos_en_memoria
):
    """Quien aparta el token ya tiene tomado su documento (ADR 0010): al revés, Recibir y los
    pagos del mismo pedido, con el mismo token mandado a mano, podrían esperarse uno al otro."""
    ficha = _ficha(ca_1, archivos_en_memoria, b"remision 1")
    with anotar_consultas() as consultas:
        recepciones.recibir(
            almacenista,
            ca_1,
            {_cemento_de_e1(g, ca_1): D("2")},
            ficha_de_la_foto=ficha,
            token=uuid.uuid4(),
        )

    antes, despues = alrededor_del_candado(consultas, de=Pedido)
    assert altas_de(antes, FormularioEnviado) == 0
    assert altas_de(despues, FormularioEnviado) == 1


def test_la_operacion_con_el_token_de_la_recepcion_que_cerro_el_pedido_dice_que_ya_se_envio(
    almacenista, ca_1, archivos_en_memoria
):
    """El token se aparta justo después del candado del pedido, antes de mirar su estado: el
    segundo envío de la recepción que lo cerró se entera de que ya se envió, no de que está
    cerrado."""
    todo = {r: r.comprometida for r in ca_1.renglones.all()}
    token = uuid.uuid4()
    primera = recepciones.recibir(
        almacenista,
        ca_1,
        todo,
        ficha_de_la_foto=_ficha(ca_1, archivos_en_memoria, b"remision 1"),
        token=token,
    )
    ca_1.refresh_from_db()
    assert ca_1.estado == EstadoDePedido.CERRADO
    otra_foto = _ficha(ca_1, archivos_en_memoria, b"remision 2")

    with pytest.raises(doble_envio.YaSeEnvio) as ya:
        recepciones.recibir(almacenista, ca_1, todo, ficha_de_la_foto=otra_foto, token=token)

    assert ya.value.registrado == primera.pk
    # Control: con otro token, la operación dice que el pedido está cerrado.
    with pytest.raises(recepciones.RecepcionRechazada, match="está cerrado: no se recibe"):
        recepciones.recibir(almacenista, ca_1, todo, ficha_de_la_foto=otra_foto, token=uuid.uuid4())
    assert list(ca_1.recepciones.all()) == [primera]
