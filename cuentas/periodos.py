"""La semana de lunes a domingo y la quincena: los periodos de un día que son los mismos para todas
las obras. Viven en `cuentas` (la capa de abajo) para que Cobro, Pagos y Reportes usen los mismos.

    semana(dia) -> Periodo     # del lunes al domingo que contienen `dia`
    quincena(dia) -> Periodo   # del 1 al 15 del mes, o del 16 al último día del mes

    periodo.inicio / periodo.fin   # el primer y el último día, los dos dentro
    dia in periodo                 # ¿cae el día en el periodo?
    periodo.limites() -> (desde, hasta)  # las 0:00 del inicio y las del día siguiente al fin,
                                         # en la hora de la app (`TIME_ZONE`)

La semana de lunes a domingo no es la semana de la obra del programa, que cada obra empieza en el
día que elige (`programa.semanas`).
"""

import calendar
import datetime
from dataclasses import dataclass

from django.utils import timezone


@dataclass(frozen=True, order=True)
class Periodo:
    inicio: datetime.date
    fin: datetime.date

    def __contains__(self, dia: datetime.date) -> bool:
        return self.inicio <= dia <= self.fin

    def limites(self) -> tuple[datetime.datetime, datetime.datetime]:
        desde = datetime.datetime.combine(self.inicio, datetime.time())
        hasta = datetime.datetime.combine(self.fin + datetime.timedelta(days=1), datetime.time())
        return timezone.make_aware(desde), timezone.make_aware(hasta)


def semana(dia: datetime.date) -> Periodo:
    lunes = dia - datetime.timedelta(days=dia.weekday())
    return Periodo(lunes, lunes + datetime.timedelta(days=6))


def quincena(dia: datetime.date) -> Periodo:
    if dia.day <= 15:
        return Periodo(dia.replace(day=1), dia.replace(day=15))
    return Periodo(
        dia.replace(day=16), dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])
    )
