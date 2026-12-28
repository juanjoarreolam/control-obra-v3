"""Corregir un gasto indirecto desde una pantalla que se abrió antes de que otra persona lo
corrigiera: solo se guarda lo que cambió quien la envía (`cuentas.lo_mostrado`). Cada caso envía el
formulario tal como se pintó al abrir.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: C1 y C2 registran pagos en
Arboleda, y la renta de la oficina es del 5 oct por $1,200.00."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar
from pagos import gastos_indirectos
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, Gastos, dia
from tests.elementos import elemento, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

CORREGIR = "[data-corregir-gasto]"
ETAPA_2 = "Renta de la oficina, etapa 2"


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _como_quedo(gasto) -> tuple:
    gasto.refresh_from_db()
    return gasto.concepto, gasto.fecha, gasto.monto, gasto.obra


def _abre_c1(client, c) -> tuple[str, dict]:
    client.force_login(c.c1)
    url = reverse("pagos:gasto_indirecto", args=[c.renta.pk])
    return url, envio_al_abrir(client, url, CORREGIR)


def test_corregir_el_concepto_no_regresa_el_monto_la_fecha_ni_la_obra(client, c):
    asignar(c.c2, "contabilidad", c.cumbres)
    url, envio = _abre_c1(client, c)
    gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 6), D("100000.00"), obra=c.cumbres)

    assert client.post(url, {**envio, "concepto": ETAPA_2}).status_code == 302

    assert _como_quedo(c.renta) == (ETAPA_2, dia(10, 6), D("100000.00"), c.cumbres)
    assert c.renta.capturado_por == c.c1


def test_si_otro_corrigio_el_mismo_monto_no_se_guarda_nada_y_dice_el_de_ahora(client, c):
    url, envio = _abre_c1(client, c)
    gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("100000.00"))

    respuesta = client.post(url, {**envio, "concepto": ETAPA_2, "monto": "1300.00"})

    assert respuesta.status_code == 200
    assert (
        texto(elemento(respuesta.text, "#id_monto_error"))
        == "Cambió mientras capturabas: ahora dice $100,000.00. Vuelve a revisarlo."
    )
    assert _como_quedo(c.renta) == (RENTA, dia(10, 5), D("100000.00"), c.arboleda)
    assert c.renta.capturado_por == c.c2

    # Si lo reenvía, gana lo suyo.
    assert client.post(url, como_datos(lo_que_manda(respuesta.text, CORREGIR))).status_code == 302
    assert _como_quedo(c.renta) == (ETAPA_2, dia(10, 5), D("1300.00"), c.arboleda)


def test_guardar_sin_tocar_nada_no_anota_quien_lo_corrigio(client, c):
    url, envio = _abre_c1(client, c)
    gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00"))

    assert client.post(url, envio).status_code == 302

    assert _como_quedo(c.renta) == (RENTA, dia(10, 5), D("1300.00"), c.arboleda)
    assert c.renta.capturado_por == c.c2
