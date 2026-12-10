"""Lo que dirección lee para autorizar un pedido, en su sección de autorización (spec #2): el
motivo de quien lo creó, cuánto rebasa el umbral de la obra y las señales, que solo informan: no
mandan a autorizar ni bloquean.

    para_autorizar(pedido, insumos, *, ve_costos) -> ParaAutorizar
    para_autorizar.hay_senales -> bool
    sobre_opus.diferencia, .fraccion   # por unidad del pedido; 0.05 es 5 % sobre el costo

Las señales van por insumo del pedido (`compras.insumo_del_pedido`: sus renglones comparten
precio y unidad): el precio sobre su costo de Opus (el que guardaron sus renglones al crear el
pedido, `RenglonDePedido.costo_de_opus`, convertido a la unidad en que se pidió; los artículos de
la bolsa no lo tienen) y la cotización vencida (la de alguno de sus renglones). Sus renglones
pueden traer costos distintos (el de la versión vigente del presupuesto de cada partida): el del
insumo es su promedio por lo que sigue pedido en cada uno, lo de Opus de todos entre su cantidad.
Un precio igual o bajo el costo de Opus, o una cotización vigente hasta hoy, no lleva señal. El
excedente del pedido (spec #78) también es una señal por insumo: su cantidad, su unidad y su
motivo; no es un monto, así que la ve quien no ve costos, y no manda a autorizar (el umbral de la
obra, contra el total con el excedente, es el único criterio).

Lo que rebasa, el precio y el costo de Opus (y con ellos la diferencia y el porcentaje) son
montos: sin `ve_costos` quedan en None y la señal dice solo su nombre. Lo que rebasa es el total
menos el umbral de hoy: si el umbral subió después de crear el pedido, ya no es positivo.
"""

import datetime
from dataclasses import dataclass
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
    rebasa: Decimal | None  # el total menos el umbral de hoy; None sin ver costos
    sobre_opus: list[SobreOpus]
    vencidas: list[Vencida]
    excedentes: list[Excedente]

    @property
    def hay_senales(self) -> bool:
        return bool(self.sobre_opus or self.vencidas or self.excedentes)


def para_autorizar(
    pedido: Pedido, insumos: list[InsumoDelPedido], *, ve_costos: bool
) -> ParaAutorizar:
    """Lo de la sección de autorización de `pedido` (por autorizar), con sus insumos del pedido
    ya leídos."""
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
        vencida = next(
            (r.cotizacion for r in insumo.renglones if r.cotizacion and r.cotizacion.vencida), None
        )
        if vencida is not None:
            vencidas.append(Vencida(insumo.descripcion, vencida.vigencia))
    return ParaAutorizar(
        motivo=pedido.motivo_de_autorizacion,
        rebasa=pedido.total - pedido.obra.umbral_de_autorizacion if ve_costos else None,
        sobre_opus=sobre_opus,
        vencidas=vencidas,
        excedentes=[e for insumo in insumos if (e := _excedente(insumo)) is not None],
    )


def _excedente(insumo: InsumoDelPedido) -> Excedente | None:
    """La suma de las partes del excedente de sus renglones, con el motivo de su insumo (el mismo
    en todos); None sin excedente."""
    cantidad = sum((r.excedente for r in insumo.renglones), Decimal(0))
    if not cantidad:
        return None
    motivo = next(r.motivo_del_excedente for r in insumo.renglones if r.excedente)
    return Excedente(insumo.descripcion, cantidad, insumo.unidad, motivo)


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
