"""El teléfono del usuario (spec #28, ticket #30): el administrador lo captura al darlo de alta o
al cambiarlo, y el cambio queda en el historial. Sale en la columna «Compras» del PDF de los pedidos
que el usuario crea y, si es el residente de la ficha de la obra, en su «Contacto en obra»
(`compras/tests/test_pdf_del_pedido_entregar_en_y_contacto.py`)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cuentas.models import Cambio
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

Usuario = get_user_model()


@pytest.fixture
def como_admin(client):
    client.force_login(Usuario.objects.create_user("admin", es_administrador=True))
    return client


def test_el_administrador_da_de_alta_a_karla_con_su_telefono(como_admin):
    pantalla = como_admin.get(reverse("cuentas:usuario_nuevo")).text
    assert 'name="telefono"' in elemento(pantalla, "[data-datos-del-usuario]")

    como_admin.post(
        reverse("cuentas:usuario_nuevo"),
        {
            "username": "kibarra",
            "first_name": "Karla",
            "last_name": "Ibarra Soto",
            "email": "",
            "telefono": "618 123 4567",
            "contrasena": "temporal-de-obra-31",
        },
    )

    assert Usuario.objects.get(username="kibarra").telefono == "618 123 4567"
    assert Cambio.objects.first().detalle["telefono"] == "618 123 4567"


def test_la_pantalla_del_usuario_trae_su_telefono_para_cambiarlo(como_admin):
    karla = Usuario.objects.create_user("kibarra", first_name="Karla", telefono="618 123 4567")

    pantalla = como_admin.get(reverse("cuentas:usuario", args=[karla.pk])).text

    formulario = elemento(pantalla, "[data-datos-del-usuario]")
    (telefono,) = re.findall(r'<input[^>]*name="telefono"[^>]*>', formulario)
    assert 'value="618 123 4567"' in telefono
    (nombre,) = re.findall(r'<input[^>]*name="first_name"[^>]*>', formulario)
    assert 'value="Karla"' in nombre  # control: el formulario trae los datos de Karla


def test_el_cambio_de_telefono_queda_en_el_historial(como_admin):
    karla = Usuario.objects.create_user("kibarra", first_name="Karla", telefono="618 123 4567")
    # Control: Daniel conserva el suyo.
    daniel = Usuario.objects.create_user("dreyes", first_name="Daniel", telefono="618 999 0000")

    como_admin.post(
        reverse("cuentas:usuario", args=[karla.pk]),
        {
            "first_name": "Karla",
            "last_name": "",
            "email": "",
            "telefono": "618 765 4321",
            "is_active": "on",
        },
    )

    karla.refresh_from_db()
    daniel.refresh_from_db()
    assert karla.telefono == "618 765 4321"
    assert daniel.telefono == "618 999 0000"
    cambio = Cambio.objects.first()
    assert cambio.usuario == karla
    assert cambio.detalle == {"telefono": ["618 123 4567", "618 765 4321"]}
