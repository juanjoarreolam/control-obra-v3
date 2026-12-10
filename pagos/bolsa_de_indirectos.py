"""La bolsa de indirectos de una obra (spec #36, ADR 0030): un % que fija dirección
(`obras.indirectos`) sobre el importe de Opus de la obra sin la bolsa de la obra.

    total(obra) -> Decimal   # el % por ese importe, a centavos

El importe es el de los presupuestos vigentes, vivienda y urbanización juntos, porque la bolsa es
de toda la obra (ADR 0024), y el de cada concepto que muestran el visor y Avance, no la explosión
(`presupuesto.vigente.importe_de_opus`). Se redondea una sola vez, al final: el de toda la obra y
no el de cada presupuesto. Sigue a los presupuestos vigentes: cambia al publicar uno y al cambiar
el %. Con el % en cero es cero, sin leer el presupuesto."""

from decimal import ROUND_HALF_UP, Decimal

from presupuesto import vigente

_CENTAVO = Decimal("0.01")
_CIEN = Decimal(100)


def total(obra) -> Decimal:
    porcentaje = obra.porcentaje_de_indirectos
    if not porcentaje:
        return Decimal("0.00")
    base = vigente.importe_de_opus(obra, con_bolsa=False)
    return (porcentaje * base / _CIEN).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
