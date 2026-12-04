"""La semana de la obra: el único lugar con la aritmética de semanas del programa.

    de(obra, fecha) -> Semana              # la semana de la obra en la que cae `fecha`
    en_curso(obra, hoy=None) -> Semana     # la de hoy: congelada desde su día de inicio
    visibles(obra, hoy=None) -> [Semana]   # la en curso y las 4 siguientes
    editables(obra, hoy=None) -> [Semana]  # las 4 siguientes a la en curso

    semana.inicio / semana.fin             # el día de inicio y el anterior al de la siguiente
    semana.congelada(hoy=None) -> bool     # ¿ya empezó? (inicio ≤ hoy)
    semana.siguiente(n=1) / anterior(n=1)  # la que está n semanas después o antes
    fecha in semana                        # ¿cae la fecha en la semana?

Cada obra elige en su ficha el día de inicio (`Obra.inicio_de_semana`, lunes por omisión; ADR
0008, enmienda). El cumplimiento de una semana queda fijo al terminar su `fin`, sin día
definitivo (ADR 0013, enmienda del 2026-10-24). Una actividad programada se guarda con la fecha
de inicio de su semana; `de(obra, fecha)` la vuelve `Semana`. «Hoy» es el día en la zona horaria
de la app (`TIME_ZONE`); las funciones aceptan `hoy` para fijarlo. Qué impide cambiar el día de
inicio está en `obras.ficha`.
"""

import datetime
from dataclasses import dataclass

from django.utils import timezone

from obras.models import Obra

SEMANAS_EDITABLES = 4

_UNA_SEMANA = datetime.timedelta(days=7)


@dataclass(frozen=True, order=True)
class Semana:
    """Una semana de una obra. Se obtiene con `de`, `en_curso`, `visibles` o `editables`."""

    inicio: datetime.date

    @property
    def fin(self) -> datetime.date:
        return self.inicio + datetime.timedelta(days=6)

    def congelada(self, hoy: datetime.date | None = None) -> bool:
        return self.inicio <= (hoy or timezone.localdate())

    def siguiente(self, n: int = 1) -> "Semana":
        return Semana(self.inicio + n * _UNA_SEMANA)

    def anterior(self, n: int = 1) -> "Semana":
        return self.siguiente(-n)

    def __contains__(self, fecha: datetime.date) -> bool:
        return self.inicio <= fecha <= self.fin


def de(obra: Obra, fecha: datetime.date) -> Semana:
    """La semana de la obra en la que cae `fecha`."""
    desde_el_inicio = (fecha.weekday() - obra.inicio_de_semana) % 7
    return Semana(fecha - datetime.timedelta(days=desde_el_inicio))


def en_curso(obra: Obra, hoy: datetime.date | None = None) -> Semana:
    return de(obra, hoy or timezone.localdate())


def visibles(obra: Obra, hoy: datetime.date | None = None) -> list[Semana]:
    """La semana en curso y las 4 siguientes, en orden."""
    actual = en_curso(obra, hoy)
    return [actual.siguiente(n) for n in range(SEMANAS_EDITABLES + 1)]


def editables(obra: Obra, hoy: datetime.date | None = None) -> list[Semana]:
    """Las 4 semanas siguientes a la en curso: las únicas que se programan."""
    return visibles(obra, hoy)[1:]
