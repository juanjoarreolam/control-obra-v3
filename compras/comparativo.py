"""Comparativo: la confrontación de las cotizaciones de un insumo (o artículo de la bolsa) para
elegir proveedor. No es obligatorio: con una sola cotización ya hay proveedor.

    de(item) -> Comparativo                    # item: Insumo o ArticuloDeLaBolsa
    de_varios(obra, items) -> {item: Comparativo}   # los de varios items de la obra, de una vez
    por_cotizar(obra) -> [Comparativo]         # lo que está por pedir en la obra
    elegir(quien, item, proveedor)             # compras elige; la vista pide EDITAR_PEDIDOS
    listos_para_pedir(obra) -> {Proveedor: [Comparativo]}   # para emitir pedidos (#39)

Cada proveedor aparece con su último precio para el item en la obra (los anteriores quedan
registrados en sus cotizaciones). Los precios se confrontan en la **unidad del comparativo**:
la más usada en los renglones por pedir, contadas juntas las del mismo nombre y, si traen
varios factores, con el de hoy (la de Opus si no hay nada por pedir), convertidos con el valor
`almacen.unidades.Unidad`. El costo de Opus convertido a esa unidad es solo referencia; los
artículos de la bolsa no lo tienen. Lleva también la unidad de compra de esos renglones
(`unidad_de_compra_id`): su nombre guardado puede ya no ser el del catálogo.

Los items salen de los orígenes del pedido por pedir (su `OrigenDelPedido.item`: el insumo de
un renglón de requisición o el propio artículo de la bolsa); el comparativo los agrupa y elige
por item y le pregunta a su `comprometido.Item` la unidad, el costo de Opus y cómo lo apuntan
una cotización, una elección y sus orígenes del pedido, sin preguntar el tipo. El comparativo
de un item (`de`, `elegir`) solo lee los orígenes del pedido de ese item; `de_varios`, los de
sus items, con sus cotizaciones y sus elecciones, en una pasada (tres lecturas cuantos items
sean, cuatro si lleva insumos y artículos); `por_cotizar` lee los de toda la obra una sola vez.

Todo lo que trae importes (precios, costo de Opus, diferencias) es un monto: no lo pases a una
plantilla de quien no puede `VER_COSTOS`.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from functools import reduce
from operator import or_

from django.db import transaction
from django.db.models import Q

from almacen import unidades
from compras import comprometido
from compras.models import (
    SIN_ENVIAR,
    ArticuloDeLaBolsa,
    Eleccion,
    EstadoDeRenglon,
    Proveedor,
    RenglonDeCotizacion,
    RenglonDeRequisicion,
)
from presupuesto import vigente
from presupuesto.models import Insumo

CERO = Decimal(0)


class EleccionRechazada(Exception):
    """El mensaje es para quien eligió."""


@dataclass(frozen=True)
class Oferta:
    """El último precio de un proveedor para el item, y cómo se compara."""

    renglon: RenglonDeCotizacion
    precio_comparable: Decimal  # en la unidad del comparativo
    costo_de_opus: Decimal | None  # en la unidad de la oferta
    importe: Decimal  # lo por pedir, a este precio
    diferencia: Decimal | None  # contra el costo de Opus: 0.05 = 5 % más caro

    @property
    def proveedor(self):
        return self.renglon.cotizacion.proveedor

    @property
    def cotizacion(self):
        return self.renglon.cotizacion

    @property
    def fecha(self):
        return self.renglon.cotizacion.fecha

    @property
    def vencida(self) -> bool:
        """Su cotización pasó su vigencia; se puede elegir igual."""
        return self.renglon.cotizacion.vencida

    @property
    def precio(self) -> Decimal:
        return self.renglon.precio

    @property
    def unidad(self) -> str:
        return self.renglon.unidad

    @property
    def factor(self) -> Decimal | None:
        return self.renglon.factor


@dataclass(frozen=True)
class Comparativo:
    item: Insumo | ArticuloDeLaBolsa
    unidad: str
    factor: Decimal | None  # de la unidad del comparativo a la de Opus; None en la bolsa
    cantidad: Decimal  # por pedir, en la unidad del comparativo
    costo_de_opus: Decimal | None  # en la unidad del comparativo
    # La más barata primero: el orden del dominio. A quien no ve costos, la pantalla
    # (`compras.views_cotizaciones._vista`) se las ordena por nombre del proveedor.
    ofertas: list[Oferta]
    elegida: Oferta | None
    por_pedir: list = field(default_factory=list)  # [RenglonDeRequisicion] o [ArticuloDeLaBolsa]
    es_de_la_bolsa: bool = False
    unidad_de_compra_id: int | None = None  # la de la unidad del comparativo; None: no tiene

    @property
    def elegida_a_mano(self) -> bool:
        """Compras la eligió (no es la única cotización)."""
        return self.elegida is not None and len(self.ofertas) > 1


def de(item) -> Comparativo:
    return de_varios(item.obra, [item])[item]


def de_varios(obra, items) -> dict:
    """El comparativo de cada uno de `items` (una lista de insumos o artículos de la bolsa de
    `obra`), en su orden y como el de `de`; el de un item repetido sale una vez. Como `de`, con
    solo insumos no consulta la bolsa y con solo artículos no consulta renglones de requisición."""
    return {c.item: c for c in _armar(obra, items, _por_pedir(obra, items))}


def por_cotizar(obra) -> list[Comparativo]:
    """Los insumos (por clave) y artículos de la bolsa (por folio) que están por pedir: los
    items de los orígenes del pedido con algo por pedir."""
    por_pedir = _por_pedir(obra)
    return _armar(obra, list(por_pedir), por_pedir)


def listos_para_pedir(obra) -> dict[Proveedor, list[Comparativo]]:
    """Lo por pedir que ya tiene proveedor (elegido o única cotización), agrupado por proveedor
    en orden de nombre."""
    grupos = defaultdict(list)
    for resultado in por_cotizar(obra):
        if resultado.elegida is not None:
            grupos[resultado.elegida.proveedor].append(resultado)
    return dict(sorted(grupos.items(), key=lambda par: (par[0].nombre.lower(), par[0].pk)))


@transaction.atomic
def elegir(quien, item, proveedor: Proveedor) -> None:
    if not any(o.proveedor == proveedor for o in de(item).ofertas):
        raise EleccionRechazada(f"{proveedor} no ha cotizado «{item}».")
    Eleccion.objects.update_or_create(
        **comprometido.item(item).llave,
        defaults={"obra": item.obra, "proveedor": proveedor, "elegida_por": quien},
    )


def _por_pedir(obra, items=None) -> dict[object, list[comprometido.OrigenDelPedido]]:
    """Los orígenes del pedido con algo por pedir en la obra, agrupados por su item: los
    insumos por clave (sus renglones por folio de requisición) y después los artículos de la
    bolsa por folio. Con `items`, solo los de esos items; el tipo de origen del pedido que
    ninguno tiene no se consulta."""
    renglones = (
        RenglonDeRequisicion.objects.filter(
            requisicion__obra=obra, estado=EstadoDeRenglon.POR_PEDIR
        )
        .exclude(requisicion__estado__in=SIN_ENVIAR)
        .select_related(
            "insumo",
            "requisicion",
            "unidad_de_compra",
            *vigente.para_nombrar(partida="partida", lote="lote"),
        )
        .order_by("insumo__clave", "requisicion__numero", "pk")
    )
    articulos = ArticuloDeLaBolsa.objects.filter(
        obra=obra, estado=EstadoDeRenglon.POR_PEDIR
    ).order_by("numero")
    if items is not None:
        items = [comprometido.item(i) for i in items]
        renglones = renglones.filter(_de_los_items(i.en_las_requisiciones for i in items))
        articulos = articulos.filter(_de_los_items(i.en_la_bolsa for i in items))
    por_item = defaultdict(list)
    for fila in [*renglones, *articulos]:
        origen_del_pedido = comprometido.origen_del_pedido(fila)
        por_item[origen_del_pedido.item].append(origen_del_pedido)
    return por_item


def _de_los_items(apuntados) -> Q:
    """Las filas que apuntan esos items ({campo: valor}, o None si no tiene de esas filas); sin
    ninguno, nada, y la consulta no llega a la base."""
    return reduce(or_, (Q(**a) for a in apuntados if a is not None), Q(pk__in=[]))


def _armar(obra, items, por_pedir) -> list[Comparativo]:
    items = [comprometido.item(i) for i in items]
    de_los_items = _de_los_items(i.llave for i in items)

    ultimos = {}
    for renglon in (
        RenglonDeCotizacion.objects.filter(cotizacion__obra=obra)
        .filter(de_los_items)
        .select_related("cotizacion__proveedor", "insumo", "articulo")
        .order_by("-cotizacion__fecha", "-cotizacion__pk")
    ):
        ultimos.setdefault((renglon.item, renglon.cotizacion.proveedor_id), renglon)
    ofertas = defaultdict(list)
    for (item, _), renglon in ultimos.items():
        ofertas[item].append(renglon)

    elecciones = {
        (e.insumo or e.articulo): e.proveedor_id
        for e in Eleccion.objects.filter(obra=obra)
        .filter(de_los_items)
        .select_related("insumo", "articulo")
    }
    return [
        _comparativo(
            item,
            por_pedir.get(item.fila, []),
            ofertas.get(item.fila, []),
            elecciones.get(item.fila),
        )
        for item in items
    ]


def _comparativo(item: comprometido.Item, origenes, cotizados, elegido_id) -> Comparativo:
    unidad, factor, unidad_de_compra_id = _unidad_del_comparativo(item, origenes)
    en = item.en(unidad, factor)
    costo = item.costo_en(en)
    cantidad = sum((o.por_pedir_en(en) for o in origenes), CERO)

    ofertas = []
    for renglon in cotizados:
        comparable = item.precio_en(renglon, en)
        costo_de_opus = item.costo_en(renglon.su_unidad)
        ofertas.append(
            Oferta(
                renglon=renglon,
                precio_comparable=comparable,
                costo_de_opus=costo_de_opus,
                importe=comparable * cantidad,
                diferencia=comparable / costo - 1 if costo else None,
            )
        )
    ofertas.sort(key=lambda o: (o.precio_comparable, o.proveedor.nombre.lower()))

    elegida = next((o for o in ofertas if o.proveedor.pk == elegido_id), None)
    if elegida is None and len(ofertas) == 1:
        elegida = ofertas[0]
    return Comparativo(
        item.fila,
        unidad,
        factor,
        cantidad,
        costo,
        ofertas,
        elegida,
        [o.fila for o in origenes],
        es_de_la_bolsa=item.es_de_la_bolsa,
        unidad_de_compra_id=unidad_de_compra_id,
    )


def _unidad_del_comparativo(
    item: comprometido.Item, origenes
) -> tuple[str, Decimal | None, int | None]:
    """La unidad (nombre, factor y unidad de compra) más usada en lo por pedir, contando juntas las
    del mismo nombre; en un empate, la que se contó primero. De un nombre con varios factores,
    el de hoy de su unidad de compra que le aplica al item (`Item.le_aplica`), aunque ningún
    renglón lo traiga; si ninguna le aplica, la del renglón más usado. La del item, sin unidad de
    compra, si no hay nada por pedir."""
    if not origenes:
        return item.unidad, item.factor, None
    por_nombre = defaultdict(list)
    for o in origenes:
        por_nombre[unidades.normalizado(o.unidad)].append(o)
    del_nombre = max(por_nombre.values(), key=len)
    usadas = Counter((o.unidad, o.factor, o.unidad_de_compra_id) for o in del_nombre)
    nombre, factor, unidad_de_compra_id = usadas.most_common(1)[0][0]
    if len({o.factor for o in del_nombre}) > 1:
        # La de hoy es la unidad de compra del nombre que le aplica al item, en cualquier renglón:
        # si el nombre junta otra que ya no aplica (su unidad de Opus cambió), no importa cuál
        # se cuente primero.
        la_que_aplica = next(
            (o.unidad_de_compra for o in del_nombre if item.le_aplica(o.unidad_de_compra)), None
        )
        if la_que_aplica is not None:
            return nombre, la_que_aplica.factor, la_que_aplica.pk
    return nombre, factor, unidad_de_compra_id
