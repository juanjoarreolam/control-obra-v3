"""La página de pagos de un contrato con contratista elige el documento que dice la dirección
(`?documento=`: una estimación o el anticipo) y propone su saldo con IVA (#45): lo marca en la
tabla de lo que se le debe y lo nombra el encabezado del registro. Elegir otro con su liga «Pagar»
vuelve a pintar el formulario con su propuesta. Sin documento en la dirección, o con uno que no se
paga, elige el primero con saldo. Con saldo cero o a favor, y a quien no ve costos, el monto va
vacío.

Los datos están en `pagos.tests.casos_de_contratos`: C-1 debe $5,120.00 de su estimación 1,
$4,060.00 de la 2 y $9,400.00 de su anticipo.
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos.tests.casos_de_contratos import AHORA, Base, Contratos
from subcontratos.models import PagoDelContrato
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

ANTICIPO = "anticipo"


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(AHORA, tick=False)


@pytest.fixture
def c(reloj):
    return Contratos(Base())


def _abrir(client, usuario, contrato, documento=None) -> str:
    client.force_login(usuario)
    consulta = {} if documento is None else {"documento": documento}
    respuesta = client.get(reverse("subcontratos:pagos", args=[contrato.pk]), consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _registrar(html: str) -> str:
    return elemento(html, "[data-registrar-pago]")


def _monto(html: str) -> str:
    """El valor con que llega el campo del monto; vacío si no trae."""
    hallado = re.search(r'value="([^"]*)"', elemento(_registrar(html), "#id_monto"))
    return hallado[1] if hallado else ""


def _renglones(html: str) -> list[str]:
    return elementos(elemento(html, "[data-que-se-le-debe]"), "[data-documento]")


def _elegido(html: str) -> str:
    """El documento que la tabla de lo que se le debe marca como el que se paga."""
    (valor,) = [
        re.search(r'data-documento="([^"]*)"', renglon)[1]
        for renglon in _renglones(html)
        if 'aria-current="true"' in renglon.split(">", 1)[0]
    ]
    return valor


def _encabezado(html: str) -> str:
    """Lo que dice el encabezado del registro: qué se paga."""
    return texto(elemento(html, "#registrar"))


def _liga_para_pagar(html: str, documento) -> str:
    """A dónde lleva la liga «Pagar» del renglón de `documento`."""
    (renglon,) = [r for r in _renglones(html) if f'data-documento="{documento}"' in r]
    return unescape(re.search(r'href="([^"]*)"', elemento(renglon, "[data-pagar]"))[1])


def _se_paga(html: str) -> str:
    """El documento que el registro paga: el que lleva escondido el formulario."""
    return re.search(r'value="([^"]*)"', elemento(_registrar(html), "#id_documento"))[1]


def test_con_la_estimacion_2_en_la_direccion_la_elige_y_propone_4060(client, c):
    html = _abrir(client, c.contabilidad, c.c1, c.e2.pk)

    assert _elegido(html) == str(c.e2.pk)
    assert _encabezado(html) == "Registrar pago · Estimación 2"
    assert _se_paga(html) == str(c.e2.pk)
    assert _monto(html) == "4060.00"


def test_con_el_anticipo_en_la_direccion_propone_9400(client, c):
    html = _abrir(client, c.contabilidad, c.c1, ANTICIPO)

    assert _elegido(html) == ANTICIPO
    assert _encabezado(html) == "Registrar pago · Anticipo"
    assert _se_paga(html) == ANTICIPO
    assert _monto(html) == "9400.00"


def test_con_el_iva_en_8_y_un_pago_de_5800_a_16_el_anticipo_propone_10800(client, reloj):
    c = Contratos(Base(), pago_del_anticipo="5800.00")
    c.cambiar_el_iva(c.c1, "8")

    html = _abrir(client, c.contabilidad, c.c1, ANTICIPO)

    assert _elegido(html) == ANTICIPO
    assert _monto(html) == "10800.00"


def test_pagar_la_estimacion_1_vuelve_a_pintar_el_formulario_con_5120(client, c):
    html = _abrir(client, c.contabilidad, c.c1, c.e2.pk)
    liga = _liga_para_pagar(html, c.e1.pk)
    assert liga == f"?documento={c.e1.pk}#registrar"

    respuesta = client.get(reverse("subcontratos:pagos", args=[c.c1.pk]) + liga)
    assert respuesta.status_code == 200
    html = respuesta.text

    assert _elegido(html) == str(c.e1.pk)
    assert _encabezado(html) == "Registrar pago · Estimación 1"
    assert _se_paga(html) == str(c.e1.pk)
    assert _monto(html) == "5120.00"


def test_sin_documento_en_la_direccion_elige_el_primero_con_saldo_y_propone_su_saldo(client, c):
    html = _abrir(client, c.contabilidad, c.c1)

    assert _elegido(html) == ANTICIPO
    assert _monto(html) == "9400.00"


def test_con_un_documento_que_no_se_paga_en_la_direccion_elige_el_primero_con_saldo(client, c):
    """La estimación 3 está por autorizar; la 1 de D-1 es de otro contrato."""
    for ajeno in (c.e3.pk, c.d1_e1.pk, "otro"):
        html = _abrir(client, c.contabilidad, c.c1, ajeno)

        assert _elegido(html) == ANTICIPO
        assert _monto(html) == "9400.00"


def test_con_una_estimacion_pagada_completa_la_elige_con_el_monto_vacio(client, c):
    c.pagar(c.e2, "4060")

    html = _abrir(client, c.contabilidad, c.c1, c.e2.pk)

    assert _elegido(html) == str(c.e2.pk)
    assert _se_paga(html) == str(c.e2.pk)
    assert _monto(html) == ""


def test_con_el_anticipo_a_favor_lo_elige_con_el_monto_vacio(client, reloj):
    c = Contratos(Base(), pago_del_anticipo="17400.00")
    c.quitar(c.a2)

    html = _abrir(client, c.contabilidad, c.c1, ANTICIPO)

    assert _elegido(html) == ANTICIPO
    assert _monto(html) == ""


def test_registrar_desde_la_estimacion_2_le_paga_a_la_estimacion_2(client, c):
    client.force_login(c.contabilidad)
    url = reverse("subcontratos:pagos", args=[c.c1.pk])

    desde_pagar = f"{url}?documento={c.e2.pk}"
    pago = {"fecha": ["2026-11-04"], "monto": ["4060.00"], "referencia": ["SPEI 2"]}
    envio = envio_al_abrir(client, desde_pagar) | pago
    assert envio["documento"] == [str(c.e2.pk)]

    respuesta = client.post(desde_pagar, envio)

    assert respuesta.status_code == 302
    assert PagoDelContrato.objects.get(estimacion=c.e2).monto == 4060


def test_a_quien_registra_sin_ver_costos_no_se_le_propone_monto(client, c):
    sin_costos = con_rol(
        c.admin, crear_usuario("registra-sin-costos"), c.arboleda, Accion.REGISTRAR_PAGOS
    )

    html = _abrir(client, sin_costos, c.c1, c.e2.pk)

    assert _elegido(html) == str(c.e2.pk)
    assert _monto(html) == ""
    # Control: a contabilidad sí.
    assert _monto(_abrir(client, c.contabilidad, c.c1, c.e2.pk)) == "4060.00"
