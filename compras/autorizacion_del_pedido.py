"""Lo que se lee en la sección de autorización de un pedido por autorizar (spec #2): el motivo
de quien lo creó, cuánto rebasa el umbral de la obra y las señales, que solo informan: no mandan
a autorizar ni bloquean.

    de_la_pantalla(pedido, insumos, *, ve_costos) -> Autorizacion

Las señales van por insumo del pedido (`compras.insumo_del_pedido`: sus renglones comparten
precio y unidad): el precio sobre su costo de Opus (el que guardaron sus renglones al crear el
pedido, `RenglonDePedido.costo_de_opus`, convertido a la unidad en que se pidió; los artículos de
la bolsa no lo tienen) y la cotización vencida (la de alguno de sus renglones). Sus renglones
pueden traer costos distintos (el de la versión vigente del presupuesto de cada partida): el del
insumo es su promedio por lo que sigue pedido en cada uno, lo de Opus de todos entre su cantidad.
Un precio igual o bajo el costo de Opus, o una cotización vigente hasta hoy, no lleva señal.

Lo que rebasa, el porcentaje, el precio y el costo de Opus son montos: sin `ve_costos` quedan en
None y la señal dice solo su nombre.
"""

import datetime
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from compras.insumo_del_pedido import InsumoDelPedido
from compras.models import Pedido


@dataclass(frozen=True)
class SobreOpus:
    """Un insumo del pedido con precio sobre su costo de Opus."""

    descripcion: str
    unidad: str
    porcentaje: str | None  # «+5 %»; None sin ver costos
    precio: Decimal | None
    costo_de_opus: Decimal | None


@dataclass(frozen=True)
class Vencida:
    """Un insumo del pedido con la cotización vencida."""

    descripcion: str
    vigencia: datetime.date


@dataclass(frozen=True)
class Autorizacion:
    motivo: str
    rebasa: Decimal | None  # el total menos el umbral; None sin ver costos
    sobre_opus: list[SobreOpus]
    vencidas: list[Vencida]

    @property
    def senales(self) -> bool:
        return bool(self.sobre_opus or self.vencidas)


def de_la_pantalla(
    pedido: Pedido, insumos: list[InsumoDelPedido], *, ve_costos: bool
) -> Autorizacion:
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
                    porcentaje=_porcentaje(precio / costo - 1) if ve_costos else None,
                    precio=precio if ve_costos else None,
                    costo_de_opus=costo if ve_costos else None,
                )
            )
        vencida = next(
            (r.cotizacion for r in insumo.renglones if r.cotizacion and r.cotizacion.vencida), None
        )
        if vencida is not None:
            vencidas.append(Vencida(insumo.descripcion, vencida.vigencia))
    return Autorizacion(
        motivo=pedido.motivo_de_autorizacion,
        rebasa=pedido.total - pedido.obra.umbral_de_autorizacion if ve_costos else None,
        sobre_opus=sobre_opus,
        vencidas=vencidas,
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


def _porcentaje(fraccion: Decimal) -> str:
    """0.05 → «+5 %», 0.025 → «+2.5 %»: a un decimal, sin el «.0»."""
    valor = (fraccion * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)
    if valor == valor.to_integral():
        valor = valor.quantize(Decimal(1))
    return f"+{valor} %"
