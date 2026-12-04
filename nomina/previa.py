"""La nómina previa de una obra: lo pagado de mano de obra propia antes de usar la app (ADR 0015).

    de(obra) -> NominaPrevia | None
    monto_al(obra, al) -> Decimal          # lo que cuenta a esa fecha: cero si es posterior
    fecha_propuesta(obra) -> date | None   # la del saldo inicial de avance, si la obra lo tiene
    guardar(quien, obra, fecha, monto, *, hoy=None) -> NominaPrevia

Un solo monto por obra, a una fecha que no sea futura; se captura una vez y se edita las veces
que haga falta, sin historial: guarda quién y cuándo la capturó por última vez. Se compara con
el valor ganado del saldo inicial de avance (que no tiene maistro) y entra solo en el acumulado
de la obra; sin saldo inicial se captura igual con su fecha. No fija los días de la semana de la
obra. `NominaPreviaRechazada` dice por qué no se guardó. Quién la captura lo decide la vista
(`nomina.capturar`).
"""

import datetime
from decimal import Decimal

from django.utils import timezone

from avance import saldo_inicial
from cuentas.fechas import fecha as escrita
from nomina.models import NominaPrevia
from obras.models import Obra


class NominaPreviaRechazada(Exception):
    """No se guarda la nómina previa; el mensaje es para quien la capturó."""


def de(obra: Obra) -> NominaPrevia | None:
    return NominaPrevia.objects.filter(obra=obra).select_related("capturada_por").first()


def monto_al(obra: Obra, al: datetime.date) -> Decimal:
    """La nómina previa a la fecha `al`: su monto si su fecha no pasa de `al`; si no, o si la
    obra no la tiene, cero."""
    montos = NominaPrevia.objects.filter(obra=obra, fecha__lte=al).values_list("monto", flat=True)
    return next(iter(montos), Decimal(0))


def fecha_propuesta(obra: Obra) -> datetime.date | None:
    """La fecha de corte de la obra, la de su saldo inicial de avance, si lo tiene."""
    return obra.fecha_de_corte if saldo_inicial.de(obra) else None


def guardar(
    quien, obra: Obra, fecha: datetime.date, monto: Decimal, *, hoy: datetime.date | None = None
) -> NominaPrevia:
    if monto < 0:
        raise NominaPreviaRechazada("El monto no puede ser negativo.")
    if fecha > (hoy or timezone.localdate()):
        raise NominaPreviaRechazada(
            f"El {escrita(fecha)} aún no llega: la nómina previa es lo ya pagado."
        )
    guardada, _ = NominaPrevia.objects.update_or_create(
        obra=obra, defaults={"fecha": fecha, "monto": monto, "capturada_por": quien}
    )
    return guardada
