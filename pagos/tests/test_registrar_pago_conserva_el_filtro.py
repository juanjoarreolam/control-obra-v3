"""Quien paga por obra o por empresa no vuelve a elegir el filtro después de cada pago: lo por
pagar lo lleva en la liga de cada renglón a «Registrar pago», la pantalla lo conserva, y con él
regresan la miga y el registro.

Los datos comunes están en `tests.pagos_por_factura`: Rosa registra pagos en Torre Arce y en Bosque
Sur, Beto en Torre Arce sin ver costos, y Encinal y Roble le deben a Materiales del Bajío. El reloj
se queda el 12 Dic 2026.
"""

import datetime
import re
from html import unescape

import pytest
from django.urls import reverse

from compras import empresas
from compras.models import Transferencia
from pagos import registrar_pago
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import como_datos, lo_que_manda
from tests.pagos_por_factura import DatosComunes

pytestmark = pytest.mark.django_db

PAGOS = reverse("pagos:lo_por_pagar")


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 12, 18, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


def _href(html: str, marca: str = "") -> str:
    abre = etiqueta(html, marca) if marca else html
    return unescape(re.search(r'href="([^"]*)"', abre)[1])


def _liga_del_renglon(client, url: str, empieza: str) -> str:
    """La liga a registrar su pago del renglón de lo por pagar que empieza con `empieza`."""
    html = client.get(url).text
    (renglon,) = [r for r in elementos(html, "[data-renglon]") if texto(r).startswith(empieza)]
    return _href(renglon, "[data-registrar-pago]")


def _miga(html: str) -> str:
    return _href(elemento(html, "[data-migas]"))


# La transferencia que paga F-102 completa.
F102 = {"referencia": "SPEI-881", "monto": "4000.00"}


def _registrar(client, liga: str, **datos):
    envio = como_datos(lo_que_manda(client.get(liga).text, "[data-registrar-pago]"))
    return client.post(liga.partition("?")[0], envio | F102 | datos)


@pytest.mark.parametrize("con", ["obra", "empresa", "las-dos"])
def test_registrar_un_pago_regresa_a_lo_por_pagar_con_el_filtro_de_donde_se_vino(client, c, con):
    client.force_login(c.rosa)
    torre_arce, encinal = f"obra={c['PE-10'].obra_id}", f"empresa={c.encinal.pk}"
    filtro = {"obra": torre_arce, "empresa": encinal, "las-dos": f"{encinal}&{torre_arce}"}[con]
    filtrado = f"{PAGOS}?{filtro}"

    liga = _liga_del_renglon(client, filtrado, "Factura F-102")

    # Lleva el mismo documento marcado, y el filtro.
    assert liga == f"{registrar_pago.direccion(c.encinal, c.bajio, c['F-102'])}&{filtro}"
    assert _miga(client.get(liga).text) == filtrado
    respuesta = _registrar(client, liga)
    assert Transferencia.objects.get().referencia == "SPEI-881"
    assert respuesta["Location"] == filtrado


def test_sin_filtro_la_liga_la_miga_y_el_registro_van_a_lo_por_pagar_de_todo(client, c):
    client.force_login(c.rosa)

    liga = _liga_del_renglon(client, PAGOS, "Factura F-102")

    assert liga == registrar_pago.direccion(c.encinal, c.bajio, c["F-102"])
    assert _miga(client.get(liga).text) == PAGOS
    assert _registrar(client, liga)["Location"] == PAGOS


def test_un_rechazo_y_un_segundo_envio_conservan_el_filtro(client, c):
    client.force_login(c.rosa)
    filtrado = f"{PAGOS}?obra={c['PE-10'].obra_id}"
    liga = _liga_del_renglon(client, filtrado, "Factura F-102")
    envio = como_datos(lo_que_manda(client.get(liga).text, "[data-registrar-pago]"))
    pantalla = liga.partition("?")[0]

    # Sin referencia se rechaza: la pantalla vuelve con la misma miga y el mismo filtro.
    rechazo = client.post(pantalla, envio | F102 | {"referencia": ""})
    assert rechazo.status_code == 200
    assert _miga(rechazo.text) == filtrado
    envio = como_datos(lo_que_manda(rechazo.text, "[data-registrar-pago]"))

    primero = client.post(pantalla, envio | F102)
    segundo = client.post(pantalla, envio | F102)

    assert Transferencia.objects.count() == 1
    assert primero["Location"] == segundo["Location"] == filtrado


@pytest.mark.parametrize(
    "filtro", ["obra=999999", "empresa=x", "obra=&empresa=999999", "empresa=sin"]
)
def test_un_filtro_que_no_se_le_ofrece_se_deja_fuera(client, c, filtro):
    client.force_login(c.rosa)
    liga = f"{registrar_pago.direccion(c.encinal, c.bajio, c['F-102'])}&{filtro}"

    assert _miga(client.get(liga).text) == PAGOS
    assert _registrar(client, liga)["Location"] == PAGOS


@pytest.mark.parametrize("cual", ["obra", "empresa"])
def test_el_filtro_de_una_obra_o_una_empresa_que_no_ve_se_deja_fuera(client, c, cual):
    """Lupe registra pagos solo en Torre Arce: Bosque Sur existe y Constructora Fresno le debe a
    un proveedor ahí, pero lo por pagar no se las ofrece."""
    fresno = empresas.dar_de_alta(c.admin, "Constructora Fresno", clave="CF", rfc="CFR010101AB1")
    c._pedido(c.g_bosque, fresno, c.bajio, 1, "1160.00")
    filtro = {"obra": f"obra={c.bosque_sur.pk}", "empresa": f"empresa={fresno.pk}"}[cual]
    liga = f"{registrar_pago.direccion(c.encinal, c.bajio, c['F-102'])}&{filtro}"

    client.force_login(c.rosa)  # control: a ella, que las ve, la regresa con el filtro
    assert _miga(client.get(liga).text) == f"{PAGOS}?{filtro}"

    client.force_login(c.lupe)
    assert _miga(client.get(liga).text) == PAGOS
    assert _registrar(client, liga)["Location"] == PAGOS


def test_a_quien_no_abre_pagos_lo_regresa_a_la_misma_pantalla(client, c):
    """Beto registra pagos sin ver costos: el filtro de una pantalla que no abre no cambia a dónde
    regresa."""
    client.force_login(c.beto)
    liga = registrar_pago.direccion(c.encinal, c.bajio, c["F-101"])
    clave = registrar_pago.clave(c["F-101"])

    respuesta = _registrar(
        client,
        f"{liga}&obra={c['PE-10'].obra_id}",
        monto="6000.00",
        **{f"monto-{clave}": "6000.00"},
    )

    assert Transferencia.objects.exists()
    assert respuesta["Location"] == liga.partition("?")[0]
