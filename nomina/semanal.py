"""La nómina semanal de una obra: consultarla y guardarla en masa (ADR 0015).

    de_la_semana(obra, semana) -> [RenglonDeLaNomina]   # un renglón por maistro, por nombre
    guardar(quien, obra, semana, {maistro: monto | None}, *, mostrado=None, hoy=None) -> Guardado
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

`mostrado` ({maistro: monto | None}) es lo que decía cada casilla al abrir la pantalla: la que
llega igual no se tocó y no se escribe, aunque otra persona la haya cambiado entretanto. Si las dos
la cambiaron, queda lo último que se guardó, sin aviso. El maistro que no está en `mostrado` se
guarda como llega.

Sin estados, sin autorización y sin candado (ADR 0010): basta la restricción de una por obra,
maistro y semana. De dos envíos cruzados de la misma semana, el segundo choca con ella, relee lo
guardado y entra como un cambio sobre lo del primero (el mismo contenido, «sin cambios»), también
sin escribir lo que no tocó. Sin pendientes, avisos ni historial de cambios. Quién captura lo
decide la vista (`nomina.capturar`).
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum

from cuentas.fechas import fecha
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar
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
    quien,
    obra: Obra,
    semana: Semana,
    montos,
    *,
    mostrado: dict | None = None,
    hoy: datetime.date | None = None,
) -> Guardado:
    """Crea, cambia o borra la nómina de cada maistro de `montos` en la semana, salvo la que llega
    igual a lo `mostrado` al abrir.

    Si otro envío da de alta a la vez la nómina de un maistro que este también daba por nueva,
    este choca con la restricción única al confirmarse el otro: relee lo guardado y aplica sus
    montos otra vez, una sola, como si hubiera llegado justo después; lo que no tocó sigue sin
    escribirse. Si tras el choque no aparece esa nómina del otro, el error sale tal cual."""
    _exigir_semana(obra, semana, hoy)
    mostrado = mostrado or {}
    cambian = _cambios(obra, semana, montos, mostrado)
    try:
        with transaction.atomic():
            return _aplicar(quien, obra, semana, cambian)
    except IntegrityError:
        nuevas = [maistro.pk for maistro, _, actual in cambian if actual is None]
        rivales = NominaSemanal.objects.filter(obra=obra, semana=semana.inicio, maistro__in=nuevas)
        if not rivales.exists():
            raise
    return _aplicar(quien, obra, semana, _cambios(obra, semana, montos, mostrado))


def _cambios(obra: Obra, semana: Semana, montos, mostrado) -> list:
    """(maistro, monto, la nómina guardada o None) de cada maistro cuyo monto se tocó y cambia
    contra lo guardado; `NominaRechazada` con todos los porqués si alguno no se puede guardar."""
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
        juicio = juzgar(mostrado.get(maistro, NO_SE_SABE), monto, getattr(actual, "monto", None))
        if juicio in (Juicio.SIN_TOCAR, Juicio.YA_LO_DICE):
            continue
        if monto is not None and monto < 0:
            porques.append(f"{maistro}: el monto no puede ser negativo.")
        elif actual is None and maistro.pk not in en_la_obra:
            porques.append(f"{maistro} no está en la obra: no se le captura nómina.")
        else:
            cambian.append((maistro, monto, actual))
    if porques:
        raise NominaRechazada(porques)
    return cambian


def _aplicar(quien, obra: Obra, semana: Semana, cambian) -> Guardado:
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
