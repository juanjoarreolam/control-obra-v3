"""Recibir por insumo (spec #667, ticket #673): el almacenista escribe una cantidad por insumo del
pedido, la de la remisión, y el servidor la acredita en orden a sus renglones (`compras.reparto`).

Caso base (`cemento_en_tres_lotes`): R-1, la más antigua, pide cemento 6 bultos en Muros E2 y 4
en Muros E1 (capturados en ese orden); R-2, cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros
E1. El orden del reparto del cemento es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5): 15 bultos.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro
from compras import empresas, pedidos, proveedores, recepciones
from compras.models import EstadoDePedido
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests.utiles import arboleda, cemento_en_tres_lotes
from obras import avisos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.capturas import topes
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

MAS_DE_LO_PEDIDO = "llegó más de lo pedido de «Cemento gris»"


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
    """El pedido a Cemex de todo lo del caso base: 15 bultos de cemento y 0.8 m3 de arena."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_tres_lotes(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def _pantalla(client, pedido) -> str:
    return client.get(reverse("compras:recibir", args=[pedido.pk])).content.decode()


def _insumos(html: str) -> dict[str, str]:
    """Cada insumo de la lista de Recibir: {su descripción: el HTML de su renglón}."""
    return {
        texto(elemento(renglon, "[data-insumo]")): renglon
        for renglon in elementos(html, "[data-insumo-del-pedido]")
    }


def _campo(renglon: str) -> str:
    """El nombre del campo de la cantidad del insumo."""
    (nombre,) = re.findall(r'name="(cantidad-[^"]+)"', renglon)
    return nombre


def test_el_nombre_de_cada_campo_dice_de_que_insumo_es(client, almacenista, pedido):
    """Lo que oye el lector de pantalla empieza con lo que se ve: «Llegó (bulto)»."""
    client.force_login(almacenista)

    insumos = _insumos(_pantalla(client, pedido))

    assert {d: re.search(r'aria-label="(Llegó[^"]*)"', r).group(1) for d, r in insumos.items()} == {
        "Cemento gris": "Llegó (bulto): Cemento gris",
        "Arena": "Llegó (m3): Arena",
    }
    assert ">Llegó (bulto)</label>" in insumos["Cemento gris"]


def _recibir(client, pedido, archivos_en_memoria, llegan: dict[str, str], *, confirma=()):
    """Lo que hace el almacenista en Recibir: abre el formulario (con su token,
    `tests.envio.envio_al_abrir`), escribe lo que llegó de cada insumo ({descripción: cantidad}) y
    manda la foto; de los insumos de `confirma` marca la casilla que confirma lo que llegó de más
    (`test_recibir_de_mas_se_confirma`). La casilla «Llegó directo al frente» se prueba en
    `test_directo_al_frente_por_insumo`."""
    url = reverse("compras:recibir", args=[pedido.pk])
    abierto = envio_al_abrir(client, url)
    insumos = _insumos(_pantalla(client, pedido))
    datos = {_campo(insumos[descripcion]): cantidad for descripcion, cantidad in llegan.items()}
    datos |= {
        _campo(insumos[descripcion]).replace("cantidad-", "de-mas-"): llegan[descripcion]
        for descripcion in confirma
    }
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)
    respuesta = client.post(url, abierto | datos | {"foto": ficha})
    assert respuesta.status_code == 302, respuesta.content.decode()
    return pedido.recepciones.latest("pk")


def _del_cemento(g, pedido) -> dict[int, int]:
    """{pk del renglón de pedido del cemento: su edificio}."""
    return {
        pedido.renglones.get(
            renglon_de_requisicion__insumo__clave="MAT-CEM",
            renglon_de_requisicion__partida=g.muros(edificio),
        ).pk: edificio
        for edificio in (1, 2, 3)
    }


def _en_la_recepcion(g, recepcion) -> dict[int, D]:
    """Lo acreditado al cemento de cada edificio en la recepción (solo los que llevan algo)."""
    edificio = _del_cemento(g, recepcion.pedido)
    return {
        edificio[r.renglon_id]: r.cantidad
        for r in recepcion.renglones.all()
        if r.renglon_id in edificio
    }


def _recibido_del_cemento(g, pedido) -> dict[int, D]:
    llegado = recepciones.recibido(pedido)
    return {e: llegado.get(pk, D(0)) for pk, e in _del_cemento(g, pedido).items()}


def _maximos(html: str) -> dict[str, str]:
    """El «Máx» de cada insumo, el que llena «Llegó todo»: {descripción: tope}."""
    return {d: topes(renglon)[0][""] for d, renglon in _insumos(html).items()}


def _avisos_de_mas(g) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(g.compras) if "más de lo pedido" in r.aviso.texto]


def test_lo_que_llega_se_acredita_en_orden_y_la_segunda_recepcion_sigue_donde_quedo(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)

    primera = _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})
    assert _en_la_recepcion(g, primera) == {1: D("4"), 2: D("3")}
    assert primera.renglones.count() == 2  # la arena no llegó

    segunda = _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "8"})
    assert _en_la_recepcion(g, segunda) == {2: D("3"), 3: D("5")}
    assert _recibido_del_cemento(g, pedido) == {1: D("4"), 2: D("6"), 3: D("5")}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("15")


@pytest.mark.parametrize(
    ("llegan", "al_e3", "con_aviso"), [("17", D("7"), True), ("15", D("5"), False)]
)
def test_lo_que_llega_de_mas_va_al_ultimo_renglon_con_aviso_a_compras(
    client, g, almacenista, pedido, archivos_en_memoria, llegan, al_e3, con_aviso
):
    client.force_login(almacenista)

    recepcion = _recibir(
        client,
        pedido,
        archivos_en_memoria,
        {"Cemento gris": llegan},
        confirma=["Cemento gris"] if con_aviso else [],
    )

    assert _en_la_recepcion(g, recepcion) == {1: D("4"), 2: D("6"), 3: al_e3}
    assert bool(_avisos_de_mas(g)) is con_aviso
    if con_aviso:
        assert MAS_DE_LO_PEDIDO in _avisos_de_mas(g)[0]


