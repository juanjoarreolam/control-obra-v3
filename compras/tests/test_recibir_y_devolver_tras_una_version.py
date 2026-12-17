"""Recibir y Devolver conservan lo escrito de un insumo aunque una versión del presupuesto cambie el
árbol con la pantalla abierta (spec #842): el nombre de cada campo sale de la clave del insumo del
pedido, que ya no depende del orden del árbol. Lo escrito se envía como lo pintó la pantalla
(`tests.envio`), abierta antes de publicar.

Caso base (`cemento_en_dos_lotes`): R-1 pide cemento 4 bultos en Muros E1 y 6 en Muros E2, y
arena 0.8 m3; el pedido CA-12 a Cemex lleva todo, y el cemento es un insumo del pedido de 10
bultos. «La versión» quita la Entrega de Edificio 1: su lote se retira, y lo requisitado ahí va al
final del orden del reparto (ADR 0027); «la que reordena» pone el Edificio 2 antes que el 1 sin
quitar nada (`VERSIONES_CON_EL_1_DESPUES_DEL_2`).
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro
from compras import devoluciones, recepciones
from compras.models import EstadoDePedido, RenglonDeRequisicion
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests.utiles import (
    VERSIONES_CON_EL_1_DESPUES_DEL_2,
    arboleda,
    casillas_de_directo,
    cemento_en_dos_lotes,
    claves_recibidas,
    envio_de_la_pantalla,
    formulario_de_devolver,
    pedido_a_cemex,
    recibido_entero,
)
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.tests.utiles import publicar_sintetico, sin_el_edificio_1
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 842"
RECEPCION_REGISTRADA = "Recepción del pedido CA-12 registrada."
NADA_ESCRITO = "Anota cuánto llegó de al menos un insumo."
# Por insumo, en el orden de la pantalla del pedido: por su clave, MAT-ARE antes que MAT-CEM.
DEVOLUCION_REGISTRADA = (
    "Devolución registrada: volvieron a quedar por pedir 0.2 m3 de «Arena»; volvieron a quedar "
    "por pedir 3 bulto de «Cemento gris»."
)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def pedido(g):
    """El pedido CA-12 a Cemex de todo el caso base, emitido."""
    pedido = pedido_a_cemex(g, cemento_en_dos_lotes)
    # El folio del caso: Constructora Robledo ya había emitido once pedidos.
    pedido.numero = 12
    pedido.save(update_fields=["numero"])
    return pedido


@pytest.fixture
def nombres(g, pedido) -> dict[int, str]:
    """{pk del renglón de requisición: cómo se nombra en los casos}, leído antes de publicar: «Muros
    E1» y «Muros E2» para el cemento, «Arena» para la arena. No basta la partida: la arena también
    va en Muros E1."""
    muros = {g.muros(edificio).pk: f"Muros E{edificio}" for edificio in (1, 2)}
    return {
        r.renglon_de_requisicion_id: (
            "Arena" if r.insumo.clave == "MAT-ARE" else muros[r.renglon_de_requisicion.partida_id]
        )
        for r in pedido.renglones.select_related("renglon_de_requisicion__insumo")
    }


def _publicar(obra, version: str | None) -> None:
    """Publica en `obra` la versión del caso que se llama `version` (ninguna si None)."""
    if version is not None:
        publicar_sintetico(obra, VERSIONES_CON_EL_1_DESPUES_DEL_2[version]())


def _acreditado(recepcion, nombres) -> dict[str, D]:
    """Lo que trae la recepción de cada renglón (solo los que llevan algo)."""
    return {
        nombres[r.renglon.renglon_de_requisicion_id]: r.cantidad
        for r in recepcion.renglones.select_related("renglon")
        if r.cantidad
    }


def _por_recibir(pedido) -> D:
    llegado = recepciones.recibido(pedido)
    return sum(
        (recepciones.por_recibir(r, llegado.get(r.pk, D(0))) for r in pedido.renglones.all()),
        D(0),
    )


# Recibir.


def _recibir(
    client, pedido, archivos_en_memoria, escrito: dict[str, str], *, version=None, directo=()
):
    """El almacenista abre Recibir, toma la foto, escribe `escrito` y marca «Llegó directo al
    frente» en los insumos de `directo` (sus descripciones); con la pantalla abierta se publica
    `version` (ninguna si None), y luego envía lo que la pantalla pintó."""
    url = reverse("compras:recibir", args=[pedido.pk])
    pantalla = client.get(url).content.decode()
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)
    casillas = casillas_de_directo(pantalla)
    marcadas = {casillas[descripcion]: "on" for descripcion in directo}
    _publicar(pedido.obra, version)
    envio = envio_de_la_pantalla(pantalla, "[data-subida]", escrito, foto=ficha, **marcadas)
    return client.post(url, envio, follow=True)


def test_recibir_acredita_lo_escrito_aunque_se_publique_la_version(
    client, almacenista, pedido, nombres, archivos_en_memoria
):
    client.force_login(almacenista)

    respuesta = _recibir(
        client,
        pedido,
        archivos_en_memoria,
        {"Cemento gris": "10", "Arena": "0.8"},
        version="la-version",
    )

    assert mensajes(respuesta.content.decode()) == [RECEPCION_REGISTRADA]
    (recepcion,) = pedido.recepciones.all()
    assert _acreditado(recepcion, nombres) == {
        "Muros E2": D("6"),
        "Muros E1": D("4"),
        "Arena": D("0.8"),
    }
    assert _por_recibir(pedido) == 0
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO


def test_recibir_solo_el_cemento_con_la_version_no_pide_anotar_algo(
    client, almacenista, pedido, nombres, archivos_en_memoria
):
    client.force_login(almacenista)

    respuesta = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "10"}, version="la-version"
    )

    assert NADA_ESCRITO not in respuesta.content.decode()
    (recepcion,) = pedido.recepciones.all()
    assert _acreditado(recepcion, nombres) == {"Muros E2": D("6"), "Muros E1": D("4")}


@pytest.mark.parametrize(
    ("version", "acreditado"),
    [
        # El lote retirado va al final.
        ("la-version", {"Muros E2": D("6"), "Muros E1": D("1")}),
        ("la-que-reordena", {"Muros E2": D("6"), "Muros E1": D("1")}),
        # Control: sin publicar nada, el orden de antes.
        (None, {"Muros E1": D("4"), "Muros E2": D("3")}),
    ],
    ids=["la-version", "la-que-reordena", "sin-publicar"],
)
def test_recibir_7_bultos_los_reparte_en_el_orden_de_hoy(
    client, almacenista, pedido, nombres, archivos_en_memoria, version, acreditado
):
    client.force_login(almacenista)

    respuesta = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "7"}, version=version
    )

    assert mensajes(respuesta.content.decode()) == [RECEPCION_REGISTRADA]
    (recepcion,) = pedido.recepciones.all()
    assert _acreditado(recepcion, nombres) == acreditado


def test_recibir_directo_al_frente_vale_aunque_se_publique_la_que_reordena(
    client, g, almacenista, pedido, nombres, archivos_en_memoria
):
    """La casilla del cemento, marcada en la pantalla abierta antes de publicar, se lee con su
    nombre de entonces: llega justo lo que falta, así que vale, y sus dos renglones van directo
    al frente. La arena, sin marcar, entra al almacén. (Con «la versión» la casilla también se
    lee, pero la recepción se rechaza: el lote retirado ya no está en el presupuesto vigente.)"""
    client.force_login(almacenista)

    respuesta = _recibir(
        client,
        pedido,
        archivos_en_memoria,
        {"Cemento gris": "10", "Arena": "0.8"},
        version="la-que-reordena",
        directo=("Cemento gris",),
    )

    assert mensajes(respuesta.content.decode()) == [RECEPCION_REGISTRADA]
    (recepcion,) = pedido.recepciones.all()
    assert _acreditado(recepcion, nombres) == {
        "Muros E2": D("6"),
        "Muros E1": D("4"),
        "Arena": D("0.8"),
    }
    assert {
        nombres[r.renglon.renglon_de_requisicion_id]: r.directo_al_frente
        for r in recepcion.renglones.select_related("renglon")
    } == {"Muros E2": True, "Muros E1": True, "Arena": False}
    assert libro.existencia(g.insumo("MAT-CEM")) == 0
    assert libro.existencia(g.insumo("MAT-ARE")) == D("0.8")


# Devolver.


@pytest.fixture
def recepcion(almacenista, pedido, archivos_en_memoria):
    """Llegan al almacén los 10 bultos de cemento y los 0.8 m3 de arena."""
    return recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)


def _devuelto(recepcion, nombres) -> dict[str, D]:
    """Lo devuelto de cada renglón de la recepción (solo los que tienen algo)."""
    devuelto = devoluciones.devuelto(recepcion)
    return {
        nombres[r.renglon.renglon_de_requisicion_id]: devuelto[r.pk]
        for r in recepcion.renglones.select_related("renglon")
        if r.pk in devuelto
    }


def _por_pedir_del_cemento(g) -> D:
    renglones = RenglonDeRequisicion.objects.filter(insumo=g.insumo("MAT-CEM"))
    return sum((r.por_pedir for r in renglones), D(0))


def _devolver(client, recepcion, escrito: dict[str, str], *, version=None, abierta_despues=False):
    """Devolver de `recepcion`, abierto antes de publicar `version` (con `abierta_despues`,
    después), envía `escrito` con su motivo como lo pintó la pantalla."""
    obra = recepcion.pedido.obra
    if abierta_despues:
        _publicar(obra, version)
    pantalla, _ = formulario_de_devolver(client, recepcion)
    if not abierta_despues:
        _publicar(obra, version)
    return client.post(
        reverse("compras:devolver", args=[recepcion.pk]),
        envio_de_la_pantalla(pantalla, "[data-enviar-una-vez]", escrito, motivo="Bultos rotos"),
        follow=True,
    )


@pytest.mark.parametrize("abierta_despues", [False, True], ids=["abierta-antes", "abierta-despues"])
def test_devolver_saca_lo_escrito_aunque_se_publique_la_version(
    client, g, almacenista, recepcion, nombres, abierta_despues
):
    """Abierta antes de publicar, lo escrito se reparte igual que desde una pantalla abierta
    después: en orden inverso al de hoy, con el lote retirado al final, así que sale primero de
    Muros E1."""
    client.force_login(almacenista)

    respuesta = _devolver(
        client,
        recepcion,
        {"Cemento gris": "3", "Arena": "0.2"},
        version="la-version",
        abierta_despues=abierta_despues,
    )

    assert mensajes(respuesta.content.decode()) == [DEVOLUCION_REGISTRADA]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("7")
    assert libro.existencia(g.insumo("MAT-ARE")) == D("0.6")
    assert _por_pedir_del_cemento(g) == D("3")
    assert _devuelto(recepcion, nombres) == {"Muros E1": D("3"), "Arena": D("0.2")}


def test_devolver_sin_publicar_nada_registra_igual(client, g, almacenista, recepcion, nombres):
    client.force_login(almacenista)

    respuesta = _devolver(client, recepcion, {"Cemento gris": "3", "Arena": "0.2"})

    assert mensajes(respuesta.content.decode()) == [DEVOLUCION_REGISTRADA]
    assert libro.existencia(g.insumo("MAT-CEM")) == D("7")
    assert libro.existencia(g.insumo("MAT-ARE")) == D("0.6")
    assert _por_pedir_del_cemento(g) == D("3")
    # En orden inverso al de antes: sale primero de Muros E2.
    assert _devuelto(recepcion, nombres) == {"Muros E2": D("3"), "Arena": D("0.2")}


# Las ligas a un insumo.


def _ligas(html: str) -> list[str]:
    """A dónde llevan las ligas dentro de la página (`href="#…"`) del contenido."""
    return re.findall(r'href="#([^"]+)"', elemento(html, "#contenido"))


def _anclas(html: str) -> set[str]:
    return set(re.findall(r'\sid="([^"]+)"', html))


def _a_donde_llevan(del_pedido: str) -> dict[str, str]:
    """{liga: el título de la sección a la que lleva} de cada insumo de la lista de la pantalla
    del pedido. Falla si una liga no lleva a una sección de la página."""
    llevan = {}
    for linea in elementos(del_pedido, "[data-renglon-de-insumo]"):
        (liga,) = re.findall(r'href="#(insumo-[^"]+)"', linea)
        llevan[liga] = texto(elemento(elemento(del_pedido, f"#{liga}"), f"#{liga}-titulo"))
    return llevan


def test_las_ligas_a_un_insumo_llevan_a_su_ancla_tras_la_version(client, g, recepcion):
    """Las ligas de la pantalla del pedido abierta antes de publicar (o guardadas en una
    dirección, «#insumo-<clave>») llevan al mismo insumo después de la versión, y en la página de
    después cada liga tiene su ancla. El detalle de la recepción no trae ligas a un insumo: marca
    cada uno con su clave, que tampoco cambia."""
    client.force_login(g.compras)
    url_del_pedido = reverse("compras:pedido", args=[recepcion.pedido.pk])
    url_de_la_recepcion = reverse("compras:recepcion", args=[recepcion.pk])
    antes = _a_donde_llevan(client.get(url_del_pedido).content.decode())
    recibidos_antes = claves_recibidas(client.get(url_de_la_recepcion).content.decode())
    assert sorted(antes.values()) == ["Arena MAT-ARE", "Cemento gris MAT-CEM"]
    assert sorted(recibidos_antes) == ["Arena", "Cemento gris"]

    publicar_sintetico(g.obra, sin_el_edificio_1())

    del_pedido = client.get(url_del_pedido).content.decode()
    assert _a_donde_llevan(del_pedido) == antes
    ligas = _ligas(del_pedido)
    assert set(antes) < set(ligas)  # control: las de la lista y, además, las de sus lotes
    assert [liga for liga in ligas if liga not in _anclas(del_pedido)] == []
    de_la_recepcion = client.get(url_de_la_recepcion).content.decode()
    assert claves_recibidas(de_la_recepcion) == recibidos_antes
