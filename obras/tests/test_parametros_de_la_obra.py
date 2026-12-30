"""Cambiar los parámetros de control de la obra (nombre, fecha de corte y umbral de autorización)
deja su renglón en el historial, con el antes y el después; el umbral va de 0 en adelante."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.models import Cambio
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

CORTE = datetime.date(2026, 10, 1)


@pytest.fixture
def admin(client):
    admin = crear_administrador()
    client.force_login(admin)
    return admin


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda", fecha_de_corte=CORTE, umbral_de_autorizacion=D("50000"))


def _editar(client, obra, **cambios):
    datos = {
        "nombre": "Bosques Arboleda",
        "fecha_de_corte": "2026-10-01",
        "umbral_de_autorizacion": "50000",
    }
    return client.post(reverse("obras:editar", args=[obra.pk]), datos | cambios)


def test_cambiar_el_umbral_queda_en_el_historial_con_sus_cifras_en_el_detalle(
    client, admin, arboleda
):
    respuesta = _editar(client, arboleda, umbral_de_autorizacion="98765432.10")

    assert respuesta.status_code == 302
    cambio = Cambio.objects.get()
    assert (cambio.quien, cambio.descripcion) == (
        admin,
        "Cambió la obra «Bosques Arboleda»: umbral de autorización.",
    )
    assert cambio.detalle == {
        "obra": arboleda.pk,
        "antes": {"umbral_de_autorizacion": "50000"},
        "despues": {"umbral_de_autorizacion": "98765432.1"},
        "montos": {
            "umbral_de_autorizacion": {"nombre": "umbral de autorización", "en_pesos": True}
        },
    }
    renglon = elemento(
        client.get(reverse("cuentas:historial")).text, f'[data-cambio="{cambio.pk}"]'
    )
    assert "umbral de autorización" in renglon
    # Sin rol no ve costos en la obra: la frase, sin las cifras (`test_historial_con_cifras.py`).
    assert "98765432" not in renglon and "98,765,432" not in renglon


def test_cambiar_el_nombre_y_la_fecha_de_corte_dice_los_dos_valores(client, admin, arboleda):
    _editar(client, arboleda, nombre="Arboleda II", fecha_de_corte="2026-09-15")

    # El de su almacén, que la sigue, es otro renglón.
    (de_la_obra,) = Cambio.objects.exclude(descripcion__startswith="Cambió el almacén")
    assert de_la_obra.descripcion == (
        "Cambió la obra «Bosques Arboleda»: nombre Bosques Arboleda → Arboleda II; "
        "fecha de corte 01/10/2026 → 15/09/2026."
    )
    arboleda.refresh_from_db()
    assert (arboleda.nombre, arboleda.fecha_de_corte) == ("Arboleda II", datetime.date(2026, 9, 15))


def test_guardar_sin_cambiar_nada_no_deja_renglon(client, admin, arboleda):
    assert _editar(client, arboleda, umbral_de_autorizacion="50000.00").status_code == 302
    assert not Cambio.objects.exists()

    _editar(client, arboleda, umbral_de_autorizacion="50000.01")  # control: un centavo sí
    assert Cambio.objects.count() == 1


def test_el_umbral_puede_ser_cero_y_no_menos(client, admin, arboleda):
    respuesta = _editar(client, arboleda, umbral_de_autorizacion="-0.01")

    assert respuesta.status_code == 200
    assert "0" in elemento(respuesta.text, "#id_umbral_de_autorizacion_error")
    arboleda.refresh_from_db()
    assert arboleda.umbral_de_autorizacion == D("50000")
    assert not Cambio.objects.exists()

    assert _editar(client, arboleda, umbral_de_autorizacion="0").status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.umbral_de_autorizacion == 0


def test_una_obra_nueva_tampoco_lleva_un_umbral_negativo(client, admin):
    datos = {"nombre": "Nueva", "fecha_de_corte": "2026-10-01", "umbral_de_autorizacion": "-1"}
    url = reverse("obras:nueva")

    assert client.post(url, datos).status_code == 200
    assert not Obra.objects.exists()

    assert client.post(url, datos | {"umbral_de_autorizacion": "1"}).status_code == 302
    assert Obra.objects.get().umbral_de_autorizacion == 1
