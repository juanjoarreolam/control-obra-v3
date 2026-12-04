"""El periodo propuesto de la estimación de un destajo (#227) es la última semana de la obra
terminada: `programa` se la da a `subcontratos` al arrancar (`subcontratos` no conoce el
programa)."""

import datetime

import pytest

from obras.models import DiaDeLaSemana
from obras.tests.utiles import crear_obra, crear_usuario
from subcontratos import estimaciones
from subcontratos.tests.utiles import contrato

pytestmark = pytest.mark.django_db


def test_el_destajo_propone_la_ultima_semana_de_la_obra_terminada():
    # Hoy es martes 20/10/2026: con semanas de lunes a domingo, la terminada es del 12 al 18.
    control = crear_usuario("control")
    destajo = contrato(crear_obra(), control, tipo="destajo")
    assert estimaciones.periodo_propuesto(destajo) == (
        datetime.date(2026, 10, 12),
        datetime.date(2026, 10, 18),
    )

    # Con semanas de miércoles a martes, hoy martes la en curso empezó el 14: la terminada es
    # del 7 al 13.
    otra = crear_obra("Alameda", inicio_de_semana=DiaDeLaSemana.MIERCOLES)
    assert estimaciones.periodo_propuesto(contrato(otra, control, tipo="destajo")) == (
        datetime.date(2026, 10, 7),
        datetime.date(2026, 10, 13),
    )


def test_el_subcontrato_no_pregunta_por_la_semana():
    subcontrato = contrato(crear_obra(), crear_usuario("control"))
    hoy = datetime.date(2026, 10, 20)
    assert estimaciones.periodo_propuesto(subcontrato) == (hoy, hoy)
