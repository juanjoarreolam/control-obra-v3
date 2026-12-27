"""«Llegó directo al frente» por insumo en Recibir (spec #667, ticket #674): cada insumo del
pedido llega al almacén o directo al frente, nunca a los dos. La casilla solo vale cuando no hay
duda del lote: le queda un solo renglón por recibir, o llega justo lo que falta.

Caso base (`cemento_en_tres_lotes`): R-1, la más antigua, pide cemento 6 bultos en Muros E2 y 4
en Muros E1 (capturados en ese orden); R-2, cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros
E1. El orden del reparto del cemento es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5): 15 bultos.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import RenglonDeRecepcion
from compras.tests import test_pantallas_de_recepciones as base
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import cemento_en_tres_lotes
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_recibir_por_insumo`: Arboleda, su almacenista y el pedido a Cemex del caso
# base (15 bultos de cemento y 0.8 m3 de arena).
g, almacenista, pedido = por_insumo.g, por_insumo.almacenista, por_insumo.pedido

SIN_DUDA_DEL_LOTE = "recíbelo al almacén y dale salida a su lote"


def _casilla(renglon: str) -> str:
    """El nombre de la casilla «Llegó directo al frente» del insumo: una sola por insumo."""
    (casilla,) = elementos(renglon, "[data-directo-al-frente]")
    (nombre,) = re.findall(r'name="([^"]+)"', casilla)
    return nombre


def _enviar(
    client, pedido, archivos_en_memoria, llegan: dict[str, str], *, directo=(), confirma=()
):
    """Lo que hace el almacenista en Recibir: abre el formulario (con su token,
    `tests.envio.envio_al_abrir`), escribe lo que llegó de cada insumo ({descripción: cantidad}),
    marca la casilla de los insumos en `directo` y la que confirma lo que llegó de más de los de
    `confirma`, y manda la foto."""
    url = reverse("compras:recibir", args=[pedido.pk])
    datos = envio_al_abrir(client, url)
    insumos = por_insumo._insumos(por_insumo._pantalla(client, pedido))
    datos |= {por_insumo._campo(insumos[d]): cantidad for d, cantidad in llegan.items()}
    datos |= {_casilla(insumos[d]): "on" for d in directo}
    datos |= {
        por_insumo._campo(insumos[d]).replace("cantidad-", "de-mas-"): llegan[d] for d in confirma
    }
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)
    return client.post(url, datos | {"foto": ficha})


def _recibir(client, pedido, archivos_en_memoria, llegan, *, directo=(), confirma=()):
    respuesta = _enviar(
        client, pedido, archivos_en_memoria, llegan, directo=directo, confirma=confirma
    )
    assert respuesta.status_code == 302, respuesta.content.decode()
    return pedido.recepciones.latest("pk")


def _del_cemento(g, recepcion) -> dict[int, tuple[D, bool]]:
    """Lo acreditado al cemento de cada edificio en la recepción:
    {edificio: (cantidad, directo)}."""
    edificio = {g.muros(e).pk: e for e in (1, 2, 3)}
    return {
        edificio[r.renglon.renglon_de_requisicion.partida_id]: (r.cantidad, r.directo_al_frente)
        for r in recepcion.renglones.select_related("renglon__renglon_de_requisicion")
        if r.renglon.renglon_de_requisicion.insumo.clave == "MAT-CEM"
    }


def _existencia(g, clave: str) -> D:
    return libro.existencia(g.insumo(clave))


def test_la_arena_de_un_solo_renglon_llega_directo_a_muros_e1_sin_subir_su_existencia(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)

    recepcion = _recibir(client, pedido, archivos_en_memoria, {"Arena": "0.8"}, directo=["Arena"])

    (arena,) = recepcion.renglones.select_related("renglon__renglon_de_requisicion")
    origen = arena.renglon.renglon_de_requisicion
    assert (origen.insumo.clave, arena.cantidad, arena.directo_al_frente) == (
        "MAT-ARE",
        D("0.8"),
        True,
    )
    assert origen.partida_id == g.muros(1).pk
    assert _existencia(g, "MAT-ARE") == 0


def test_al_cemento_solo_le_queda_e3_y_llegan_3_directo_a_muros_e3(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "10"})

    recepcion = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "3"}, directo=["Cemento gris"]
    )

    assert _del_cemento(g, recepcion) == {3: (D("3"), True)}
    assert _existencia(g, "MAT-CEM") == D("10")


def test_llega_justo_lo_que_falta_y_cada_lote_recibe_lo_suyo_directo(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)

    recepcion = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "15"}, directo=["Cemento gris"]
    )

    assert _del_cemento(g, recepcion) == {
        1: (D("4"), True),
        2: (D("6"), True),
        3: (D("5"), True),
    }
    assert _existencia(g, "MAT-CEM") == 0


def test_tras_recibir_7_llegan_8_justo_lo_que_falta_directo_a_e2_y_e3(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})

    recepcion = _recibir(
        client, pedido, archivos_en_memoria, {"Cemento gris": "8"}, directo=["Cemento gris"]
    )

    assert _del_cemento(g, recepcion) == {2: (D("3"), True), 3: (D("5"), True)}
    assert _existencia(g, "MAT-CEM") == D("7")


@pytest.mark.parametrize("llegan", ["14", "16", "10"])
def test_con_varios_lotes_y_sin_llegar_justo_lo_que_falta_la_casilla_se_rechaza(
    client, g, almacenista, pedido, archivos_en_memoria, llegan
):
    client.force_login(almacenista)

    respuesta = _enviar(
        client, pedido, archivos_en_memoria, {"Cemento gris": llegan}, directo=["Cemento gris"]
    )

    assert respuesta.status_code == 200
    cemento = por_insumo._insumos(respuesta.content.decode())["Cemento gris"]
    assert SIN_DUDA_DEL_LOTE in texto(cemento)
    assert "checked" in elemento(cemento, "[data-directo-al-frente]")
    assert not pedido.recepciones.exists()
    assert not RenglonDeRecepcion.objects.exists()
    assert _existencia(g, "MAT-CEM") == 0


def test_al_cemento_ya_completo_no_le_queda_lote_y_la_casilla_se_rechaza(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # El cemento llegó completo (15 de 15) y la arena no: el pedido sigue emitido. Llegan 2 bultos
    # más con la casilla: no le queda un solo renglón por recibir (le quedan cero) ni llega justo
    # lo que falta (falta 0), así que no hay lote sin duda.
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "15"})
    cemento = por_insumo._insumos(por_insumo._pantalla(client, pedido))["Cemento gris"]
    campo = por_insumo._campo(cemento)
    casilla = campo.replace("cantidad-", "directo-", 1)
    ficha = base._subir_foto(client, pedido, archivos_en_memoria)

    url = reverse("compras:recibir", args=[pedido.pk])
    respuesta = client.post(
        url, envio_al_abrir(client, url) | {campo: "2", casilla: "on", "foto": ficha}
    )

    assert respuesta.status_code == 200
    vuelve = por_insumo._insumos(respuesta.content.decode())["Cemento gris"]
    assert SIN_DUDA_DEL_LOTE in texto(vuelve)
    assert pedido.recepciones.count() == 1
    assert _existencia(g, "MAT-CEM") == D("15")


def test_al_cemento_ya_completo_no_se_le_ofrece_la_casilla_y_a_la_arena_si(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "15"})

    insumos = por_insumo._insumos(por_insumo._pantalla(client, pedido))

    assert elementos(insumos["Cemento gris"], "[data-directo-al-frente]") == []
    assert len(elementos(insumos["Arena"], "[data-directo-al-frente]")) == 1


def test_los_10_sin_casilla_entran_al_almacen(client, g, almacenista, pedido, archivos_en_memoria):
    # El control del rechazo de 10 con casilla: sin ella, entran al almacén en orden.
    client.force_login(almacenista)

    recepcion = _recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "10"})

    assert _del_cemento(g, recepcion) == {1: (D("4"), False), 2: (D("6"), False)}
    assert _existencia(g, "MAT-CEM") == D("10")


def test_en_una_recepcion_el_cemento_llega_al_frente_y_la_arena_al_almacen(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)

    recepcion = _recibir(
        client,
        pedido,
        archivos_en_memoria,
        {"Cemento gris": "15", "Arena": "0.8"},
        directo=["Cemento gris"],
    )

    assert _existencia(g, "MAT-ARE") == D("0.8")
    assert _existencia(g, "MAT-CEM") == 0
    assert {r.directo_al_frente for r in recepcion.renglones.all()} == {True, False}
    assert recepcion.renglones.count() == 4


@pytest.fixture
def con_guantes(g):
    """El pedido a Cemex del caso base con unos guantes de la bolsa de la obra."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        por_insumo.crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_tres_lotes(g, cemex)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def test_los_guantes_de_la_bolsa_no_traen_casilla_y_el_cemento_si(client, almacenista, con_guantes):
    client.force_login(almacenista)

    insumos = por_insumo._insumos(por_insumo._pantalla(client, con_guantes))

    assert elementos(insumos["Guantes de carnaza"], "[data-directo-al-frente]") == []
    assert "Llegó directo al frente" not in insumos["Guantes de carnaza"]
    assert len(elementos(insumos["Cemento gris"], "[data-directo-al-frente]")) == 1
    assert len(elementos(insumos["Arena"], "[data-directo-al-frente]")) == 1
