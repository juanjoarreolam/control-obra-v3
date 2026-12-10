"""La referencia de la salida por concepto y lote (spec #667, ticket 667J): junto a cada concepto y
lote va lo recibido al almacén ahí menos lo que ya salió ahí, neto de lo que regresó por devolución
al almacén (decisión del 21 nov 2026). Es una guía y no un tope: el tope sigue siendo la existencia.

Caso base (`cemento_en_tres_lotes`): R-1, la más antigua, pide cemento 6 bultos en Muros E2 y 4
en Muros E1; R-2, 5 bultos en Muros E3 y arena 0.8 m3 en Muros E1. Cemex cotiza el cemento a $195
el bulto y la arena a $380 el m3, y el pedido lleva todo.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas
from compras import devoluciones, pedidos, recepciones
from compras.tests import test_recepciones as base
from compras.tests.utiles import cemento_en_tres_lotes, pedido_de_cemento_en_kilos
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_recepciones`: la obra, el almacenista, Cemex, la empresa y la foto.
g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)

MUROS = {
    1: "Muros · Entrega de Edificio 1",
    2: "Muros · Entrega de Edificio 2",
    3: "Muros · Entrega de Edificio 3",
}


@pytest.fixture
def pedido(g, cemex, robledo):
    cemento_en_tres_lotes(g, cemex)
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _del_cemento(g, pedido, edificio: int):
    """El renglón de pedido del cemento en Muros del Edificio `edificio`."""
    return next(
        r
        for r in pedido.renglones.select_related("renglon_de_requisicion__insumo")
        if r.insumo == g.insumo("MAT-CEM") and r.renglon_de_requisicion.partida == g.muros(edificio)
    )


def _recibir(g, almacenista, foto, pedido, por_edificio: dict[int, str], *, directo=()):
    """Una recepción del cemento: {edificio: bultos}; los de `directo` llegan directo al frente."""
    cantidades = {_del_cemento(g, pedido, e): D(c) for e, c in por_edificio.items()}
    return recepciones.recibir(
        almacenista,
        pedido,
        cantidades,
        ficha_de_la_foto=foto(pedido),
        directo_al_frente=[_del_cemento(g, pedido, e) for e in directo],
    )


def _sale(g, almacenista, edificio: int, bultos: str):
    salidas.registrar(
        almacenista, g.insumo("MAT-CEM"), g.muros(edificio), D(bultos), recibe="Juan Pérez"
    )


def _captura(client, g, almacenista) -> str:
    client.force_login(almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={g.insumo('MAT-CEM').pk}"
    return client.get(url).content.decode()


def _referencias(html: str) -> dict[str, str]:
    """{concepto y lote: su referencia}, de cada renglón de la captura por concepto."""
    return {
        texto(elemento(r, "[data-nombre]")): texto(elemento(r, "[data-referencia]"))
        for r in elementos(html, "[data-concepto]")
    }


def _referencia_de(g, edificio: int) -> D:
    """La referencia de Muros del Edificio `edificio`, aunque la captura no lo proponga."""
    muros = g.muros(edificio)
    return salidas.referencias(g.insumo("MAT-CEM"), [muros])[muros.pk]


def test_junto_a_cada_concepto_va_lo_recibido_ahi_menos_lo_que_ya_salio_ahi(
    client, g, almacenista, foto, pedido
):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "3"})
    _sale(g, almacenista, 1, "1")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "3 bulto", MUROS[2]: "3 bulto"}
    # A E3 no llegó nada, así que la captura no lo propone; su referencia es cero.
    assert _referencia_de(g, 3) == D("0")


def test_lo_que_salio_de_otro_insumo_al_mismo_concepto_no_resta(
    client, g, almacenista, foto, pedido
):
    # La arena también va a Muros E1: lo que sale de ella resta de la suya y no de la del cemento.
    arena = pedido.renglones.get(renglon_de_requisicion__insumo__clave="MAT-ARE")
    recepciones.recibir(
        almacenista,
        pedido,
        {_del_cemento(g, pedido, 1): D("4"), arena: D("0.8")},
        ficha_de_la_foto=foto(pedido),
    )
    salidas.registrar(almacenista, g.insumo("MAT-ARE"), g.muros(1), D("0.5"), recibe="Juan Pérez")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "4 bulto"}
    muros = g.muros(1)
    assert salidas.referencias(g.insumo("MAT-ARE"), [muros]) == {muros.pk: D("0.3")}


def test_la_referencia_no_es_un_tope(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "3"})
    assert _referencias(_captura(client, g, almacenista))[MUROS[2]] == "3 bulto"
    assert libro.existencia(g.insumo("MAT-CEM")) == D("7")

    url = reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={g.insumo('MAT-CEM').pk}"
    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            f"cantidad-{g.muros(2).pk}": "5",
            "unidad": "",
            "recibe": "",
            "otro": "Juan Pérez",
            "nota": "",
        },
    )

    assert respuesta.status_code == 302
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.cantidad) == (g.muros(2), D("5"))
    assert libro.existencia(g.insumo("MAT-CEM")) == D("2")


def test_lo_que_llego_directo_al_frente_no_cuenta(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 3: "5"}, directo=[3])

    html = _captura(client, g, almacenista)

    assert _referencia_de(g, 3) == D("0")
    assert _referencias(html) == {MUROS[1]: "4 bulto"}


def test_control_lo_mismo_recibido_al_almacen_si_cuenta(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 3: "5"})

    html = _captura(client, g, almacenista)

    assert _referencia_de(g, 3) == D("5")
    assert _referencias(html) == {MUROS[1]: "4 bulto", MUROS[3]: "5 bulto"}


def test_lo_devuelto_al_proveedor_resta(client, g, almacenista, foto, pedido):
    recepcion = _recibir(g, almacenista, foto, pedido, {1: "4", 2: "6"})
    de_e2 = recepcion.renglones.get(renglon=_del_cemento(g, pedido, 2))
    devoluciones.devolver(almacenista, recepcion, {de_e2: D("2")}, motivo="Llegaron rotos")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "4 bulto", MUROS[2]: "4 bulto"}


def test_si_salio_mas_de_lo_recibido_dice_cero(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "6"})
    _sale(g, almacenista, 1, "6")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "0 bulto", MUROS[2]: "6 bulto"}
    assert _referencia_de(g, 1) == D("0")


def _regresa(almacenista, insumo, partida, cantidad: str):
    """Devuelve al almacén `cantidad` de la única salida del insumo a la partida."""
    (salida,) = salidas.de_la_obra(insumo.obra).filter(insumo=insumo, partida=partida)
    salidas.devolver(almacenista, salida, D(cantidad))


def test_la_devolucion_al_almacen_resta_de_lo_que_salio(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "6", 3: "5"})
    _sale(g, almacenista, 1, "4")
    _regresa(almacenista, g.insumo("MAT-CEM"), g.muros(1), "3")

    html = _captura(client, g, almacenista)

    # 4 recibidos menos (4 que salieron menos 3 que regresaron).
    assert _referencias(html) == {MUROS[1]: "3 bulto", MUROS[2]: "6 bulto", MUROS[3]: "5 bulto"}
    assert _referencia_de(g, 1) == D("3")


def test_control_sin_la_devolucion_lo_que_salio_resta_todo(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "6", 3: "5"})
    _sale(g, almacenista, 1, "4")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "0 bulto", MUROS[2]: "6 bulto", MUROS[3]: "5 bulto"}


def test_la_devolucion_de_otro_lote_no_resta(client, g, almacenista, foto, pedido):
    _recibir(g, almacenista, foto, pedido, {1: "4", 2: "6", 3: "5"})
    _sale(g, almacenista, 1, "4")
    _sale(g, almacenista, 2, "2")
    _regresa(almacenista, g.insumo("MAT-CEM"), g.muros(2), "1")

    html = _captura(client, g, almacenista)

    # La de E2 regresa a E2 (6 - (2 - 1)); E1 sigue en cero.
    assert _referencias(html) == {MUROS[1]: "0 bulto", MUROS[2]: "5 bulto", MUROS[3]: "5 bulto"}


def test_la_devolucion_de_otro_insumo_no_resta(client, g, almacenista, foto, pedido):
    arena = pedido.renglones.get(renglon_de_requisicion__insumo__clave="MAT-ARE")
    recepciones.recibir(
        almacenista,
        pedido,
        {_del_cemento(g, pedido, 1): D("4"), arena: D("0.8")},
        ficha_de_la_foto=foto(pedido),
    )
    _sale(g, almacenista, 1, "4")
    salidas.registrar(almacenista, g.insumo("MAT-ARE"), g.muros(1), D("0.5"), recibe="Juan Pérez")
    _regresa(almacenista, g.insumo("MAT-ARE"), g.muros(1), "0.2")

    html = _captura(client, g, almacenista)

    assert _referencias(html) == {MUROS[1]: "0 bulto"}
    muros = g.muros(1)
    # La arena sí la resta: 0.8 - (0.5 - 0.2).
    assert salidas.referencias(g.insumo("MAT-ARE"), [muros]) == {muros.pk: D("0.5")}


def test_la_referencia_va_en_unidad_de_opus(client, g, almacenista, cemex, robledo, foto):
    """El pedido va en kilos (1 kilo = 0.02 bulto) y una salida, también."""
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, bultos="10")
    (renglon,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {renglon: D("400")}, ficha_de_la_foto=foto(pedido))
    kilo = renglon.unidad_de_compra
    salidas.registrar(
        almacenista, g.insumo("MAT-CEM"), g.muros(1), D("50"), recibe="Juan Pérez", unidad=kilo
    )

    html = _captura(client, g, almacenista)

    # 400 kilos son 8 bultos, menos 50 kilos (1 bulto) que ya salieron.
    assert _referencias(html) == {MUROS[1]: "7 bulto"}
