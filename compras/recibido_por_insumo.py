"""Lo que llegó en una recepción, por insumo del pedido (spec #667, ADR 0027): lo leen el detalle
de la recepción y Devolver al proveedor. Es solo una lectura: en la base sigue un renglón de
recepción por renglón de pedido.

    de_la_recepcion(recepcion) -> list[InsumoRecibido]
    lo_devuelto(devolucion, insumos) -> list[LoDevuelto]   # una devolución, por insumo y unidad
    InsumoRecibido.recibidos      # sus renglones de recepción, en el orden del reparto
    InsumoRecibido.en_el_almacen  # los que llegaron al almacén, con lo que queda por devolver
    InsumoRecibido.por_devolver   # lo que queda por devolver entre ellos: el tope de Devolver

Los insumos son los del pedido (`compras.insumo_del_pedido`) que llegaron en la recepción, en su
orden; cada renglón de recepción trae `devuelto`, lo ya devuelto de él (cero si nada).
"""

from dataclasses import dataclass
from decimal import Decimal

from compras import devoluciones
from compras.insumo_del_pedido import InsumoDelPedido, insumos_del_pedido
from compras.models import DevolucionAProveedor, Recepcion, RenglonDeRecepcion
from presupuesto import vigente

CERO = Decimal(0)

# Lo que leen el insumo del pedido (su orden y su agrupación) y lo que nombra a dónde va cada
# renglón (su requisición, su partida y su lote, o el artículo de la bolsa), sin una consulta por
# renglón.
_CARGADO = (
    "renglon__renglon_de_requisicion__insumo",
    "renglon__renglon_de_requisicion__requisicion",
    *vigente.para_nombrar(
        partida="renglon__renglon_de_requisicion__partida",
        lote="renglon__renglon_de_requisicion__lote",
    ),
    "renglon__articulo",
)


@dataclass(frozen=True)
class InsumoRecibido:
    """Los renglones de una recepción de un mismo insumo del pedido, en el orden del reparto."""

    insumo: InsumoDelPedido
    recibidos: tuple[RenglonDeRecepcion, ...]

    @property
    def clave(self) -> str:
        return self.insumo.clave

    @property
    def descripcion(self) -> str:
        return self.insumo.descripcion

    @property
    def unidad(self) -> str:
        return self.insumo.unidad

    @property
    def renglon(self):
        """Un renglón de pedido del insumo: la unidad y el insumo de todos."""
        return self.recibidos[0].renglon

    @property
    def cantidad(self) -> Decimal:
        """Lo que llegó en la recepción, en `unidad`."""
        return sum((r.cantidad for r in self.recibidos), CERO)

    @property
    def al_almacen(self) -> Decimal:
        """Lo que llegó en la recepción sin ir directo al frente, en `unidad`."""
        return sum((r.cantidad for r in self.recibidos if not r.directo_al_frente), CERO)

    @property
    def cantidad_en_opus(self) -> Decimal | None:
        """Lo que entró al almacén (o directo al frente), en unidad de Opus; None en la bolsa."""
        if self.insumo.es_de_la_bolsa:
            return None
        return sum((r.cantidad_en_opus for r in self.recibidos), CERO)

    @property
    def devuelto(self) -> Decimal:
        return sum((r.devuelto for r in self.recibidos), CERO)

    @property
    def en_el_almacen(self) -> list[tuple[RenglonDeRecepcion, Decimal]]:
        """Los renglones que llegaron al almacén (no directo al frente), con lo que queda por
        devolver de cada uno, aunque sea cero, en el orden del reparto. Vacío si todo llegó
        directo al frente."""
        return [(r, r.cantidad - r.devuelto) for r in self.recibidos if not r.directo_al_frente]

    @property
    def por_devolver(self) -> Decimal:
        """Lo que queda por devolver del insumo en la recepción: el tope de Devolver."""
        return sum((queda for _, queda in self.en_el_almacen), CERO)


def de_la_recepcion(recepcion: Recepcion) -> list[InsumoRecibido]:
    recibidos = list(recepcion.renglones.select_related(*_CARGADO))
    devuelto = devoluciones.devuelto(recepcion)
    de_su_renglon = {}
    for recibido in recibidos:
        recibido.devuelto = devuelto.get(recibido.pk, CERO)
        de_su_renglon[recibido.renglon_id] = recibido
    return [
        InsumoRecibido(insumo, tuple(de_su_renglon[r.pk] for r in insumo.renglones))
        for insumo in insumos_del_pedido(r.renglon for r in recibidos)
    ]


@dataclass(frozen=True)
class LoDevuelto:
    """Lo que una devolución lleva de un insumo, en la unidad en que se pidió."""

    descripcion: str
    cantidad: Decimal
    unidad: str


def lo_devuelto(
    devolucion: DevolucionAProveedor, insumos: list[InsumoRecibido]
) -> list[LoDevuelto]:
    """Lo de `devolucion`, con sus renglones del mismo insumo y la misma unidad (nombre y factor)
    en uno solo: Devolver reparte lo de un insumo entre sus renglones. `insumos`: los de su
    recepción (`de_la_recepcion`)."""
    de_su_recibido = {r.pk: suyo.insumo for suyo in insumos for r in suyo.recibidos}
    juntos: dict[tuple, LoDevuelto] = {}
    for renglon in devolucion.renglones.all():
        insumo = de_su_recibido[renglon.renglon_id]
        llave = (insumo.item, insumo.su_unidad)
        ya = juntos[llave].cantidad if llave in juntos else CERO
        juntos[llave] = LoDevuelto(insumo.descripcion, ya + renglon.cantidad, insumo.unidad)
    return list(juntos.values())
