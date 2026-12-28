"""Las cuotas de mano de obra de una obra: consultarlas y guardarlas por mes (spec #36).

    del_mes(obra, mes) -> [RenglonDeLaCuota]   # uno por tipo: IMSS, Infonavit e impuesto
                                               # sobre nómina, en ese orden
    por_ultimo_dia(obra, al) -> {date: Decimal}   # los meses que ya terminaron al día `al`,
                                               # los tres tipos juntos, por su último día
    guardar(quien, obra, mes, {tipo: monto | None}, *, mostrado=None, hoy=None) -> Guardado
    mes_de(dia) -> date                        # el día 1 de su mes
    ultimo_dia(mes) -> date                    # el último día del mes
    anterior(mes) / siguiente(mes) -> date     # el día 1 del mes de antes o del de después
    escrito(mes) -> str                        # «octubre de 2026»

`mes` es el día 1 del mes. Lo pagado en el mes de cada tipo, ya repartido entre obras: recursos
humanos lo captura por obra y mes, los tres tipos juntos, como la nómina semanal.
`RenglonDeLaCuota.cuota` es None si ese tipo no tiene monto capturado.

`guardar` es todo o nada (`CuotasRechazadas` con todos los porqués): solo meses que ya empezaron,
con el día en la hora de la app (los de antes de la app, sí); ningún monto negativo ni con más de
dos decimales. Un monto vacío (None) borra el tipo; uno igual al guardado no cuenta como cambio y
conserva quién y cuándo lo capturó.

`mostrado` ({tipo: monto | None}) es lo que decía cada casilla al abrir la pantalla: la que llega
igual no se tocó y no se escribe, aunque otra persona la haya cambiado entretanto. Si las dos la
cambiaron, queda lo último que se guardó, sin aviso. El tipo que no está en `mostrado` se guarda
como llega.

Sin estados, sin autorización y sin candado (ADR 0010): basta la restricción de una por obra, mes
y tipo. De dos envíos cruzados del mismo mes, el segundo choca con ella, relee lo guardado y entra
como un cambio sobre lo del primero (el mismo contenido, «sin cambios»), también sin escribir lo
que no tocó. Sin pendientes, avisos ni historial de cambios. Quién captura lo decide la vista
(`nomina.capturar`).
"""

import calendar
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from cuentas.lo_mostrado import NO_SE_SABE, Juicio, juzgar
from cuentas.pesos import CENTAVO
from nomina.models import CuotaDeManoDeObra
from obras.models import Obra

Tipo = CuotaDeManoDeObra.Tipo

_MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


class CuotasRechazadas(Exception):
    """No se guardan las cuotas; el mensaje es para quien las capturó."""

    def __init__(self, porques: list[str]):
        super().__init__(" ".join(porques))
        self.porques = porques


@dataclass(frozen=True)
class RenglonDeLaCuota:
    tipo: Tipo
    cuota: CuotaDeManoDeObra | None

    @property
    def monto(self) -> Decimal | None:
        return self.cuota.monto if self.cuota else None

    @property
    def capturada_por(self):
        return self.cuota.capturada_por if self.cuota else None

    @property
    def capturada_en(self) -> datetime.datetime | None:
        return self.cuota.capturada_en if self.cuota else None


@dataclass
class Guardado:
    guardadas: list[CuotaDeManoDeObra] = field(default_factory=list)  # creadas o cambiadas
    borradas: int = 0


def mes_de(dia: datetime.date) -> datetime.date:
    return dia.replace(day=1)


def ultimo_dia(mes: datetime.date) -> datetime.date:
    return mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])


def anterior(mes: datetime.date) -> datetime.date:
    return (mes.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)


def siguiente(mes: datetime.date) -> datetime.date:
    return ultimo_dia(mes) + datetime.timedelta(days=1)


def escrito(mes: datetime.date) -> str:
    return f"{_MESES[mes.month - 1]} de {mes.year}"


def del_mes(obra: Obra, mes: datetime.date) -> list[RenglonDeLaCuota]:
    guardadas = {
        c.tipo: c
        for c in CuotaDeManoDeObra.objects.filter(obra=obra, mes=mes).select_related(
            "capturada_por"
        )
    }
    return [RenglonDeLaCuota(tipo, guardadas.get(tipo)) for tipo in Tipo]


