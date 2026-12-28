"""Lo que dirección lee para autorizar un pedido, en su sección de autorización (spec #2): el
motivo de quien lo creó, cuánto rebasa el umbral de la obra, con qué se midió (ADR 0036) y las
señales, que solo informan: no mandan a autorizar ni bloquean.

    para_autorizar(pedido, insumos, *, ve_costos) -> ParaAutorizar
    para_autorizar.hay_senales -> bool
    sobre_opus.diferencia, .fraccion   # por unidad del pedido; 0.05 es 5 % sobre el costo

Las señales van por insumo del pedido (`compras.insumo_del_pedido`: sus renglones comparten
precio y unidad): el precio sobre su costo de Opus (el que guardaron sus renglones al crear el
pedido, `RenglonDePedido.costo_de_opus`, convertido a la unidad en que se pidió; los artículos de
la bolsa no lo tienen) y la cotización vencida (la de alguno de sus renglones, con la vigencia que
tenía al crear el pedido, `RenglonDePedido.vigencia_con_que_se_pidio`). Sus renglones
pueden traer costos distintos (el de la versión vigente del presupuesto de cada partida): el del
insumo es su promedio por lo que sigue pedido en cada uno, lo de Opus de todos entre su cantidad.
Un precio igual o bajo el costo de Opus, o una cotización vigente hasta hoy, no lleva señal. El
excedente del pedido (spec #78) también es una señal por insumo: su cantidad, su unidad y su
motivo; no es un monto, así que la ve quien no ve costos, y no manda a autorizar: lo que manda
es la medida contra el umbral de la obra (`compras.umbral`), que cuenta el excedente.

La medida es la que `pedidos.crear` guardó al crearlo: lo que contó el pedido (con IVA de 16 % y
sin restar ajustes, o su total si es mayor), lo que contaron los pedidos recientes de la obra al
mismo proveedor y cuáles fueron, con su estado de hoy (`sumados`: los ve también quien no ve
costos, sin cifras). Lo que rebasa es lo que contó él más lo de los recientes, menos el umbral de
hoy: si el umbral subió después de crear el pedido, ya no es positivo. Los pedidos creados antes
de que se guardara la medida se leen con su total de hoy menos el umbral, sin recientes.

Lo que rebasa, lo que contaron, el total, el precio y el costo de Opus (y con ellos la diferencia y
el porcentaje) son montos: sin `ve_costos` quedan en None y la señal dice solo su nombre.
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from compras.insumo_del_pedido import InsumoDelPedido
from compras.models import Pedido


@dataclass(frozen=True)
class SobreOpus:
    """Un insumo del pedido con precio sobre su costo de Opus. Los montos, en la unidad en que se
    pidió; sin ver costos, None."""

    descripcion: str
    unidad: str
    precio: Decimal | None
    costo_de_opus: Decimal | None

    @property
    def diferencia(self) -> Decimal | None:
        """Cuánto más que su costo de Opus cuesta cada unidad."""
        return None if self.precio is None else self.precio - self.costo_de_opus

    @property
    def fraccion(self) -> Decimal | None:
        """Cuánto más caro que su costo de Opus: 0.05 es 5 % (lo escribe el filtro `porcentaje`)."""
        return None if self.precio is None else self.precio / self.costo_de_opus - 1


@dataclass(frozen=True)
class Vencida:
    """Un insumo del pedido con la cotización vencida."""

    descripcion: str
    vigencia: datetime.date


@dataclass(frozen=True)
class Excedente:
    """Un insumo del pedido con excedente (spec #78): lo que se pidió por encima de lo por pedir de
    sus renglones, en la unidad en que se pidió, y su motivo. No es un monto: lo ve quien no ve
    costos."""

    descripcion: str
    cantidad: Decimal
    unidad: str
    motivo: str


@dataclass(frozen=True)
class ParaAutorizar:
    motivo: str
    rebasa: Decimal | None  # lo que contó con los recientes, menos el umbral de hoy
    sobre_opus: list[SobreOpus]
    vencidas: list[Vencida]
    excedentes: list[Excedente]
    # La medida contra el umbral (ADR 0036). Sin ver costos, las cifras en None.
    total: Decimal | None = None
    valor: Decimal | None = None  # lo que contó el pedido; None también en los de antes
    recientes: Decimal | None = None  # lo que contaron los sumados
    sumados: list[Pedido] = field(default_factory=list)  # con su estado de hoy

    @property
    def hay_senales(self) -> bool:
        return bool(self.sobre_opus or self.vencidas or self.excedentes)

    @property
    def cuenta_distinto(self) -> bool:
        """¿Contó para el umbral otra cifra que su total (por el IVA de 0 u 8 %, o un ajuste)?"""
        return self.valor is not None and self.valor != self.total


def para_autorizar(
    pedido: Pedido, insumos: list[InsumoDelPedido], *, ve_costos: bool
) -> ParaAutorizar:
    """Lo de la sección de autorización de `pedido` (por autorizar), con sus insumos del pedido
    ya leídos. Los pedidos sumados al umbral se leen aquí, en una consulta."""
    sobre_opus = []
    vencidas = []
    for insumo in insumos:
        diferencia = _sobre_opus(insumo)
        if diferencia is not None:
            precio, costo = diferencia
            sobre_opus.append(
                SobreOpus(
                    descripcion=insumo.descripcion,
                    unidad=insumo.unidad,
                    precio=precio if ve_costos else None,
                    costo_de_opus=costo if ve_costos else None,
                )
            )
        if (vencio := insumo.vigencia_vencida) is not None:
            vencidas.append(Vencida(insumo.descripcion, vencio))
    total = pedido.total
    medido = pedido.valor_para_el_umbral is not None
    contado = pedido.valor_para_el_umbral + pedido.recientes_para_el_umbral if medido else total
    return ParaAutorizar(
        motivo=pedido.motivo_de_autorizacion,
        rebasa=contado - pedido.obra.umbral_de_autorizacion if ve_costos else None,
        sobre_opus=sobre_opus,
        vencidas=vencidas,
        excedentes=[e for insumo in insumos if (e := _excedente(insumo)) is not None],
        total=total if ve_costos else None,
        valor=pedido.valor_para_el_umbral if ve_costos else None,
        recientes=pedido.recientes_para_el_umbral if ve_costos else None,
        sumados=list(
            pedido.sumados_al_umbral.select_related("empresa").order_by("creado_en", "pk")
        ),
    )


def _excedente(insumo: InsumoDelPedido) -> Excedente | None:
    """El excedente del pedido del insumo con su motivo (`InsumoDelPedido.excedente`); None sin
    excedente."""
    if not insumo.excedente:
        return None
    return Excedente(
        insumo.descripcion, insumo.excedente, insumo.unidad, insumo.motivo_del_excedente
    )


def _sobre_opus(insumo: InsumoDelPedido) -> tuple[Decimal, Decimal] | None:
    """(precio, costo de Opus), los dos en la unidad del pedido, si el precio rebasa el costo;
    None si no, o si no tiene costo (la bolsa, el que no se supo, o un costo en cero). El costo,
    el promedio de los de sus renglones por lo que sigue pedido en cada uno."""
    con_costo = [r for r in insumo.renglones if r.costo_de_opus]
    cantidad = sum((r.cantidad_en_opus for r in con_costo), Decimal(0))
    if not cantidad:
        return None
    de_opus = sum((r.cantidad_en_opus * r.costo_de_opus for r in con_costo), Decimal(0))
    costo = insumo.su_unidad.costo_desde_opus(de_opus / cantidad)
    if insumo.precio <= costo:
        return None
    return insumo.precio, costo
