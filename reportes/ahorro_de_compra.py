"""El reporte de ahorro de compra de una obra: lo que sus compras cuestan por debajo del costo de
Opus. Sale de lo que `compras` ya guarda en cada renglón de pedido (su costo de Opus del día en
que se creó el pedido, `RenglonDePedido.ahorro_de_compra`) y se calcula al consultar; nada se
guarda. Quién lo abre lo decide la pantalla (`reportes.acceso`).

    reporte(obra) -> AhorroDeCompra

    reporte.total -> Decimal          # la suma, con signo, de sus pedidos; negativo es sobrecosto
    reporte.pedidos -> [DelPedido]    # .pedido, .fecha, .importe (sin IVA), .ahorro
    reporte.insumos -> [DelInsumo]    # .insumo, .cantidad (en su unidad de Opus), .costo_de_opus,
                                      # .precio_promedio (por unidad de Opus), .ahorro

Cuentan los pedidos emitidos o recibidos (cerrados), no los por autorizar, rechazados ni
cancelados. Lo recibido no cambia el ahorro: cuenta lo que sigue pedido, así que de un pedido
cerrado con faltante cuenta solo lo que llegó. Los renglones de la bolsa no tienen costo de Opus:
no cuentan, y un pedido solo de la bolsa no sale.
"""

import datetime
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from compras.models import CENTAVO, EstadoDePedido, Pedido
from obras.models import Obra
from presupuesto.models import Insumo

CERO = Decimal(0)

# Una sola fuente para la pantalla y el Excel.
NOTA = (
    "Cuentan los pedidos emitidos o recibidos, por lo que sigue pedido (de uno cerrado con "
    "faltante, lo que llegó) y sin IVA, contra el costo de Opus del día en que se creó cada "
    "pedido. Negativo es sobrecosto. Los artículos de la bolsa no tienen costo de Opus: no "
    "cuentan."
)
SIN_PEDIDOS = "Aún no hay pedidos emitidos o recibidos de insumos con costo de Opus."

# Los que se compraron: ni por autorizar, ni rechazados ni cancelados.
CUENTAN = (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)


@dataclass(frozen=True)
class DelPedido:
    pedido: Pedido
    fecha: datetime.date  # la de su emisión
    importe: Decimal  # lo que sigue pedido, sin IVA (con sus renglones de la bolsa)
    ahorro: Decimal


@dataclass(frozen=True)
class DelInsumo:
    insumo: Insumo
    cantidad: Decimal  # lo que sigue pedido en sus pedidos, en su unidad de Opus
    # Por unidad de Opus y al centavo: lo de Opus y lo pedido de sus renglones entre `cantidad`
    # (None si no sigue pedido nada). Con un mismo costo de Opus en todos, ese costo.
    costo_de_opus: Decimal | None
    precio_promedio: Decimal | None
    ahorro: Decimal


@dataclass(frozen=True)
class AhorroDeCompra:
    obra: Obra
    total: Decimal
    pedidos: list[DelPedido]
    insumos: list[DelInsumo]


def reporte(obra: Obra) -> AhorroDeCompra:
    cuentan = _pedidos(obra)
    del_pedido = [
        DelPedido(
            pedido,
            timezone.localdate(pedido.emitido_en or pedido.creado_en),
            pedido.subtotal,
            ahorro,
        )
        for pedido in cuentan
        if (ahorro := pedido.ahorro_de_compra) is not None
    ]
    return AhorroDeCompra(
        obra=obra,
        total=sum((fila.ahorro for fila in del_pedido), CERO),
        pedidos=del_pedido,
        insumos=_por_insumo(cuentan),
    )


def _por_insumo(cuentan: list[Pedido]) -> list[DelInsumo]:
    """Sus renglones con costo de Opus, juntos por insumo y en el orden de su clave, con lo de
    Opus y el ahorro de cada renglón (`RenglonDePedido.a_costo_de_opus`, `.ahorro_de_compra`)."""
    renglones: dict[Insumo, list] = {}
    for pedido in cuentan:
        for renglon in pedido.renglones.all():
            if renglon.costo_de_opus is not None:
                renglones.setdefault(renglon.insumo, []).append(renglon)
    filas = []
    for insumo in sorted(renglones, key=lambda insumo: insumo.clave):
        suyos = renglones[insumo]
        cantidad = sum((r.cantidad_en_opus for r in suyos), CERO)
        opus = sum((r.a_costo_de_opus for r in suyos), CERO)
        pedido = sum((r.subtotal for r in suyos), CERO)
        ahorro = sum((r.ahorro_de_compra for r in suyos), CERO)
        filas.append(
            DelInsumo(
                insumo=insumo,
                cantidad=cantidad,
                costo_de_opus=_por_unidad(opus, cantidad),
                precio_promedio=_por_unidad(pedido, cantidad),
                ahorro=ahorro,
            )
        )
    return filas


def _por_unidad(importe: Decimal, cantidad: Decimal) -> Decimal | None:
    return (importe / cantidad).quantize(CENTAVO, ROUND_HALF_UP) if cantidad else None


def _pedidos(obra: Obra) -> list[Pedido]:
    """Los que cuentan, del más antiguo al más reciente, con sus renglones y sus insumos."""
    return list(
        Pedido.objects.filter(obra=obra, estado__in=CUENTAN)
        .select_related("empresa", "proveedor")
        .prefetch_related("renglones__renglon_de_requisicion__insumo")
        .order_by("emitido_en", "pk")
    )
