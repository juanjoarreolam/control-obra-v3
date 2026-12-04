"""La pantalla de inicio ofrece solo lo que el usuario puede usar."""

import pytest
from django.urls import reverse

from obras.tests.utiles import (
    asignar,
    crear_administrador,
    crear_obra,
    crear_usuario,
)
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

ADMINISTRACION = ["cuentas:usuarios", "cuentas:roles", "obras:roles", "cuentas:historial"]


def test_el_administrador_ve_las_pantallas_de_administracion(client):
    client.force_login(crear_administrador())

    # En el menú: la navegación inferior lleva a la lista de obras a quien no tiene obra actual.
    menu = elemento(client.get(reverse("inicio")).text, "#menu")

    for nombre in [*ADMINISTRACION, "obras:lista"]:
        assert f'href="{reverse(nombre)}"' in menu


def test_al_administrador_sin_roles_mis_obras_lo_lleva_a_la_lista_de_obras(client):
    crear_obra()
    client.force_login(crear_administrador())

    mis_obras = elemento(client.get(reverse("inicio")).text, "[data-mis-obras]")

    assert "No tienes rol en ninguna obra." in mis_obras
    assert f'href="{reverse("obras:lista")}"' in mis_obras
    assert "te da un rol" not in mis_obras


def test_al_residente_sin_roles_mis_obras_le_dice_que_pida_un_rol(client):
    crear_obra()
    client.force_login(crear_usuario("residente"))

    mis_obras = elemento(client.get(reverse("inicio")).text, "[data-mis-obras]")

    assert "No tienes obras asignadas." in mis_obras
    assert "El administrador te da un rol en cada obra en la que trabajas." in mis_obras
    assert "No tienes rol en ninguna obra." not in mis_obras
    assert f'href="{reverse("obras:lista")}"' not in mis_obras


def test_un_residente_ve_sus_obras_y_nada_de_administracion(client):
    arboleda = crear_obra()
    valle = crear_obra("Valle Alto")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    client.force_login(residente)

    texto = client.get(reverse("inicio")).text

    # En «Mis obras»: el menú también lleva a la única obra que tiene.
    mis_obras = elemento(texto, "[data-mis-obras]")
    assert f'href="{reverse("obras:obra", args=[arboleda.pk])}"' in mis_obras
    assert f'href="{reverse("obras:obra", args=[valle.pk])}"' not in texto
    for nombre in ADMINISTRACION:
        assert f'href="{reverse(nombre)}"' not in texto
