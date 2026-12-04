"""Mover el reloj de una prueba a una hora de la obra: la de la zona de la app
(`settings.TIME_ZONE`), no la de UTC. Una prueba que mira el día de hoy cerca de medianoche
distingue así la fecha de la obra de la de UTC."""

import datetime
from zoneinfo import ZoneInfo

from django.conf import settings


def a_las(time_machine, dia: datetime.date, hora: int = 10, minuto: int = 0) -> None:
    """Hoy es `dia` a `hora`:`minuto` en la obra; por omisión, a media mañana."""
    instante = datetime.datetime.combine(
        dia, datetime.time(hora, minuto), tzinfo=ZoneInfo(settings.TIME_ZONE)
    )
    time_machine.move_to(instante, tick=False)