def por_ultimo_dia(obra: Obra, al: datetime.date) -> dict[datetime.date, Decimal]:
    """Lo capturado de cada mes cuyo último día no pasa de `al`, los tres tipos juntos, por ese
    último día, en orden: un mes cuenta en el costo real a partir de su último día (spec #36).
    Una consulta."""
    por_mes = (
        CuotaDeManoDeObra.objects.filter(obra=obra, mes__lte=mes_de(al))
        .values("mes")
        .annotate(suma=Sum("monto"))
        .order_by("mes")
    )
    return {ultimo: fila["suma"] for fila in por_mes if (ultimo := ultimo_dia(fila["mes"])) <= al}


@transaction.atomic
def guardar(
    quien,
    obra: Obra,
    mes: datetime.date,
    montos,
    *,
    mostrado: dict | None = None,
    hoy: datetime.date | None = None,
) -> Guardado:
    """Crea, cambia o borra la cuota de cada tipo de `montos` en el mes, salvo la que llega igual a
    lo `mostrado` al abrir.

    Si otro envío da de alta a la vez la cuota de un tipo que este también daba por nueva, este
    choca con la restricción única al confirmarse el otro: relee lo guardado y aplica sus montos
    otra vez, una sola, como si hubiera llegado justo después; lo que no tocó sigue sin
    escribirse. Si tras el choque no aparece esa cuota del otro, el error sale tal cual."""
    _exigir_mes(mes, hoy)
    mostrado = mostrado or {}
    cambian = _cambios(obra, mes, montos, mostrado)
    try:
        with transaction.atomic():
            return _aplicar(quien, obra, mes, cambian)
    except IntegrityError:
        nuevas = [tipo for tipo, _, actual in cambian if actual is None]
        if not CuotaDeManoDeObra.objects.filter(obra=obra, mes=mes, tipo__in=nuevas).exists():
            raise
    return _aplicar(quien, obra, mes, _cambios(obra, mes, montos, mostrado))


def _cambios(obra: Obra, mes: datetime.date, montos, mostrado) -> list:
    """(tipo, monto, la cuota guardada o None) de cada tipo cuyo monto se tocó y cambia contra lo
    guardado; `CuotasRechazadas` con todos los porqués si alguno no se puede guardar."""
    guardadas = {
        c.tipo: c
        for c in CuotaDeManoDeObra.objects.filter(obra=obra, mes=mes, tipo__in=list(montos))
    }
    porques = []
    cambian = []
    for tipo in Tipo:
        if tipo not in montos:
            continue
        monto, actual = montos[tipo], guardadas.get(tipo)
        juicio = juzgar(mostrado.get(tipo, NO_SE_SABE), monto, getattr(actual, "monto", None))
        if juicio in (Juicio.SIN_TOCAR, Juicio.YA_LO_DICE):
            continue
        if monto is not None and monto < 0:
            porques.append(f"{tipo.label}: el monto no puede ser negativo.")
        elif monto is not None and monto != monto.quantize(CENTAVO):
            porques.append(f"{tipo.label}: el monto va a centavos, con dos decimales a lo más.")
        else:
            cambian.append((tipo, monto, actual))
    if porques:
        raise CuotasRechazadas(porques)
    return cambian


def _aplicar(quien, obra: Obra, mes: datetime.date, cambian) -> Guardado:
    resultado = Guardado()
    for tipo, monto, actual in cambian:
        if monto is None:
            actual.delete()
            resultado.borradas += 1
            continue
        cuota = actual or CuotaDeManoDeObra(obra=obra, mes=mes, tipo=tipo)
        cuota.monto = monto
        cuota.capturada_por = quien
        cuota.save()
        resultado.guardadas.append(cuota)
    return resultado


def _exigir_mes(mes: datetime.date, hoy: datetime.date | None) -> None:
    if mes.day != 1:
        raise CuotasRechazadas([f"El {mes.day} no es el día 1 de un mes."])
    if mes > mes_de(hoy or timezone.localdate()):
        raise CuotasRechazadas(
            [
                f"El mes de {escrito(mes)} aún no empieza: las cuotas se capturan del mes en "
                "curso o de los pasados."
            ]
        )
