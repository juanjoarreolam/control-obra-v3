"""La casa de la obra lista sus presupuestos vigentes por tipo (spec #525, punto 2).

Vive en `config/tests` y no en `obras/tests`: publica presupuestos y `obras` está debajo de
`presupuesto` en las capas. La sección le llega a `obras/obra.html` por `config/navegacion.py`.

Los nombres se eligen para que un orden equivocado dé otro resultado: «Alumbrado público» y
«Vialidades» (urbanización) rodean por nombre a «Arboleda sintético» (vivienda), y «Vialidades» se
publica antes que «Alumbrado público».
"""

import re

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Presupuesto
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import archivo_sintetico, publicar_sintetico
from presupuesto.tipo_de_presupuesto import COMPARTEN
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SECCION = "[data-presupuestos-de-la-obra]"


def _de_otro_archivo(nombre: str, fork: str) -> bytes:
    """El sintético como si viniera de otro archivo de Opus: su propio fork y su nombre."""
    tablas = opus_sintetico.tablas()
    return archivo_sintetico(
        respaldo={**tablas.respaldo, "RecoveryForkID": fork},
        proyecto={**tablas.proyecto, "Nombre": nombre},
    )


def _publicar_la_urbanizacion(obra) -> None:
    for nombre, fork in [
        ("Vialidades", "7E2A9C4B-0000-4000-8000-0000000000AA"),
        ("Alumbrado público", "7E2A9C4B-0000-4000-8000-0000000000BB"),
    ]:
        publicar_sintetico(obra, _de_otro_archivo(nombre, fork))


def _por_tipo(html: str) -> list[tuple[str, list[str]]]:
    """Cada encabezado de tipo de la sección, con los nombres que lista debajo, en su orden."""
    seccion = elemento(html, SECCION)
    return [
        (
            texto(elemento(grupo, "[data-tipo]")),
            [texto(nombre) for nombre in elementos(grupo, "[data-presupuesto]")],
        )
        for grupo in elementos(seccion, "[data-grupo-de-tipo]")
    ]


def _ligas(html: str) -> list[str]:
    return re.findall(r'href="([^"]*)"', elemento(html, SECCION))


def _casa(client, usuario, obra) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("obras:obra", args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def control():
    """Control de obra en todas las obras: ve la casa de cada una."""
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra")
    return usuario


@pytest.fixture
def con_los_dos_tipos():
    obra = crear_obra()
    vivienda = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    _publicar_la_urbanizacion(obra)
    return obra, vivienda


def test_con_los_dos_tipos_lista_cada_presupuesto_bajo_su_tipo_y_dice_que_comparten(
    client, control, con_los_dos_tipos
):
    obra, _ = con_los_dos_tipos

    html = _casa(client, control, obra)

    assert _por_tipo(html) == [
        ("Vivienda", ["Arboleda sintético"]),
        ("Urbanización", ["Alumbrado público", "Vialidades"]),
    ]
    assert texto(elemento(elemento(html, SECCION), "[data-comparten]")) == COMPARTEN


def test_con_un_solo_tipo_no_sale_el_otro_encabezado_ni_la_linea(client, control):
    obra = crear_obra()
    _publicar_la_urbanizacion(obra)

    html = _casa(client, control, obra)

    assert _por_tipo(html) == [("Urbanización", ["Alumbrado público", "Vialidades"])]
    assert "data-comparten" not in html
    assert COMPARTEN not in html


def test_un_presupuesto_sin_version_vigente_no_sale_ni_cuenta_como_otro_tipo(client, control):
    obra = crear_obra()
    _publicar_la_urbanizacion(obra)
    Presupuesto.objects.create(
        obra=obra,
        nombre="Prototipo sin publicar",
        archivo_de_opus="x",
        familia_de_opus="y",
        nivel_de_lotificacion=2,
    )

    html = _casa(client, control, obra)

    assert _por_tipo(html) == [("Urbanización", ["Alumbrado público", "Vialidades"])]
    assert "Prototipo sin publicar" not in html


def test_una_obra_sin_presupuestos_no_muestra_la_seccion(client, control, con_los_dos_tipos):
    con_presupuestos, _ = con_los_dos_tipos
    sin_presupuestos = crear_obra("Los Fresnos")

    html = _casa(client, control, sin_presupuestos)

    assert elementos(html, SECCION) == []
    assert elementos(html, "[data-modulos]") != []  # la casa sí se pintó
    assert _por_tipo(_casa(client, control, con_presupuestos)) != []


def test_quien_abre_los_presupuestos_tiene_la_liga_a_cada_uno(client, admin, con_los_dos_tipos):
    obra, vivienda = con_los_dos_tipos
    lector = crear_usuario("lector")
    con_rol(admin, lector, obra, Accion.VER_PRESUPUESTOS)

    ligas = _ligas(_casa(client, lector, obra))

    assert len(ligas) == 3
    assert reverse("presupuesto:presupuesto", args=[vivienda.pk]) in ligas
    assert all(client.get(liga).status_code == 200 for liga in ligas)


def test_quien_ve_la_obra_sin_abrir_presupuestos_lee_los_nombres_sin_liga(
    client, admin, con_los_dos_tipos
):
    obra, vivienda = con_los_dos_tipos
    ajeno = crear_usuario("ajeno")
    con_rol(admin, ajeno, obra)

    html = _casa(client, ajeno, obra)

    assert _ligas(html) == []
    assert _por_tipo(html) == [
        ("Vivienda", ["Arboleda sintético"]),
        ("Urbanización", ["Alumbrado público", "Vialidades"]),
    ]
    assert client.get(reverse("presupuesto:presupuesto", args=[vivienda.pk])).status_code == 403
