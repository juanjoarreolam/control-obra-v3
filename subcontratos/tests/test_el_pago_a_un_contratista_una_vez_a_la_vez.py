"""Dos envíos a la vez del formulario de los pagos de un contrato (spec #61, ticket #70; ADR 0010
y 0032). El primero se detiene dentro de su operación, ya con el contrato bloqueado y su token
apartado (justo después de leer el saldo del documento); el segundo, en otro hilo con su propia
conexión y su propio cliente, espera el candado del contrato, encuentra el token del primero y ve
el mensaje, no el rechazo del saldo.

El C-1 es de 100 000 con anticipo de 30 000 y retención de 5 %; su Estimación 1 tiene $7,620.00 de
líquido. Los pagos llevan fecha del 15 de octubre de 2026, el día en que se queda el reloj, y
referencia «SPEI 123».
"""

import datetime
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from obras.tests.utiles import asignar, crear_usuario
from subcontratos import contratos, pagos
from subcontratos.tests.utiles import (
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests import hilos
from tests.elementos import mensajes_con_su_nivel
from tests.envio import envio_al_abrir
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def c1(obra, control, direccion, muros, time_machine):
    _hoy(time_machine, 6)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("60000"), 1)
    contratos.editar(elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5)))
    return autorizado(elegido, control, direccion)


@pytest.fixture
def estimacion_1(obra, control, residente, direccion, muros, c1, time_machine, archivos_en_memoria):
    _hoy(time_machine, 8)
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(muros["Muro PB"], 1), 25)
    _hoy(time_machine, 9)
    estimacion = estimacion_autorizada(c1, control, direccion)
    _hoy(time_machine, 15)
    assert pagos.saldo_por_pagar(c1, estimacion) == D("7620.00")
    return estimacion


@pytest.fixture
def clientes(obra) -> list[Client]:
    """Dos clientes de contabilidad, cada uno con su sesión."""
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", obra)
    juntos = [Client(), Client()]
    for cliente in juntos:
        cliente.force_login(contabilidad)
    return juntos


def test_el_mismo_formulario_desde_dos_clientes_a_la_vez_registra_un_solo_pago(
    monkeypatch, c1, estimacion_1, clientes
):
    url = reverse("subcontratos:pagos", args=[c1.pk])
    desde_pagar = f"{url}?documento={estimacion_1.pk}"
    envio = envio_al_abrir(clientes[0], desde_pagar) | {
        "fecha": ["2026-10-15"],
        "monto": ["7620.00"],
        "referencia": ["SPEI 123"],
    }
    detenido = hilos.detener(monkeypatch, pagos, "saldo_por_pagar")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(desde_pagar, envio),
        lambda: clientes[1].post(desde_pagar, envio),
    )

    for respuesta in (primero.resultado(), segundo.resultado()):
        assert respuesta.status_code == 302
        assert respuesta["Location"] == url
    assert [(p.concepto, p.monto) for p in pagos.de(c1)] == [("Estimación 1", D("7620.00"))]
    pantalla = clientes[1].get(url).content.decode()
    assert mensajes_con_su_nivel(pantalla) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "rebasa el saldo por pagar" not in pantalla
