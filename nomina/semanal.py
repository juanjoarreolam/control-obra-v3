"""La nómina semanal de una obra: consultarla y guardarla en masa (ADR 0015).

    de_la_semana(obra, semana) -> [RenglonDeLaNomina]   # un renglón por maistro, por nombre
    guardar(quien, obra, semana, {maistro: monto | None}, *, hoy=None) -> Guardado
    con_nominas(obra) -> bool                 # ¿ya tiene alguna? (fija los días de su semana)
    por_semana(obra, hasta) -> {Semana: monto}   # lo pagado de cada semana hasta `hasta`

`semana` es una `programa.semanas.Semana` de la obra. Un renglón es de cada maistro activo en
la obra, más los que tienen monto esa semana aunque ya no estén (dados de baja o fuera de la
obra): así lo pagado no se pierde de vista. `RenglonDeLaNomina.nomina` es None si no hay
monto capturado; `RenglonDeLaNomina.en_la_obra`, si el maistro sigue activo en la obra.

`guardar` es todo o nada (`NominaRechazada` con todos los porqués): solo semanas pasadas o la en
curso; ningún monto negativo; un renglón nuevo solo de un maistro activo en la obra (el que ya
tiene monto se corrige o se borra aunque el maistro ya no esté). Un monto vacío (None) borra el
renglón; uno igual al guardado no cuenta como cambio y conserva quién y cuándo lo capturó.

Sin estados, sin autorización y sin candado (ADR 0010): basta la restricción de una por obra,
maistro y semana. Sin pendientes, avisos ni historial de cambios. Quién captura lo decide la
vista (`nomina.capturar`).
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from cuentas.fechas import fecha
from nomina.models import NominaSemanal
from obras import maistros as catalogo
from obras.models import Maistro, Obra
from programa import semanas
from programa.semanas import Semana


class NominaRechazada(Exception):
    """No se guarda la nómina; el mensaje es para quien la capturó."""

    def __init__(self, porques: list[str]):
        super().__init__(" ".join(porques))
        self.porques = porques


@dataclass(frozen=True)
class RenglonDeLaNomina:
    maistro: Maistro
    nomina: NominaSemanal | None
    en_la_obra: bool  # ¿sigue activo en la obra? Si no, sale solo porque tiene monto

    @property
    def monto(self) -> Decimal | None:
        return self.nomina.monto if self.nomina else None

    @property
    def capturada_por(self):
        return self.nomina.capturada_por if self.nomina else None

    @property
    def capturada_en(self) -> datetime.datetime | None:
        return self.nomina.capturada_en if self.nomina else None


@dataclass
class Guardado:
    guardadas: list[NominaSemanal] = field(default_factory=list)  # creadas o cambiadas
    borradas: int = 0


def de_la_semana(obra: Obra, semana: Semana) -> list[RenglonDeLaNomina]:
    guardadas = {
        n.maistro_id: n
        for n in NominaSemanal.objects.filter(obra=obra, semana=semana.inicio).select_related(
            "maistro", "capturada_por"
        )
    }
    activos = list(catalogo.de_la_obra(obra))
    ya = {m.pk for m in activos}
    todos = activos + [n.maistro for n in guardadas.values() if n.maistro_id not in ya]
    todos.sort(key=lambda m: (m.nombre, m.pk))
    return [RenglonDeLaNomina(m, guardadas.get(m.pk), m.pk in ya) for m in todos]


def por_semana(obra: Obra, hasta: Semana) -> dict[Semana, Decimal]:
    """Lo pagado en cada semana de la obra con nómina, de todos sus maistros, hasta la semana
    `hasta` inclusive (el reporte de costo, ADR 0016). Una consulta."""
    filas = (
        NominaSemanal.objects.filter(obra=obra, semana__lte=hasta.inicio)
        .order_by("semana")
        .values("semana")
        .annotate(total=Sum("monto"))
        .values_list("semana", "total")
    )
    return {semanas.de(obra, inicio): total for inicio, total in filas}


def con_nominas(obra: Obra) -> bool:
    return NominaSemanal.objects.filter(obra=obra).exists()


@transaction.atomic
def guardar(
    quien, obra: Obra, semana: Semana, montos, *, hoy: datetime.date | None = None
) -> Guardado:
    """Crea, cambia o borra la nómina de cada maistro de `montos` en la semana."""
    _exigir_semana(obra, semana, hoy)
    guardadas = {
        n.maistro_id: n
        for n in NominaSemanal.objects.filter(
            obra=obra, semana=semana.inicio, maistro__in=[m.pk for m in montos]
        )
    }
    en_la_obra = set(catalogo.de_la_obra(obra).values_list("pk", flat=True))
    porques = []
    cambian = []
    for maistro, monto in montos.items():
        actual = guardadas.get(maistro.pk)
        if monto == getattr(actual, "monto", None):
            continue
        if monto is not None and monto < 0:
            porques.append(f"{maistro}: el monto no puede ser negativo.")
        elif actual is None and maistro.pk not in en_la_obra:
            porques.append(f"{maistro} no está en la obra: no se le captura nómina.")
        else:
            cambian.append((maistro, monto, actual))
    if porques:
        raise NominaRechazada(porques)
    resultado = Guardado()
    for maistro, monto, actual in cambian:
        if monto is None:
            actual.delete()
            resultado.borradas += 1
            continue
        nomina = actual or NominaSemanal(obra=obra, maistro=maistro, semana=semana.inicio)
        nomina.monto = monto
        nomina.capturada_por = quien
        nomina.save()
        resultado.guardadas.append(nomina)
    return resultado


def _exigir_semana(obra: Obra, semana: Semana, hoy: datetime.date | None) -> None:
    if semanas.de(obra, semana.inicio).inicio != semana.inicio:
        raise NominaRechazada(
            [f"El {fecha(semana.inicio)} no es el inicio de una semana de la obra."]
        )
    if semana.inicio > semanas.en_curso(obra, hoy).inicio:
        raise NominaRechazada(
            [
                f"La semana del {fecha(semana.inicio)} aún no empieza: la nómina se captura "
                "en la semana en curso o en las pasadas."
            ]
        )
