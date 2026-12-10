"""La bolsa de indirectos de una obra (spec #36, ADR 0030): un % que fija dirección
(`obras.indirectos`) sobre el importe de Opus de la obra sin la bolsa de la obra, contra lo que se
le carga.

    total(obra) -> Decimal   # el % por ese importe, a centavos
    de(obra) -> Bolsa        # .total, .cargado, .disponible, .rebasada, .gastos y .articulos

El importe es el de los presupuestos vigentes, vivienda y urbanización juntos, porque la bolsa es
de toda la obra (ADR 0024), y el de cada concepto que muestran el visor y Avance, no la explosión
(`presupuesto.vigente.importe_de_opus`). Se redondea una sola vez, al final: el de toda la obra y
no el de cada presupuesto. Sigue a los presupuestos vigentes: cambia al publicar uno y al cambiar
el %. Con el % en cero es cero, sin leer el presupuesto.

Lo cargado es lo recibido de los artículos de indirectos (`compras`, spec #36), sin IVA y menos lo
devuelto al proveedor, más los gastos indirectos de la obra (`pagos.gastos_indirectos`), también
sin IVA; lo pedido no carga. Lo disponible es el total menos lo cargado. Cada artículo de
indirectos de la obra, en cualquier estado, sale con lo pedido (el subtotal en pedidos vigentes) y
lo recibido. La bolsa está rebasada si lo disponible es negativo,
también con el % en cero: que entonces no se avise lo decide quien avisa. Es la de hoy, con la
versión vigente."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from compras import bolsa as de_compras
from compras import comprometido, recepciones
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo
from pagos.models import GastoIndirecto
from presupuesto import vigente

_CENTAVO = Decimal("0.01")
_CIEN = Decimal(100)
_CERO = Decimal("0.00")


@dataclass(frozen=True)
class Articulo:
    articulo: ArticuloDeLaBolsa
    pedido: Decimal  # el subtotal sin IVA en pedidos vigentes; cero si nada lo está
    recibido: Decimal  # sin IVA, menos lo devuelto; cero si nada ha llegado


@dataclass(frozen=True)
class Bolsa:
    total: Decimal
    gastos: list[GastoIndirecto]  # por fecha
    articulos: list[Articulo]  # por folio; su `recibido` suma, con los gastos, lo cargado

    @property
    def cargado(self) -> Decimal:
        """Sin IVA."""
        recibido = sum((a.recibido for a in self.articulos), _CERO)
        return recibido + sum((g.monto for g in self.gastos), _CERO)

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
    return Bolsa(total(obra), gastos, _articulos(obra))


def _articulos(obra) -> list[Articulo]:
    indirectos = BolsaDelArticulo.INDIRECTOS
    pedido = comprometido.de_la_bolsa_por_articulo(obra, bolsa=indirectos)
    recibido = recepciones.valuado_por_articulo(obra, timezone.localdate(), bolsa=indirectos)
    return [
        Articulo(articulo, pedido.get(articulo.pk, _CERO), recibido.get(articulo.pk, _CERO))
        for articulo in de_compras.articulos(obra, bolsa=indirectos)
    ]
