"""Publicar pregunta el tipo con su nombre y lo dice después (spec #525, puntos 5, 6 y 9): en la
versión base, «¿De qué es este presupuesto?» con «Vivienda» y «Urbanización»; el nivel de
lotificación solo cuenta con «Vivienda». Lo que el CSS muestra u oculta se prueba en
`test_tipo_al_publicar_en_navegador.py`."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto import vigente
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_partidas_de_urbanizacion,
    publicar_sintetico,
)
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

VIVIENDA_IMPLICA = (
    "Tiene lotes. Se requisita, se captura avance y se programa por lote. "
    "Su avance se lee como de vivienda."
)
URBANIZACION_IMPLICA = (
    "No tiene lotes. Se requisita y se captura por partida de control. "
    "Su avance se lee como de urbanización."
)
SE_PUEDE_CAMBIAR = (
    "El tipo se puede cambiar solo mientras el presupuesto no tenga partidas de control."
)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def admin(client):
    admin = crear_administrador()
    client.force_login(admin)
    return admin


def _url(admin, obra, contenido):
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", contenido)
    return reverse("presupuesto:revisar", args=[archivo.pk])


def _marcada(opcion: str) -> bool:
    """¿El radio de la opción llega marcado?"""
    (radio,) = re.findall(r"<input[^>]*>", opcion)
    return re.search(r"\schecked\b", radio) is not None


@pytest.mark.parametrize(
    ("contenido", "marcada", "sin_marcar"),
    [
        # Tres edificios idénticos: la app propone el nivel 2.
        (archivo_sintetico, "Vivienda", "Urbanización"),
        # Terracerías y Pavimentos no son hermanos idénticos: no hay nivel que proponer.
        (con_partidas_de_urbanizacion, "Urbanización", "Vivienda"),
    ],
    ids=["con hermanos idénticos", "sin ellos"],
)
def test_la_base_pregunta_el_tipo_con_lo_que_implica_y_marca_el_que_propone(
    client, obra, admin, contenido, marcada, sin_marcar
):
    pagina = client.get(_url(admin, obra, contenido())).text

    pregunta = elemento(pagina, "[data-tipo-de-presupuesto]")
    vivienda = elemento(pregunta, "[data-tipo=vivienda]")
    urbanizacion = elemento(pregunta, "[data-tipo=urbanizacion]")
    assert "¿De qué es este presupuesto?" in texto(pregunta)
    assert texto(vivienda) == f"Vivienda {VIVIENDA_IMPLICA}"
    assert texto(urbanizacion) == f"Urbanización {URBANIZACION_IMPLICA}"
    assert SE_PUEDE_CAMBIAR in texto(pregunta)
    # Lo que se envía es el valor del tipo, no su texto en pantalla.
    assert re.findall(r'<input[^>]*value="([^"]*)"', pregunta) == ["vivienda", "urbanizacion"]
    opciones = {"Vivienda": vivienda, "Urbanización": urbanizacion}
    assert _marcada(opciones[marcada])
    assert not _marcada(opciones[sin_marcar])


def test_el_nivel_al_publicar_ofrece_solo_los_niveles(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    nivel = elemento(pagina, "[data-nivel-de-lotificacion]")

    assert "Nivel 2 · 3 agrupadores" in nivel
    # La opción de quedarse sin lotes («Urbanización: sin lotes…») es de cambiar el nivel.
    assert "sin lotes" not in nivel.lower()
    assert 'value=""' not in nivel


def test_cambiar_el_nivel_sigue_ofreciendo_la_urbanizacion_sin_lotes(client, obra, admin):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto

    pantalla = client.get(reverse("presupuesto:lotificacion", args=[presupuesto.pk])).text

    cambio = elemento(pantalla, "[data-cambio-de-nivel]")
    assert "Urbanización: sin lotes, se requisita solo por partida de control" in cambio
    assert "Nivel 2 · 3 agrupadores" in cambio


def test_con_vivienda_y_el_nivel_2_publica_sus_3_lotes_y_lo_dice(client, obra, admin):
    url = _url(admin, obra, archivo_sintetico())

    publicada = client.post(
        url, {"tipo": "vivienda", "nivel_de_lotificacion": "2"}, follow=True
    ).text

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.nivel_de_lotificacion == 2
    assert len(vigente.lotes(presupuesto)) == 3
    (exito,) = [m for m in mensajes(publicada) if "publicada" in m]
    assert exito.startswith("Versión 1 de Arboleda sintético publicada: ")
    assert exito.endswith(" Publicado como presupuesto de vivienda.")


def test_con_urbanizacion_publica_sin_lotes_aunque_llegue_un_nivel(client, obra, admin):
    url = _url(admin, obra, archivo_sintetico())

    publicada = client.post(
        url, {"tipo": "urbanizacion", "nivel_de_lotificacion": "2"}, follow=True
    ).text

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.nivel_de_lotificacion is None
    assert vigente.lotes(presupuesto) == []
    (exito,) = [m for m in mensajes(publicada) if "publicada" in m]
    assert exito.endswith(" Publicado como presupuesto de urbanización.")


def test_con_vivienda_y_sin_nivel_no_publica_y_pide_elegirlo(client, obra, admin):
    url = _url(admin, obra, archivo_sintetico())

    respuesta = client.post(url, {"tipo": "vivienda"})

    assert respuesta.status_code == 200
    assert not Presupuesto.objects.filter(obra=obra).exists()
    nivel = elemento(respuesta.text, "[data-nivel-de-lotificacion]")
    assert "Elige el nivel de lotificación" in texto(nivel)
    # Control: la pregunta del tipo no trae error; lo que falta es el nivel.
    assert "Elige" not in texto(elemento(respuesta.text, "[data-tipo-de-presupuesto]"))


def test_con_vivienda_y_un_nivel_que_no_esta_entre_las_opciones_da_un_solo_error(
    client, obra, admin
):
    url = _url(admin, obra, archivo_sintetico())

    respuesta = client.post(url, {"tipo": "vivienda", "nivel_de_lotificacion": "99"})

    assert respuesta.status_code == 200
    assert not Presupuesto.objects.filter(obra=obra).exists()
    errores = respuesta.context["form"].errors["nivel_de_lotificacion"]
    assert len(errores) == 1
    assert "99" in errores[0]  # el de la opción que no existe
    nivel = texto(elemento(respuesta.text, "[data-nivel-de-lotificacion]"))
    assert "99" in nivel
    assert "Elige el nivel de lotificación" not in nivel


def test_sin_tipo_no_publica(client, obra, admin):
    url = _url(admin, obra, archivo_sintetico())

    respuesta = client.post(url, {"nivel_de_lotificacion": "2"})

    assert respuesta.status_code == 200
    assert not Presupuesto.objects.filter(obra=obra).exists()
    assert "obligatorio" in texto(elemento(respuesta.text, "[data-tipo-de-presupuesto]"))


@pytest.mark.parametrize(
    ("nivel", "tipo"), [(2, "Vivienda"), (None, "Urbanización")], ids=["vivienda", "urbanización"]
)
def test_una_version_siguiente_no_pregunta_el_tipo_y_lo_dice_en_su_encabezado(
    client, obra, admin, nivel, tipo
):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=nivel).presupuesto
    url = _url(admin, obra, archivo_sintetico())

    pagina = client.get(url).text
    publicada = client.post(url, {}, follow=True).text

    encabezado = texto(elemento(pagina, "[data-la-version]"))
    assert encabezado.startswith(f"Versión 2 de Arboleda sintético · {tipo} ")
    assert "data-tipo-de-presupuesto" not in pagina
    assert "data-nivel-de-lotificacion" not in pagina
    assert presupuesto.versiones.count() == 2
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == nivel
    (exito,) = [m for m in mensajes(publicada) if "publicada" in m]
    assert exito.endswith(f" Publicado como presupuesto de {tipo.lower()}.")
