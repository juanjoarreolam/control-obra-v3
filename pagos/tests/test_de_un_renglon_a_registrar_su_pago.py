"""Desde un renglón de Pagos se llega a registrar su pago (#45): cualquier renglón de un pedido
lleva a la página de pagos del pedido, que propone el por pagar de todo el pedido; el de una
estimación o un anticipo, a la página de pagos de su contrato con ese documento elegido. La liga
sale solo en las obras donde el usuario registra pagos.

Los datos están en `pagos.tests.casos` (los pedidos) y en `pagos.tests.casos_de_contratos`
(C-1).
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from pagos.tests.casos import Casos
from pagos.tests.casos_de_contratos import AHORA, Base, Contratos
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_por_pagar")


@pytest.fixture
def pedidos(archivos_en_memoria):
    return Casos(archivos_en_memoria)


@pytest.fixture
def contratos(time_machine):
    time_machine.move_to(AHORA, tick=False)
    return Contratos(Base())


def _renglon(client, usuario, empieza: str) -> str:
    """El único renglón de Pagos cuyo texto empieza con `empieza`."""
    client.force_login(usuario)
    respuesta = client.get(URL)
    assert respuesta.status_code == 200
    (renglon,) = [
        r for r in elementos(respuesta.text, "[data-renglon]") if texto(r).startswith(empieza)
    ]
    return renglon


def _seguir(client, renglon: str) -> tuple[str, str]:
    """A dónde lleva la liga para registrar del renglón, y la página a la que llega."""
    liga = unescape(re.search(r'href="([^"]*)"', etiqueta(renglon, "[data-registrar-pago]"))[1])
    respuesta = client.get(liga)
    assert respuesta.status_code == 200
    return liga, respuesta.text


def _monto(html: str) -> str:
    registrar = elemento(html, "[data-registrar-pago]")
    hallado = re.search(r'value="([^"]*)"', elemento(registrar, "#id_monto"))
    return hallado[1] if hallado else ""


def _elegido(html: str) -> str:
    """El documento que la tabla de lo que se le debe marca como el que se paga."""
    (valor,) = [
        re.search(r'data-documento="([^"]*)"', renglon)[1]
        for renglon in elementos(elemento(html, "[data-que-se-le-debe]"), "[data-documento]")
        if 'aria-current="true"' in renglon.split(">", 1)[0]
    ]
    return valor


def _encabezado(html: str) -> str:
    """Lo que dice el encabezado del registro: qué se paga."""
    return texto(elemento(html, "#registrar"))


def test_desde_la_factura_f2_de_ca1_llega_a_los_pagos_de_ca1_con_5512_50(client, pedidos):
    renglon = _renglon(client, pedidos.contabilidad, "Factura F2")

    liga, html = _seguir(client, renglon)

    assert liga == reverse("compras:pagos_del_pedido", args=[pedidos.ca1.pk])
    assert _monto(html) == "5512.50"


def test_desde_lo_por_facturar_de_ca1_llega_a_lo_mismo(client, pedidos):
    renglon = _renglon(client, pedidos.contabilidad, "Por facturar CA-1")

    liga, html = _seguir(client, renglon)

    assert liga == reverse("compras:pagos_del_pedido", args=[pedidos.ca1.pk])
    assert _monto(html) == "5512.50"


def test_desde_la_estimacion_2_llega_a_los_pagos_de_c1_con_ella_elegida_y_4060(client, contratos):
    renglon = _renglon(client, contratos.contabilidad, "Estimación de subcontrato 2")

    liga, html = _seguir(client, renglon)

    assert liga.startswith(reverse("subcontratos:pagos", args=[contratos.c1.pk]) + "?")
    assert _elegido(html) == str(contratos.e2.pk)
    assert _encabezado(html) == "Registrar pago · Estimación 2"
    assert _monto(html) == "4060.00"


def test_desde_el_anticipo_a2_llega_a_los_pagos_de_c1_con_lo_que_falta_de_todo_el_anticipo(
    client, contratos
):
    renglon = _renglon(client, contratos.contabilidad, "Anticipo al contratista del 15 Oct 2026")

    liga, html = _seguir(client, renglon)

    assert liga.startswith(reverse("subcontratos:pagos", args=[contratos.c1.pk]) + "?")
    assert _elegido(html) == "anticipo"
    assert _encabezado(html) == "Registrar pago · Anticipo"
    assert _monto(html) == "9400.00"


def test_direccion_con_ver_pagos_no_tiene_la_liga_para_registrar_en_f2(client, pedidos):
    renglon = _renglon(client, pedidos.direccion, "Factura F2")

    assert "data-registrar-pago" not in renglon
    # Control: contabilidad sí la tiene en el mismo renglón.
    assert "data-registrar-pago" in _renglon(client, pedidos.contabilidad, "Factura F2")
