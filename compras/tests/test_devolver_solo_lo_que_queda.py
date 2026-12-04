"""«Devolver al proveedor» se ofrece solo cuando a algún insumo de la recepción le queda algo por
devolver, y Devolver trae solo esos insumos (spec #765, historias 19, 20 y 26).

Caso base de la recepción: el pedido a Cemex lleva cemento 4 bultos en Muros E1 y 6 en Muros E2
(R-1) y 5 en Muros E3 (R-2), y arena 0.8 m3 en Muros E1 (R-2). El almacenista recibe todo al
almacén, salvo donde la prueba dice otra cosa.
"""

import pytest
from django.urls import reverse

from compras.tests.utiles import (
    arboleda,
    campos_por_insumo,
    envio_de_devolver,
    formulario_de_devolver,
    recibir_el_caso_base,
)
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 771"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def recepcion(g, almacenista, archivos_en_memoria):
    """La recepción de todo el pedido del caso base, al almacén."""
    return recibir_el_caso_base(g, almacenista, archivos_en_memoria, FOTO)


def _devolver(client, recepcion, cantidades: dict[str, str]):
    """Devuelve desde la pantalla ({descripción del insumo: cantidad}), con los campos y el token
    que trae."""
    url = reverse("compras:devolver", args=[recepcion.pk])
    envio = envio_de_devolver(client, recepcion, cantidades, motivo="Llegó dañado")
    respuesta = client.post(url, envio)
    assert respuesta.status_code == 302
    return respuesta


def _detalle(client, recepcion) -> str:
    return client.get(reverse("compras:recepcion", args=[recepcion.pk])).content.decode()


def _ofrece_devolver(client, recepcion) -> bool:
    """¿Las acciones de la recepción traen «Devolver al proveedor»?"""
    pantalla = _detalle(client, recepcion)
    url = reverse("compras:devolver", args=[recepcion.pk])
    acciones = "".join(elementos(pantalla, "[data-acciones-de-la-recepcion]"))
    if url in acciones:
        assert "Devolver al proveedor" in texto(acciones)
        return True
    assert url not in pantalla
    return False


def _devoluciones_listadas(client, recepcion) -> str:
    """La cuenta de «Devoluciones al proveedor» del detalle."""
    seccion = elemento(_detalle(client, recepcion), "[data-devoluciones-de-la-recepcion]")
    return texto(seccion)


# La recepción ofrece «Devolver al proveedor» solo si a algún insumo le queda algo.


def test_devuelto_el_cemento_el_boton_sigue_porque_a_la_arena_le_queda(
    client, almacenista, recepcion
):
    client.force_login(almacenista)
    assert _ofrece_devolver(client, recepcion)

    _devolver(client, recepcion, {"Cemento gris": "15"})

    assert _ofrece_devolver(client, recepcion)


def test_devuelta_tambien_la_arena_el_boton_ya_no_sale(client, almacenista, recepcion):
    client.force_login(almacenista)
    _devolver(client, recepcion, {"Cemento gris": "15"})

    _devolver(client, recepcion, {"Arena": "0.8"})

    assert not _ofrece_devolver(client, recepcion)
    # Control: la recepción sí lista sus 2 devoluciones.
    assert _devoluciones_listadas(client, recepcion).startswith("Devoluciones al proveedor 2")


def test_si_a_la_arena_le_queda_0_0001_el_boton_sigue(client, almacenista, recepcion):
    client.force_login(almacenista)
    _devolver(client, recepcion, {"Cemento gris": "15"})

    _devolver(client, recepcion, {"Arena": "0.7999"})

    assert _ofrece_devolver(client, recepcion)


def test_con_la_arena_directo_al_frente_devuelto_el_cemento_no_hay_boton(
    client, g, almacenista, archivos_en_memoria
):
    recepcion = recibir_el_caso_base(
        g, almacenista, archivos_en_memoria, FOTO, arena_directo_al_frente=True
    )
    client.force_login(almacenista)
    assert _ofrece_devolver(client, recepcion)  # control: con el cemento en el almacén, sí

    _devolver(client, recepcion, {"Cemento gris": "15"})

    assert not _ofrece_devolver(client, recepcion)


# Devolver trae solo los insumos a los que les queda algo, y lo dice cuando no hay ninguno.


def test_devuelto_el_cemento_devolver_trae_solo_la_arena(client, almacenista, recepcion):
    client.force_login(almacenista)
    _devolver(client, recepcion, {"Cemento gris": "15"})

    pantalla = client.get(reverse("compras:devolver", args=[recepcion.pk])).content.decode()

    renglones = elementos(pantalla, "[data-captura]")
    assert [texto(elemento(r, "[data-insumo]")) for r in renglones] == ["Arena"]
    assert "Se pueden devolver 0.8 m3 · sale del almacén" in texto(renglones[0])
    assert "Cemento gris" not in texto(elemento(pantalla, "[data-insumos-por-devolver]"))


def test_devuelto_todo_devolver_dice_que_no_hay_nada(client, almacenista, recepcion):
    client.force_login(almacenista)
    _devolver(client, recepcion, {"Cemento gris": "15", "Arena": "0.8"})

    pantalla = client.get(reverse("compras:devolver", args=[recepcion.pk])).content.decode()

    assert "No hay nada de esta recepción que se pueda devolver desde el almacén." in texto(
        elemento(pantalla, "[data-nada-por-devolver]")
    )
    assert "cantidad-" not in pantalla
    assert "Registrar devolución" not in pantalla


def test_dos_formularios_abiertos_el_segundo_no_registra_nada(client, almacenista, recepcion):
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    envios = []
    for _ in range(2):  # cada uno con su token
        pantalla, token = formulario_de_devolver(client, recepcion)
        campo = campos_por_insumo(pantalla)["Cemento gris"]
        envios.append({campo: "15", "motivo": "Llegó dañado", "token": token})

    primero = client.post(url, envios[0])
    segundo = client.post(url, envios[1])

    assert primero.status_code == 302
    assert segundo.status_code == 200
    errores = elemento(segundo.content.decode(), "[data-errores-de-la-devolucion]")
    assert "De «Cemento gris» en esta recepción solo quedan 0 bulto por devolver." in texto(errores)
    assert recepcion.devoluciones.count() == 1
