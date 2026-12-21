"""La página de lo que no existe o no está entre lo que cada quien ve (`templates/404.html`): en
español, con la liga al inicio, y también sin sesión."""

import pytest
from django.template.loader import render_to_string
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, texto

LO_QUE_DICE = (
    "No se encontró la página "
    "La dirección no existe, o lo que pide no está entre lo que puedes ver. "
    "Ir al inicio"
)


def _lo_dice(html: str) -> None:
    contenido = elemento(html, "#contenido")
    assert texto(contenido) == LO_QUE_DICE
    assert '<a href="/">Ir al inicio</a>' in contenido
    assert '<html lang="es-MX">' in html


@pytest.mark.django_db
@pytest.mark.parametrize("con_sesion", [False, True], ids=["sin sesion", "con sesion"])
def test_una_direccion_que_no_existe_lo_dice_en_espanol_y_liga_al_inicio(client, con_sesion):
    if con_sesion:
        client.force_login(crear_usuario("residente"))

    respuesta = client.get("/no-existe/")

    assert respuesta.status_code == 404
    _lo_dice(respuesta.text)
    assert reverse("inicio") == "/"


@pytest.mark.django_db
def test_lo_que_no_ve_y_lo_que_no_existe_se_contestan_igual(client):
    suya, ajena = crear_obra("Arboleda"), crear_obra("Cumbres")
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", suya)
    client.force_login(contabilidad)
    url = reverse("pagos:lo_por_pagar")

    de_otra = client.get(url, {"obra": ajena.pk})
    no_existe = client.get(url, {"obra": 999999})

    assert de_otra.status_code == no_existe.status_code == 404
    _lo_dice(de_otra.text)
    assert de_otra.text == no_existe.text
    assert client.get(url, {"obra": suya.pk}).status_code == 200  # control


def test_se_pinta_sin_ningun_contexto():
    _lo_dice(render_to_string("404.html"))
