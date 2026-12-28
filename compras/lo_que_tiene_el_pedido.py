"""«Lo que tiene el pedido» en el lado derecho de «Pedidos por facturar» (spec #150, ticket #154):
cada línea del pedido elegido con lo que le trajeron sus ligadas, de la comparación por línea
(`compras.comparacion_por_linea`) sin ninguna factura que se sume. Por eso marcar una factura no
lo cambia: lo que se compara con las marcadas va en la barra. No calcula ninguna cifra ni
reimplementa la regla de emparejar: solo arma lo que se pinta.

    de(comparacion, *, ve_costos) -> LoQueTiene   # la comparación del pedido, sin las que se suman

Lo que queda se mide contra lo que sigue pedido (lo emitido menos lo cancelado). En una línea de
un empate de un concepto de una ligada no se sabe cuánto queda, ni en una que recibió de las
ligadas algo en una unidad que no es segura contra la suya («dos cantidades»): las cantidades no
se suman. El precio de cada línea llega solo con `ve_costos` (quien ve costos en la obra del
pedido); lo recibido, lo ya facturado y lo que queda son cantidades y llegan a todos. A quien no
ve costos, lo ya facturado sale de la comparación pedida sin costos, que solo empareja por SKU y
por cantidad (enmienda del 2026-12-21 del ADR 0034): nada de lo que se le pinta depende de un
precio ni de un importe.

No lee nada: pinta la comparación por línea del pedido sin ninguna que se sume
(`comparacion_por_linea.de(pedido, ve_costos=...)`, que la pestaña lee junto con la de las
marcadas, con el mismo `ve_costos`).
"""

from dataclasses import dataclass
from decimal import Decimal

from compras.comparacion_por_linea import Comparacion, LineaComparada


@dataclass(frozen=True)
class LineaQueTiene:
    """Una línea del pedido: su número (desde 1), lo que sigue pedido y lo emitido en su unidad,
    su precio (None a quien no ve costos), lo recibido neto, lo ya facturado en su unidad (y lo
    que llegó en otras unidades, `en_otras_unidades`, que no se suma), los folios de las ligadas
    que la cubren y lo que queda (None si no se sabe: un empate de una ligada o dos cantidades;
    negativo si las ligadas rebasan lo que sigue pedido)."""

    numero: int
    clave: str
    descripcion: str
    sku: str
    unidad: str
    sigue_pedido: Decimal
    emitido: Decimal
    precio: Decimal | None
    recibido: Decimal
    ya_facturado: Decimal
    en_otras_unidades: tuple[tuple[Decimal, str], ...]
    facturas: tuple[str, ...]
    queda: Decimal | None
    en_empate: bool

    @property
    def rebasa(self) -> Decimal | None:
        """Por cuánto rebasan las ligadas lo que sigue pedido, o None si no lo rebasan."""
        return -self.queda if self.queda is not None and self.queda < 0 else None


@dataclass(frozen=True)
class LoQueTiene:
    """Las líneas del pedido, en su orden, y el aviso de hoy: cuántos conceptos de las ligadas no
    encontraron línea (no cuentan un empate ni el anticipo)."""

    lineas: tuple[LineaQueTiene, ...]
    sin_linea_en_las_ligadas: int

    @property
    def cuantas(self) -> int:
        return len(self.lineas)


def de(comparacion: Comparacion, *, ve_costos: bool) -> LoQueTiene:
    """Lo que tiene el pedido de `comparacion` (la suya con sus ligadas, sin ninguna que se sume),
    para quien ve costos en su obra (`ve_costos`) o no."""
    return LoQueTiene(
        lineas=tuple(_linea(linea, ve_costos=ve_costos) for linea in comparacion.lineas),
        sin_linea_en_las_ligadas=comparacion.sin_linea_en_las_ligadas,
    )


def _linea(linea: LineaComparada, *, ve_costos: bool) -> LineaQueTiene:
    del_pedido = linea.linea
    ya = linea.ya_facturado
    return LineaQueTiene(
        numero=linea.numero,
        clave=del_pedido.clave,
        descripcion=linea.descripcion,
        sku=linea.sku,
        unidad=linea.unidad,
        sigue_pedido=linea.sigue_pedido,
        emitido=del_pedido.emitido,
        precio=del_pedido.precio if ve_costos else None,
        recibido=del_pedido.recibido_neto,
        ya_facturado=ya.cantidad,
        en_otras_unidades=ya.otras,
        facturas=linea.folios_de_las_ligadas,
        queda=None if linea.no_se_sabe_cuanto_queda or ya.otras else linea.queda.cantidad,
        en_empate=linea.no_se_sabe_cuanto_queda,
    )
