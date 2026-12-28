"""Editar los parámetros de la obra desde una pantalla que se abrió antes de que otro administrador
los cambiara: solo se guarda lo que cambió quien la envía (`cuentas.lo_mostrado`). Cada caso envía
el formulario tal como se pintó al abrir."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.models import Cambio
from obras import parametros
from obras.tests.utiles import crear_administrador, crear_obra
from tests.elementos import elemento, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

DATOS = "[data-datos-de-la-obra]"
CORTE = datetime.date(2026, 10, 1)


@pytest.fixture
def obra():
    return crear_obra("Arboleda", umbral_de_autorizacion=D("50000.00"), fecha_de_corte=CORTE)


@pytest.fixture
def beto():
    return crear_administrador("beto")


def _cambiar(quien, obra, **campos):
    datos = {
        "nombre": obra.nombre,
        "fecha_de_corte": obra.fecha_de_corte,
        "umbral_de_autorizacion": obra.umbral_de_autorizacion,
    }
    parametros.cambiar(quien, obra, **{**datos, **campos})


def test_corregir_el_nombre_no_regresa_el_umbral_ni_la_fecha_de_corte(client, obra, beto):
    ana = crear_administrador("ana")
    client.force_login(ana)
    url = reverse("obras:editar", args=[obra.pk])
    envio = envio_al_abrir(client, url, DATOS)
    otro_corte = datetime.date(2026, 9, 15)
    _cambiar(beto, obra, umbral_de_autorizacion=D("10000.00"), fecha_de_corte=otro_corte)

    respuesta = client.post(url, {**envio, "nombre": "Bosques Arboleda"})

    assert respuesta.status_code == 302
    obra.refresh_from_db()
    assert obra.nombre == "Bosques Arboleda"
    assert (obra.umbral_de_autorizacion, obra.fecha_de_corte) == (D("10000.00"), otro_corte)
    ultimo = Cambio.objects.first()
    assert (ultimo.quien, ultimo.descripcion) == (
        ana,
        "Cambió la obra «Arboleda»: nombre Arboleda → Bosques Arboleda.",
    )


def test_si_otro_cambio_el_umbral_que_ella_tambien_cambia_dice_el_de_ahora(client, obra, beto):
    client.force_login(crear_administrador("ana"))
    url = reverse("obras:editar", args=[obra.pk])
    envio = envio_al_abrir(client, url, DATOS)
    _cambiar(beto, obra, umbral_de_autorizacion=D("10000.00"))

    respuesta = client.post(
        url, {**envio, "nombre": "Bosques Arboleda", "umbral_de_autorizacion": "75000"}
    )

    assert respuesta.status_code == 200
    assert (
        texto(elemento(respuesta.text, "#id_umbral_de_autorizacion_error"))
        == "Cambió mientras capturabas: ahora dice $10,000.00. Vuelve a revisarlo."
    )
    obra.refresh_from_db()
    assert (obra.nombre, obra.umbral_de_autorizacion) == ("Arboleda", D("10000.00"))

    # Si lo reenvía, gana lo suyo.
    assert client.post(url, como_datos(lo_que_manda(respuesta.text, DATOS))).status_code == 302
    obra.refresh_from_db()
    assert (obra.nombre, obra.umbral_de_autorizacion) == ("Bosques Arboleda", D("75000.00"))
