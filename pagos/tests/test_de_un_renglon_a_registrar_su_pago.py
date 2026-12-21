"""Desde un renglón de Pagos se llega a registrar su pago (#45): el de una factura o de lo por
facturar de un pedido lleva a «Registrar pago» de su empresa y su proveedor con ese documento
marcado y su saldo propuesto, ya no al por pagar de todo el pedido (spec #172, ticket #178); el de
una estimación o un anticipo, a la página de pagos de su contrato con ese documento elegido. La
liga sale solo en las obras donde el usuario registra pagos.

Los datos están en `tests.pagos_por_factura` (los comunes de la spec #172), en
`pagos.tests.casos` (los pedidos de antes) y en `pagos.tests.casos_de_contratos` (C-1).
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from pagos import registrar_pago
from pagos.tests.casos import Casos
from pagos.tests.casos_de_contratos import AHORA, Base, Contratos
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.pagos_por_factura import DatosComunes

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_por_pagar")


@pytest.fixture
def pedidos(archivos_en_memoria):
    return Casos(archivos_en_memoria)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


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


def _marcados(html: str) -> dict[str, str]:
    """Los documentos que «Registrar pago» trae marcados, por su clave, con el monto con que
    llega cada uno."""
    marcados = {}
    for renglon in elementos(html, "[data-documento]"):
        casilla = re.search(r'<input[^>]*name="documento"[^>]*>', renglon)[0]
        if " checked" in casilla:
            campo = re.search(r'<input[^>]*name="monto-[^"]*"[^>]*>', renglon)[0]
            hallado = re.search(r'value="([^"]*)"', campo)
            marcados[re.search(r'data-documento="([^"]*)"', renglon)[1]] = (
                unescape(hallado[1]) if hallado else ""
            )
    return marcados


def _encabezado(html: str) -> str:
    """Lo que dice el encabezado del registro: qué se paga."""
    return texto(elemento(html, "#registrar"))


def test_desde_f102_llega_a_registrar_pago_de_encinal_y_bajio_con_f102_marcada_y_4000(client, c):
    renglon = _renglon(client, c.rosa, "Factura F-102")

    liga, html = _seguir(client, renglon)

    assert liga.startswith(reverse("pagos:registrar_pago", args=[c.encinal.pk, c.bajio.pk]))
    assert liga == registrar_pago.direccion(c.encinal, c.bajio, c["F-102"])
    assert _marcados(html) == {registrar_pago.clave(c["F-102"]): "4000.00"}
    # F-101, del mismo pedido y con saldo, sale en la lista sin marcar.
    assert f'data-documento="{registrar_pago.clave(c["F-101"])}"' in html


def test_desde_lo_por_facturar_de_pe12_llega_con_pe12_marcado_y_2500(client, c):
    renglon = _renglon(client, c.rosa, "Por facturar PE-12")

    liga, html = _seguir(client, renglon)

    assert liga == registrar_pago.direccion(c.encinal, c.bajio, c["PE-12"])
    assert _marcados(html) == {registrar_pago.clave(c["PE-12"]): "2500.00"}


def test_cada_renglon_de_un_pedido_lleva_a_registrar_pago_con_solo_el_suyo(client, pedidos):
    """Ya no a la página de pagos del pedido con el por pagar de todo CA-1 ($5,512.50): F2 llega
    con su saldo, $2,032.50, y lo por facturar de CA-1 con el suyo, $3,480.00."""
    ca1 = pedidos.ca1
    de_f2 = _seguir(client, _renglon(client, pedidos.contabilidad, "Factura F2"))
    por_facturar = _seguir(client, _renglon(client, pedidos.contabilidad, "Por facturar CA-1"))

    assert de_f2[0] == registrar_pago.direccion(ca1.empresa, ca1.proveedor, pedidos.f2)
    assert _marcados(de_f2[1]) == {registrar_pago.clave(pedidos.f2): "2032.50"}
    assert por_facturar[0] == registrar_pago.direccion(ca1.empresa, ca1.proveedor, ca1)
    assert _marcados(por_facturar[1]) == {registrar_pago.clave(ca1): "3480.00"}
    assert reverse("compras:pagos_del_pedido", args=[ca1.pk]) not in (de_f2[0], por_facturar[0])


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
