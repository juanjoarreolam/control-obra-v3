"""Las páginas con que la app contesta sin permiso (`templates/403.html`), a un formulario de una
sesión anterior (`403_csrf.html`), a un error suyo (`500.html`) y a lo que no se entiende
(`400.html`): en español, sin menú y con la liga al inicio, como la de no encontrada
(`test_pagina_no_encontrada.py`). Django las toma por su nombre."""

import pytest
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, texto

SIN_PERMISO = (
    "No tienes permiso para ver esto Si lo necesitas, pide el rol al administrador. Ir al inicio"
)
DE_OTRA_SESION = (
    "No se guardó Esta pantalla se quedó abierta de una sesión anterior y no se guardó nada. "
    "Vuelve atrás, recarga la página e inténtalo de nuevo. Ir al inicio"
)
FALLO = "Algo falló de nuestro lado Antes de repetirlo, revisa si quedó registrado. Ir al inicio"
NO_SE_ENTENDIO = "No se entendió lo que se mandó Vuelve atrás e inténtalo de nuevo. Ir al inicio"


def _dice(html: str, que: str) -> None:
    contenido = elemento(html, "#contenido")
    assert texto(contenido) == que
    assert '<a href="/">Ir al inicio</a>' in contenido
    assert '<html lang="es-MX">' in html


@pytest.mark.django_db
def test_sin_permiso_dice_a_quien_pedirlo(client):
    suya, ajena = crear_obra("Arboleda"), crear_obra("Cumbres")
    residente = crear_usuario("residente")
    asignar(residente, "residente", suya)
    client.force_login(residente)

    respuesta = client.get(reverse("obras:obra", args=[ajena.pk]))

    assert respuesta.status_code == 403
    _dice(respuesta.text, SIN_PERMISO)
    assert client.get(reverse("obras:obra", args=[suya.pk])).status_code == 200  # control


@pytest.mark.django_db
def test_el_formulario_de_una_sesion_anterior_dice_que_no_se_guardo():
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(crear_usuario("residente"))

    respuesta = navegador.post(reverse("cuentas:cambiar_contrasena"), {"old_password": "x"})

    assert respuesta.status_code == 403
    _dice(respuesta.text, DE_OTRA_SESION)


@pytest.mark.django_db
def test_un_error_de_la_app_pide_revisar_antes_de_repetir(client, monkeypatch):
    client.force_login(crear_usuario("residente"))
    url = reverse("obras:lista")
    assert client.get(url).status_code == 200  # control

    def falla(*args, **kwargs):
        raise RuntimeError

    monkeypatch.setattr("obras.views.filtrar", falla)
    client.raise_request_exception = False
    respuesta = client.get(url)

    assert respuesta.status_code == 500
    _dice(respuesta.text, FALLO)


def test_lo_que_no_se_entiende_se_dice_en_espanol(client):
    respuesta = client.get("/salud/", headers={"host": "otro.invalid"})

    assert respuesta.status_code == 400
    _dice(respuesta.text, NO_SE_ENTENDIO)


@pytest.mark.parametrize(
    ("plantilla", "que"),
    [
        ("403.html", SIN_PERMISO),
        ("403_csrf.html", DE_OTRA_SESION),
        ("500.html", FALLO),
        ("400.html", NO_SE_ENTENDIO),
    ],
)
def test_se_pintan_sin_ningun_contexto(plantilla, que):
    """El 500 y el 400 no lo tienen."""
    _dice(render_to_string(plantilla), que)
