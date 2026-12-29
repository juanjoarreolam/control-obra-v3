"""Las pantallas del almacén leen el libro de una vez: consultan lo mismo con un insumo con
existencia que con cinco (spec #210, ticket #211). Escritas contra el libro que llevaba la
existencia por insumo de la obra, antes de pasarla al almacén y la clave."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import conteos, libro
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def compras(arboleda):
    usuario = crear_usuario("compras")
    asignar(usuario, "compras", arboleda)
    return usuario


def _entran(obra, quien, *claves) -> None:
    for clave in claves:
        insumo = _insumo(obra, clave=clave)
        for costo in ("200", "230"):
            libro.registrar_entrada(
                insumo, Cantidad(D("10")), costo_unitario=D(costo), origen=obra, quien=quien
            )


def _consultas(client, url) -> tuple[int, str]:
    """Cuántas hace la página y su HTML, con los cachés del proceso ya llenos."""
    client.get(url)
    with CaptureQueriesContext(connection) as hechas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return len(hechas), respuesta.content.decode()


@pytest.mark.parametrize("quien", ["almacenista", "compras"])  # sin costos y con costos
def test_existencias_consulta_lo_mismo_con_un_insumo_que_con_cinco(
    client, arboleda, almacenista, compras, quien
):
    client.force_login({"almacenista": almacenista, "compras": compras}[quien])
    url = reverse("almacen:existencias", args=[arboleda.pk])

    _entran(arboleda, almacenista, "MAT-1")
    con_uno, _ = _consultas(client, url)
    _entran(arboleda, almacenista, "MAT-2", "MAT-3", "MAT-4", "MAT-5")
    con_cinco, html = _consultas(client, url)

    assert con_cinco == con_uno
    assert html.count('id="insumo-') == 5  # control: salen los cinco


def test_elegir_el_insumo_de_la_salida_consulta_lo_mismo_con_uno_que_con_cinco(
    client, arboleda, almacenista
):
    client.force_login(almacenista)
    url = reverse("almacen:nueva_salida", args=[arboleda.pk])

    _entran(arboleda, almacenista, "MAT-1")
    con_uno, _ = _consultas(client, url)
    _entran(arboleda, almacenista, "MAT-2", "MAT-3", "MAT-4", "MAT-5")
    con_cinco, html = _consultas(client, url)

    assert con_cinco == con_uno
    assert all(f"MAT-{n}" in html for n in range(1, 6))  # control: salen los cinco


def test_capturar_el_conteo_consulta_lo_mismo_con_un_insumo_que_con_cinco(
    client, almacenista, arboleda
):
    client.force_login(almacenista)

    def abierto(obra, *claves) -> str:
        _entran(obra, almacenista, *claves)
        conteo = conteos.crear(almacenista, obra, todos=True)
        assert conteo.renglones.count() == len(claves)
        return reverse("almacen:conteo", args=[conteo.pk])

    alameda = crear_obra("Alameda")
    asignar(almacenista, "almacenista", alameda)

    con_uno, _ = _consultas(client, abierto(arboleda, "MAT-1"))
    con_cinco, html = _consultas(
        client, abierto(alameda, "MAT-1", "MAT-2", "MAT-3", "MAT-4", "MAT-5")
    )

    assert con_cinco == con_uno
    assert all(f"MAT-{n}" in html for n in range(1, 6))  # control: salen los cinco


def test_abrir_un_conteo_de_todo_lee_las_existencias_de_una_vez(arboleda, almacenista):
    def consultas_al_abrir(obra, *claves) -> int:
        _entran(obra, almacenista, *claves)
        with CaptureQueriesContext(connection) as hechas:
            conteo = conteos.crear(almacenista, obra, todos=True)
        assert conteo.renglones.count() == len(claves)
        return len(hechas)

    consultas_al_abrir(crear_obra("Sauces"), "MAT-1")  # llena los cachés del proceso

    assert consultas_al_abrir(arboleda, "MAT-1") == consultas_al_abrir(
        crear_obra("Alameda"), "MAT-1", "MAT-2", "MAT-3", "MAT-4", "MAT-5"
    )
