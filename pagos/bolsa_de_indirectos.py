"""La bolsa de indirectos de una obra (spec #36, ADR 0030): un % que fija dirección
(`obras.indirectos`) sobre el importe de Opus de la obra sin la bolsa de la obra, contra lo que se
le carga.

    total(obra) -> Decimal   # el % por ese importe, a centavos
    de(obra) -> Bolsa        # .total, .cargado, .disponible, .rebasada y .gastos

El importe es el de los presupuestos vigentes, vivienda y urbanización juntos, porque la bolsa es
de toda la obra (ADR 0024), y el de cada concepto que muestran el visor y Avance, no la explosión
(`presupuesto.vigente.importe_de_opus`). Se redondea una sola vez, al final: el de toda la obra y
no el de cada presupuesto. Sigue a los presupuestos vigentes: cambia al publicar uno y al cambiar
el %. Con el % en cero es cero, sin leer el presupuesto.

Lo cargado son, por ahora, los gastos indirectos de la obra (`pagos.gastos_indirectos`), sin IVA;
lo disponible, el total menos lo cargado. La bolsa está rebasada si lo disponible es negativo,
también con el % en cero: que entonces no se avise lo decide quien avisa. Es la de hoy, con la
versión vigente."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from pagos.models import GastoIndirecto
from presupuesto import vigente

_CENTAVO = Decimal("0.01")
_CIEN = Decimal(100)
_CERO = Decimal("0.00")


@dataclass(frozen=True)
class Bolsa:
    total: Decimal
    cargado: Decimal  # sin IVA
    gastos: list[GastoIndirecto]  # los que suman lo cargado, por fecha

    @property
    def disponible(self) -> Decimal:
        return self.total - self.cargado

    @property
    def rebasada(self) -> bool:
        return self.disponible < 0


def total(obra) -> Decimal:
    porcentaje = obra.porcentaje_de_indirectos
    if not porcentaje:
        return Decimal("0.00")
    base = vigente.importe_de_opus(obra, con_bolsa=False)
    return (porcentaje * base / _CIEN).quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def de(obra) -> Bolsa:
    gastos = list(
        GastoIndirecto.objects.filter(obra=obra)
        .select_related("capturado_por")
        .order_by("fecha", "pk")
    )
    return Bolsa(total(obra), sum((g.monto for g in gastos), _CERO), gastos)