def test_lo_que_llega_de_un_insumo_ya_completo_va_al_ultimo_renglon_con_aviso(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # El cemento llegó completo y la arena no: el pedido sigue emitido y llegan 2 bultos más.
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "15"})
    assert _avisos_de_mas(g) == []

    recepcion = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "2"}, confirma=["Cemento gris"]
    )

    assert _en_la_recepcion(g, recepcion) == {3: D("2")}
    assert _recibido_del_cemento(g, pedido) == {1: D("4"), 2: D("6"), 3: D("7")}
    assert MAS_DE_LO_PEDIDO in _avisos_de_mas(g)[0]


def test_lo_que_llega_se_reparte_solo_entre_los_renglones_con_algo_por_recibir(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # Un pedido recibido por renglón antes de recibir por insumo: el E3 ya llegó completo y el E1
    # y el E2 no. Llegan 12: se reparten entre el E1 y el E2, y lo de más va al E2, el último de
    # los que tenían algo por recibir; el E3 ya no recibe.
    client.force_login(almacenista)
    e3 = pedido.renglones.get(
        renglon_de_requisicion__insumo__clave="MAT-CEM",
        renglon_de_requisicion__partida=g.muros(3),
    )
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)
    recepciones.recibir(almacenista, pedido, {e3: D("5")}, ficha_de_la_foto=ficha)

    recepcion = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "12"}, confirma=["Cemento gris"]
    )

    assert _en_la_recepcion(g, recepcion) == {1: D("4"), 2: D("8")}


def test_la_lista_y_el_detalle_dicen_lo_pedido_lo_recibido_y_lo_que_falta(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})

    insumos = _insumos(_pantalla(client, pedido))

    def totales(renglon):
        cifras = ("pedido", "recibido", "falta")
        return tuple(texto(elemento(renglon, f"[data-total-{que}]")) for que in cifras)

    assert list(insumos) == ["Arena", "Cemento gris"]
    assert totales(insumos["Cemento gris"]) == ("15", "7", "8")
    assert totales(insumos["Arena"]) == ("0.8", "0", "0.8")
    detalle = elemento(insumos["Cemento gris"], "[data-detalle-del-insumo]")
    assert [
        tuple(
            texto(elemento(renglon, f"[data-{que}]"))
            for que in ("lote", "pedido", "recibido", "falta")
        )
        for renglon in elementos(detalle, "[data-renglon-del-insumo]")
    ] == [
        ("R-1 · Muros · Entrega de Edificio 1", "4", "4", "0"),
        ("R-1 · Muros · Entrega de Edificio 2", "6", "3", "3"),
        ("R-2 · Muros · Entrega de Edificio 3", "5", "0", "5"),
    ]


def test_el_detalle_dice_por_lote_y_partida_y_no_concepto(client, almacenista, pedido):
    client.force_login(almacenista)

    contenido = texto(elemento(_pantalla(client, pedido), "#contenido"))

    assert "Por lote y partida · 3" in contenido
    assert "concepto" not in contenido.lower()


def test_llego_todo_llena_cada_insumo_con_lo_que_le_falta(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    assert _maximos(_pantalla(client, pedido)) == {"Arena": "0.8", "Cemento gris": "15"}

    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})
    pantalla = _pantalla(client, pedido)
    assert _maximos(pantalla) == {"Arena": "0.8", "Cemento gris": "8"}
    assert texto(elemento(pantalla, "[data-todo]")) == "Llegó todo"

    # Lo que llena «Llegó todo» cierra el pedido, sin aviso de que llegó de más.
    _recibir(client, pedido, archivos_en_memoria, _maximos(pantalla))
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert _recibido_del_cemento(g, pedido) == {1: D("4"), 2: D("6"), 3: D("5")}
    assert _avisos_de_mas(g) == []


def test_cerrar_con_faltante_regresa_a_su_lote_lo_que_no_llego(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})
    client.force_login(g.compras)

    client.post(reverse("compras:cerrar_pedido", args=[pedido.pk]), {"motivo": "No hay más"})

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    por_pedir = {}
    for renglon in pedido.renglones.select_related("renglon_de_requisicion"):
        origen = renglon.renglon_de_requisicion
        origen.refresh_from_db()
        por_pedir[origen.insumo.clave, origen.partida_id] = origen.por_pedir
    assert por_pedir == {
        ("MAT-CEM", g.muros(1).pk): D("0"),
        ("MAT-CEM", g.muros(2).pk): D("3"),
        ("MAT-CEM", g.muros(3).pk): D("5"),
        ("MAT-ARE", g.muros(1).pk): D("0.8"),
    }


def test_una_cantidad_invalida_regresa_con_lo_escrito_y_no_recibe(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    insumos = _insumos(_pantalla(client, pedido))
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)

    url = reverse("compras:recibir", args=[pedido.pk])
    respuesta = client.post(
        url,
        envio_al_abrir(client, url)
        | {_campo(insumos["Cemento gris"]): "-2", _campo(insumos["Arena"]): "0.5", "foto": ficha},
    )

    assert respuesta.status_code == 200
    vuelve = _insumos(respuesta.content.decode())
    assert 'value="-2"' in vuelve["Cemento gris"] and 'value="0.5"' in vuelve["Arena"]
    assert not pedido.recepciones.exists()
