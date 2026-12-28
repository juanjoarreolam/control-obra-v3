"""El rechazo de una salida del almacén dice en un solo viaje todo lo que le falta: lo que rebasa
la existencia y quién recibe, cada cosa en su campo, y la pantalla abre en el primer campo con
error. Y el de una devolución al almacén devuelve lo escrito.

Datos y ayudas: `almacen.tests.salida_una_vez`; hay 10 bultos de «Cemento gris» y un kilo es 0.02
bulto. El orden, sin JavaScript; el foco ya en la página, en
`test_salida_por_concepto_en_navegador.py`."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas, unidades
from almacen.tests.salida_una_vez import (
    a_la_partida,
    a_varios_conceptos,
    cantidades,
    con_requisiciones,
    errores,
    manda,
    mensajes,
)
from almacen.tests.test_salidas import obra_con_almacen
from cuentas.doble_envio import CADUCO
from presupuesto.models import Insumo, TipoRecurso
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

QUIEN = "Anota quién recibe el material."
NO_ALCANZA = "Cemento gris: Sale más de la existencia: hay 10 bulto."


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "10")


@pytest.fixture
def almacenista(client, g):
    client.force_login(g.almacenista)
    return client


@pytest.fixture
def varios(g):
    with con_requisiciones(g):
        yield


def _rechazada(client, url: str, datos: dict) -> str:
    """La captura que se volvió a pintar tras mandar `datos`, con el token de una apertura."""
    respuesta = manda(client, url, {**envio_al_abrir(client, url), **datos})
    assert respuesta.redirect_chain == []
    return respuesta.content.decode()


def _error_de(html: str, campo: str) -> list[str]:
    return [texto(e) for e in elementos(html, f"#id_{campo}_error")]


def _con_el_foco(html: str) -> list[str]:
    """El nombre del campo en que abre la pantalla (`autofocus`)."""
    formulario = elemento(html, "[data-subida]")
    con_foco = re.findall(r"<(?:input|select|textarea)[^>]*\sautofocus[^>]*>", formulario)
    return [re.search(r'name="([^"]+)"', etiqueta)[1] for etiqueta in con_foco]


# La salida a una partida.


def test_lo_que_no_alcanza_y_quien_recibe_salen_juntos_cada_uno_en_su_campo(
    almacenista, g, cemento
):
    html = _rechazada(almacenista, a_la_partida(g, cemento, g.muros(1)), {"cantidad": "12"})

    assert _error_de(html, "cantidad") == [NO_ALCANZA]
    assert _error_de(html, "recibe") == [QUIEN]
    assert _error_de(html, "otro") == []
    assert elementos(html, "[data-errores-de-la-salida]") == []
    assert _con_el_foco(html) == ["cantidad"]
    assert not salidas.de_la_obra(g.obra).exists() and libro.existencia(cemento) == D("10")


def test_con_quien_recibe_queda_solo_lo_que_no_alcanza(almacenista, g, cemento):
    url = a_la_partida(g, cemento, g.muros(1))

    html = _rechazada(almacenista, url, {"cantidad": "12", "otro": "Don Chuy"})

    assert (_error_de(html, "cantidad"), _error_de(html, "recibe")) == ([NO_ALCANZA], [])
    assert _con_el_foco(html) == ["cantidad"]


def test_si_la_cantidad_alcanza_la_pantalla_abre_en_quien_recibe(almacenista, g, cemento):
    html = _rechazada(almacenista, a_la_partida(g, cemento, g.muros(1)), {"cantidad": "10"})

    assert (_error_de(html, "cantidad"), _error_de(html, "recibe")) == ([], [QUIEN])
    assert _con_el_foco(html) == ["recibe"]


def test_la_existencia_se_revisa_en_la_unidad_elegida(almacenista, g, cemento):
    """600 kilo son 12 bultos y hay 10; 400 son 8 y alcanzan."""
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    url = a_la_partida(g, cemento, g.muros(1))

    de_mas = _rechazada(almacenista, url, {"cantidad": "600", "unidad": str(kilo.pk)})
    alcanzan = _rechazada(almacenista, url, {"cantidad": "400", "unidad": str(kilo.pk)})

    assert _error_de(de_mas, "cantidad") == [NO_ALCANZA]
    assert _error_de(alcanzan, "cantidad") == [] and _error_de(alcanzan, "recibe") == [QUIEN]


def test_otra_persona_sin_su_nombre_pide_el_nombre_en_su_campo(almacenista, g, cemento):
    url = a_la_partida(g, cemento, g.muros(1))

    html = _rechazada(almacenista, url, {"cantidad": "3", "recibe": "otra", "otro": "  "})

    assert (_error_de(html, "otro"), _error_de(html, "recibe")) == ([QUIEN], [])
    assert _con_el_foco(html) == ["otro"]
    # Control: con el nombre, se registra a esa persona.
    envio = {**envio_al_abrir(almacenista, url), "cantidad": "3", "recibe": "otra"}
    manda(almacenista, url, envio, {"otro": "Don Chuy"})
    (salida,) = salidas.de_la_obra(g.obra)
    assert salida.recibe == "Don Chuy"


@pytest.mark.parametrize("a_varias", [False, True], ids=["una-partida", "varias"])
def test_recibe_abre_sin_nadie_elegido_y_otra_persona_es_una_opcion_mas(
    almacenista, g, cemento, a_varias
):
    if a_varias:
        with con_requisiciones(g):
            html = almacenista.get(a_varios_conceptos(g, cemento)).content.decode()
    else:
        html = almacenista.get(a_la_partida(g, cemento, g.muros(1))).content.decode()

    selector = elemento(html, "#id_recibe")
    opciones = re.findall(r'<option value="([^"]*)"([^>]*)>([^<]*)</option>', selector)
    assert opciones[:2] == [
        ("", " selected", "Elige quién recibe"),
        ("otra", "", "Otra persona (escribe abajo)"),
    ]
    assert len(opciones) > 2  # control: y luego, los usuarios de la obra


def test_un_formulario_que_caduco_dice_solo_eso(almacenista, g, cemento):
    """Sin su token no se sabe si ya se envió: no se le revisa nada más."""
    url = a_la_partida(g, cemento, g.muros(1))
    respuesta = manda(almacenista, url, {"cantidad": "12", "unidad": "", "recibe": "", "otro": ""})

    assert errores(respuesta) == [CADUCO]


# La salida a varias partidas.


def test_a_varias_partidas_lo_que_no_alcanza_va_arriba_con_una_liga_a_quien_recibe(
    almacenista, g, cemento, varios
):
    url = a_varios_conceptos(g, cemento)

    html = _rechazada(almacenista, url, cantidades(g, {1: "6", 2: "5"}))

    arriba = elemento(html, "[data-errores-de-la-salida]")
    assert "Entre todas las partidas salen 11 bulto y hay 10 bulto en el almacén" in texto(arriba)
    assert 'href="#id_recibe"' in elemento(arriba, "[data-falta-quien-recibe]")
    assert _error_de(html, "recibe") == [QUIEN]
    assert _con_el_foco(html) == []  # el error está arriba, donde abre la página
    assert not salidas.de_la_obra(g.obra).exists()

    # Control: con quién recibe, arriba queda solo lo que no alcanza.
    html = _rechazada(almacenista, url, {**cantidades(g, {1: "6", 2: "5"}), "otro": "Don Chuy"})
    assert elementos(html, "[data-falta-quien-recibe]") == [] and _error_de(html, "recibe") == []
    assert "salen 11 bulto" in texto(elemento(html, "[data-errores-de-la-salida]"))


def test_a_varias_partidas_que_alcanzan_la_pantalla_abre_en_quien_recibe(
    almacenista, g, cemento, varios
):
    html = _rechazada(almacenista, a_varios_conceptos(g, cemento), cantidades(g, {1: "6", 2: "4"}))

    assert elementos(html, "[data-errores-de-la-salida]") == []
    assert _error_de(html, "recibe") == [QUIEN]
    assert _con_el_foco(html) == ["recibe"]


# La devolución al almacén.


def test_la_devolucion_rechazada_vuelve_con_la_cantidad_y_la_nota_escritas(almacenista, g, cemento):
    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy")
    detalle = reverse("almacen:salida", args=[salida.pk])
    devolver = reverse("almacen:devolver", args=[salida.pk])
    envio = {**envio_al_abrir(almacenista, detalle), "cantidad": "4", "nota": "Sobró del castillo"}

    rechazo = manda(almacenista, devolver, envio)

    assert mensajes(rechazo) == [
        ("No se devuelve más de lo que salió. Quedan 3 bulto por devolver.", "error")
    ]
    html = rechazo.content.decode()
    assert 'value="4"' in elemento(html, "#id_cantidad")
    assert texto(elemento(html, "#id_nota")) == "Sobró del castillo"
    assert not salida.devoluciones.exists()
    # Control: la salida abierta de nuevo trae el formulario vacío.
    abierta = almacenista.get(detalle).content.decode()
    assert "value=" not in elemento(abierta, "#id_cantidad")
    assert texto(elemento(abierta, "#id_nota")) == ""


# El aviso de lo que quedó fuera de explosión dice por qué, partida por partida.


def test_cada_partida_fuera_de_explosion_dice_cuanto_lleva_y_de_cuanto_es(
    almacenista, g, cemento, varios
):
    url = a_varios_conceptos(g, cemento)
    # Muros explota 4 bultos en cada entrega: 5 y 4.5 la rebasan; en el Edificio 3, no.
    datos = {**cantidades(g, {1: "5", 2: "4.5", 3: "0.5"}), "otro": "Don Chuy"}

    respuesta = manda(almacenista, url, {**envio_al_abrir(almacenista, url), **datos})

    assert mensajes(respuesta)[1:] == [
        (
            "Quedó fuera de explosión: «Muros · Entrega de Edificio 1» lleva 5 bulto de Cemento "
            "gris y su explosión es de 4; «Muros · Entrega de Edificio 2» lleva 4.5 bulto de "
            "Cemento gris y su explosión es de 4. Si no era esa partida, devuélvela al almacén "
            "desde la salida.",
            "warning",
        )
    ]


def test_un_insumo_que_no_esta_en_la_explosion_de_la_partida_lo_dice(almacenista, g):
    Insumo.objects.create(
        obra=g.obra,
        clave="MAT-PIS",
        descripcion="Piso cerámico",
        unidad="M2",
        tipo=TipoRecurso.MATERIAL,
        costo=D("300"),
    )
    piso = g.entra("MAT-PIS", "7")
    url = a_la_partida(g, piso, g.muros(2))
    envio = {**envio_al_abrir(almacenista, url), "cantidad": "1.5", "otro": "Don Chuy"}

    respuesta = manda(almacenista, url, envio)

    assert mensajes(respuesta)[1:] == [
        (
            "Quedó fuera de explosión: Piso cerámico no está en la explosión de «Muros · Entrega "
            "de Edificio 2». Si no era esa partida, devuélvela al almacén desde la salida.",
            "warning",
        )
    ]
