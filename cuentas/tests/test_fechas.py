"""Las fechas de nombres, mensajes y el historial se escriben en la hora de la obra
(America/Mexico_City), no en UTC: de noche, en UTC ya es el día siguiente."""

from datetime import UTC, date, datetime

import pytest

from cuentas import fechas
from cuentas.models import IntentoFallido

# 23:30 del 15 de octubre en la Ciudad de México: en UTC ya es el 16.
ANTES_DE_MEDIANOCHE = datetime(2026, 10, 16, 5, 30, tzinfo=UTC)


def test_un_momento_se_escribe_con_la_fecha_y_la_hora_de_la_ciudad_de_mexico():
    assert fechas.fecha(ANTES_DE_MEDIANOCHE) == "15/10/2026"
    assert fechas.fecha_y_hora(ANTES_DE_MEDIANOCHE) == "15/10/2026 23:30"


def test_una_fecha_sola_se_escribe_tal_cual_y_sin_fecha_no_se_escribe_nada():
    assert fechas.fecha(date(2026, 10, 16)) == "16/10/2026"
    assert fechas.fecha(None) == ""


@pytest.mark.django_db
def test_un_intento_fallido_antes_de_la_medianoche_lleva_la_hora_local(time_machine):
    time_machine.move_to(ANTES_DE_MEDIANOCHE, tick=False)

    intento = IntentoFallido.objects.create(usuario="residente", ip="10.0.0.1")

    assert str(intento) == "residente desde 10.0.0.1 el 15/10/2026 23:30"
