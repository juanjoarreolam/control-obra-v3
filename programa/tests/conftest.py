"""Lo común de las pruebas del programa: hoy es el martes 20 de octubre de 2026."""

import datetime

import pytest


@pytest.fixture(autouse=True)
def _martes(time_machine):
    """Hoy es el martes 20/10/2026 (9 h en México): en una obra que empieza la semana en lunes,
    la en curso es la del 19/10 y las editables, las del 26/10 al 16/11. Fijo también para el
    avance, que se captura con la fecha de hoy."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
