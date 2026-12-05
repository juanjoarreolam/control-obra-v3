"""Por pagar a contratistas (spec #909): lo que hay que pagarles a los contratistas en una semana de
lunes a domingo, la misma para todas las obras (no la semana de la obra, que elige cada una).

    reporte(usuario, dia=None) -> PorPagar   # la semana que contiene `dia` (hoy, si no se da; un
                                             # día futuro se toma como hoy: la semana en curso)

Por cada obra donde el usuario abre el reporte (`acceso.POR_PAGAR_A_CONTRATISTAS`) con algo por
pagar, sus renglones: las estimaciones de subcontrato autorizadas en la semana que siguen con
saldo; aparte, las «pendientes de semanas anteriores» (autorizadas antes del lunes y con saldo
hoy), cada lista por contratista y luego por folio, y su subtotal, que suma las dos; las obras van
por nombre, y al final el total general. Las autorizadas después del domingo no entran. Una
estimación cae en la semana de su autorización en la hora de Ciudad de México (`TIME_ZONE`): la
del domingo a las 23:59 es de esa semana aunque en UTC ya sea lunes.

El saldo es el de los pagos del contrato (`subcontratos.pagos.estimaciones_por_pagar`, la misma
consulta que lee la bandeja de pendientes): el líquido congelado al enviarla menos todos sus
pagos registrados a hoy. La amortización es la que vale en la carátula
(`caratula.Sobrescribible`): la sobrescrita si la hay; la retención, la suma de las retenciones
al contratista aplicadas (`caratula.retenido_en_cada_estimacion`); las devoluciones, la suma de
sus devoluciones de retención (`caratula.devuelto_en_cada_estimacion`), y las deducciones, la
suma de las de la estimación, como en la carátula (líquido = subtotal + IVA - retenciones +
devoluciones - deducciones).
Un número fijo de consultas, sin una por obra ni por estimación.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from obras.models import Obra
from reportes import acceso
from subcontratos import pagos
from subcontratos.caratula import (
    Sobrescribible,
    devuelto_en_cada_estimacion,
    retenido_en_cada_estimacion,
)
from subcontratos.models import DeduccionDeLaEstimacion, EstimacionDeSubcontrato

CERO = Decimal("0.00")


@dataclass(frozen=True)
class SemanaDeLunesADomingo:
    inicio: datetime.date  # el lunes

    @property
    def fin(self) -> datetime.date:
        """El domingo."""
        return self.inicio + datetime.timedelta(days=6)

    @classmethod
    def de(cls, dia: datetime.date) -> "SemanaDeLunesADomingo":
        return cls(dia - datetime.timedelta(days=dia.weekday()))

    def limites(self) -> tuple[datetime.datetime, datetime.datetime]:
        """El lunes a las 0:00 y el lunes siguiente a las 0:00, en la hora de la app."""
        lunes = datetime.datetime.combine(self.inicio, datetime.time())
        return timezone.make_aware(lunes), timezone.make_aware(lunes + datetime.timedelta(days=7))


@dataclass(frozen=True)
class Renglon:
    contratista: str
    tipo: str  # «Destajo» o «Subcontrato»
    folio: str  # «C-1 · E-2»
    inicio: datetime.date
    fin: datetime.date
    importe: Decimal
    amortizacion: Decimal
    retencion: Decimal  # Σ retenciones aplicadas
    devoluciones: Decimal  # Σ devoluciones de retención, sin IVA
    iva: Decimal
    deducciones: Decimal  # la suma de las de la estimación, como en la carátula
    liquido: Decimal
    pagado: Decimal

    @property
    def por_pagar(self) -> Decimal:
        return self.liquido - self.pagado


@dataclass(frozen=True)
class DeLaObra:
    obra: Obra
    renglones: list[Renglon]  # los de la semana
    anteriores: list[Renglon]  # pendientes de semanas anteriores

    @property
    def subtotal(self) -> Decimal:
        return sum((r.por_pagar for r in [*self.renglones, *self.anteriores]), CERO)


@dataclass(frozen=True)
class PorPagar:
    semana: SemanaDeLunesADomingo
    obras: list[DeLaObra]

    @property
    def total(self) -> Decimal:
        return sum((o.subtotal for o in self.obras), CERO)


def reporte(usuario, dia: datetime.date | None = None) -> PorPagar:
    hoy = timezone.localdate()
    semana = SemanaDeLunesADomingo.de(min(dia or hoy, hoy))
    desde, hasta = semana.limites()
    estimaciones = (
        pagos.estimaciones_por_pagar()
        .filter(
            contrato__obra__in=acceso.POR_PAGAR_A_CONTRATISTAS.obras_donde_abre(usuario),
            autorizada_en__lt=hasta,
        )
        .annotate(
            deducido=_deducido(),
            retenido=retenido_en_cada_estimacion(),
            devuelto=devuelto_en_cada_estimacion(),
        )
        .select_related("contrato__obra", "contrato__contratista")
        # El nombre de la obra es único: junta sus estimaciones para `groupby`.
        .order_by(
            "contrato__obra__nombre",
            "contrato__contratista__nombre",
            "contrato__numero",
            "numero",
        )
    )
    obras = [
        _de_la_obra(obra, list(de_la_obra), desde)
        for obra, de_la_obra in groupby(estimaciones, key=lambda e: e.contrato.obra)
    ]
    return PorPagar(semana, obras)


def _deducido() -> Coalesce:
    """La suma de las deducciones de cada estimación de la consulta, o cero: en la misma consulta,
    sin una por estimación."""
    suma = (
        DeduccionDeLaEstimacion.objects.filter(estimacion=OuterRef("pk"))
        .values("estimacion")
        .annotate(suma=Sum("monto"))
        .values("suma")
    )
    return Coalesce(
        Subquery(suma),
        Value(CERO),
        output_field=DecimalField(max_digits=16, decimal_places=2),
    )


def _de_la_obra(
    obra: Obra, estimaciones: list[EstimacionDeSubcontrato], desde: datetime.datetime
) -> DeLaObra:
    """Las de la semana y, aparte, las autorizadas antes de su lunes `desde`."""
    return DeLaObra(
        obra,
        renglones=[_renglon(e) for e in estimaciones if e.autorizada_en >= desde],
        anteriores=[_renglon(e) for e in estimaciones if e.autorizada_en < desde],
    )


def _renglon(estimacion: EstimacionDeSubcontrato) -> Renglon:
    contrato = estimacion.contrato
    amortizacion = Sobrescribible(
        estimacion.amortizacion_calculada,
        estimacion.amortizacion_sobrescrita,
        estimacion.motivo_de_la_amortizacion,
    )
    return Renglon(
        contratista=contrato.contratista.nombre,
        tipo=contrato.get_tipo_display(),
        folio=estimacion.folio,
        inicio=estimacion.inicio,
        fin=estimacion.fin,
        importe=estimacion.importe,
        amortizacion=amortizacion.aplicada,
        retencion=estimacion.retenido,
        devoluciones=estimacion.devuelto,
        iva=estimacion.iva,
        deducciones=estimacion.deducido,
        liquido=estimacion.liquido,
        pagado=estimacion.pagado,
    )
