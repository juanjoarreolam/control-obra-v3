"""El texto que el navegador manda en los contratos con contratistas (`cuentas.enviados.texto`): el
motivo de un rechazo y la descripción de un cambio se guardan sin el carácter nulo."""

import pytest
from django.urls import reverse

from subcontratos.models import CambioAlContrato, EstadoDeCambio, EstadoDeContrato
from subcontratos.tests.utiles import autorizado, capturado

pytestmark = pytest.mark.django_db


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def test_el_motivo_con_que_se_rechaza_un_contrato(client, obra, control, direccion, muros):
    c1 = capturado(obra, control, muros["Muro PB"], envia=control)
    client.force_login(direccion)

    client.post(_url("rechazar", c1.pk), {"motivo": "Falta\0 el anticipo"})

    c1.refresh_from_db()
    assert (c1.estado, c1.motivo_del_rechazo) == (EstadoDeContrato.BORRADOR, "Falta el anticipo")


def test_la_descripcion_de_un_cambio_y_el_motivo_con_que_se_rechaza(
    client, obra, control, direccion, muros
):
    c1 = autorizado(capturado(obra, control, muros["Muro PB"]), control, direccion)
    client.force_login(control)
    client.post(
        _url("anticipos", c1.pk),
        {"monto": "1500", "fecha": "2026-10-19", "descripcion": "Para\0 material"},
    )
    cambio = CambioAlContrato.objects.get()
    assert cambio.descripcion == "Para material"

    client.force_login(direccion)
    client.post(_url("rechazar_cambio", cambio.pk), {"motivo": "No\0 procede"})

    cambio.refresh_from_db()
    assert (cambio.estado, cambio.motivo) == (EstadoDeCambio.RECHAZADO, "No procede")
