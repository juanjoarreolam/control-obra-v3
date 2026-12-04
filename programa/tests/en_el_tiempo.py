"""Viajes en el tiempo para las pruebas del cumplimiento: una actividad de una semana congelada se
programó cuando aún era editable, y el avance se capturó en su día. Todo vuelve al martes
20/10/2026 (`conftest._martes`)."""

import datetime

from avance.tests.utiles import el_maistro
from programa import actividades
from programa.reglas import Cambio
from tests.fotos_de_avance import capturar_con_foto

HOY = datetime.date(2026, 10, 20)
DEL_19 = datetime.date(2026, 10, 19)  # la semana en curso (inicio en lunes)
DEL_12 = datetime.date(2026, 10, 12)  # la pasada


def el_dia(time_machine, dia: datetime.date) -> None:
    """Hoy es `dia` a las 9 h en México."""
    instante = datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC)
    time_machine.move_to(instante, tick=False)


def programada_antes(time_machine, quien, obra, partida, inicio, paso, *, lote="hoy"):
    """Programa la partida (en su lote de hoy o en `lote`) al `paso` en la semana que empieza en
    `inicio`, desde el martes anterior, cuando aún era editable."""
    lote = partida.lote if lote == "hoy" else lote
    el_dia(time_machine, inicio - datetime.timedelta(days=6))
    actividades.guardar(quien, obra, [Cambio(partida, lote, inicio, paso)])
    el_dia(time_machine, HOY)


def capturado_el(
    time_machine, archivos_en_memoria, dia: datetime.date, quien, obra, cargos, paso: int
) -> None:
    """Captura el avance de los cargos al `paso` con fecha `dia`, con foto."""
    el_dia(time_machine, dia)
    capturar_con_foto(archivos_en_memoria, quien, obra, cargos, paso, maistro=el_maistro(obra))
    el_dia(time_machine, HOY)
