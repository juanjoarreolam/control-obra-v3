"""Cómo se escriben las fechas en nombres, mensajes y el historial de cambios. Vive en `cuentas`
(la capa de abajo) para que lo usen todas las apps.

    fecha(valor) -> str          # 2026-10-16 05:30 UTC → «15/10/2026»
    fecha_y_hora(valor) -> str   # 2026-10-16 05:30 UTC → «15/10/2026 23:30»

Un momento (datetime) se pasa primero a la hora de la obra (`TIME_ZONE`, America/Mexico_City):
se guarda en UTC y, de noche, en UTC ya es el día siguiente. Una fecha sola (date) se escribe tal
cual. Vacío si no hay valor. Las plantillas no lo necesitan: `|date` ya usa la hora local.
"""

import datetime

from django.utils import timezone


def fecha(valor: datetime.date | None) -> str:
    return _escrita(valor, "%d/%m/%Y")


def fecha_y_hora(valor: datetime.datetime | None) -> str:
    return _escrita(valor, "%d/%m/%Y %H:%M")


def _escrita(valor, formato: str) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime.datetime) and timezone.is_aware(valor):
        valor = timezone.localtime(valor)
    return valor.strftime(formato)
