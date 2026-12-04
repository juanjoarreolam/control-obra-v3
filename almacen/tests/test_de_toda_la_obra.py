"""El rótulo «De toda la obra: vivienda y urbanización» bajo el título de Existencias, Salidas,
Traspasos y Ajustes, solo cuando la obra trae los dos tipos entre sus presupuestos vigentes
(spec #525, punto 3). Una obra de un solo tipo se ve como antes."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Presupuesto
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

ROTULO = "De toda la obra: vivienda y urbanización"
# La ruta de cada pantalla y el título que escribe su <h1>.
PANTALLAS = [
    ("almacen:existencias", "Existencias"),
    ("almacen:salidas", "Salidas"),
    ("almacen:traspasos", "Traspasos"),
    ("almacen:ajustes", "Ajustes de inventario"),
]


def _obra(*niveles):
    """Una obra con un presupuesto publicado por cada nivel de lotificación (`None`: sin lotes,
    urbanización) y su almacenista."""
    obra = crear_obra()
    for i, nivel in enumerate(niveles):
        contenido = de_otro_archivo(f"Sintético {i}") if i else None
        publicar_sintetico(obra, contenido, nivel_de_lotificacion=nivel)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", obra)
    return obra, almacenista


def _pantalla(client, obra, almacenista, ruta) -> str:
    client.force_login(almacenista)
    respuesta = client.get(reverse(ruta, args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _bajo_el_titulo(html, titulo) -> bool:
    """Si el rótulo viene justo después del <h1> de la pantalla."""
    return bool(
        re.search(rf"<h1>{re.escape(titulo)}.*?</h1>\s*<p [^>]*data-de-toda-la-obra", html, re.S)
    )


@pytest.mark.parametrize(("ruta", "titulo"), PANTALLAS)
def test_con_los_dos_tipos_el_rotulo_va_bajo_el_titulo(client, ruta, titulo):
    obra, almacenista = _obra(2, None)

    html = _pantalla(client, obra, almacenista, ruta)

    assert texto(elemento(html, "[data-de-toda-la-obra]")) == ROTULO
    assert _bajo_el_titulo(html, titulo)


@pytest.mark.parametrize(("ruta", "titulo"), PANTALLAS)
@pytest.mark.parametrize("nivel_de_lotificacion", [2, None], ids=["vivienda", "urbanizacion"])
def test_una_obra_de_un_solo_tipo_no_trae_el_rotulo(client, ruta, titulo, nivel_de_lotificacion):
    # Dos presupuestos del mismo tipo no son dos tipos.
    obra, almacenista = _obra(nivel_de_lotificacion, nivel_de_lotificacion)

    html = _pantalla(client, obra, almacenista, ruta)

    assert f"<h1>{titulo}" in html  # la pantalla salió, con su título
    assert "data-de-toda-la-obra" not in html
    assert ROTULO not in html


@pytest.mark.parametrize(("ruta", "titulo"), PANTALLAS)
def test_un_presupuesto_sin_version_vigente_no_cuenta(client, ruta, titulo):
    obra, almacenista = _obra(2)
    Presupuesto.objects.create(
        obra=obra, nombre="Urbanización sin publicar", archivo_de_opus="x", familia_de_opus="y"
    )

    html = _pantalla(client, obra, almacenista, ruta)

    assert f"<h1>{titulo}" in html
    assert "data-de-toda-la-obra" not in html
