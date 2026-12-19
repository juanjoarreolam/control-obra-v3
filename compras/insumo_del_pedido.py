"""El insumo del pedido (spec #667, ADR 0027): los renglones de un pedido, o de una propuesta,
que comparten insumo, unidad, precio y tasa de IVA, leídos juntos. Es solo una lectura: en la
base sigue un renglón de pedido por renglón de requisición.

    insumos_del_pedido(renglones) -> list[InsumoDelPedido]
    InsumoDelPedido.renglones   # los suyos, en el orden del reparto (`compras.reparto`)
    InsumoDelPedido.lotes       # por lote y partida (`LoteDelPedido`, `PartidaDelPedido`)
    insumos_para_contar(renglones) -> list[InsumoDelPedido]   # los mismos, sin leer el árbol
    lineas_de_varios(pedidos) -> {pedido_pk: LineasDelPedido}   # las líneas de cada pedido, con
                                                    # lo recibido neto, en consultas fijas

`renglones` son los `RenglonDePedido` de un pedido o los `pedidos.Renglon` de una propuesta
(`pedidos.propuesta`): de cada uno se lee `origen` (el renglón de requisición o el artículo de
la bolsa), `descripcion`, `unidad`, `su_unidad`, `precio`, `tasa_de_iva` y `cantidad`; para el
excedente del pedido (spec #78), `excedente` y `motivo_del_excedente` y, para el SKU (spec #86),
`sku`.

- Se juntan los que comparten insumo, unidad (su nombre y su factor), precio y tasa de IVA. En
  la propuesta todos los de un insumo los comparten, porque salen de la misma cotización; un
  pedido viejo con dos tasas o dos precios para el mismo insumo da dos insumos del pedido.
- Un artículo de la bolsa es su propio insumo del pedido, con un solo renglón.
- La lista va por la clave del insumo, como `compras.por_insumo`; dos del mismo insumo, en el
  orden de su primer renglón. Los de la bolsa van al final, por folio.
- Los renglones de cada uno van en el orden del reparto: el folio de la requisición, de la más
  antigua a la más nueva, y en ella el orden del árbol, el lote y luego el concepto
  (`por_insumo.lugar_en_el_arbol`), aunque se hayan capturado en otro orden.
- Por lote y partida (spec #745), `lotes`: sus lotes en el orden del árbol y, en cada uno, sus
  partidas de control en el orden del árbol, cada una con sus renglones en el orden del reparto.
  El pedido no separa por requisición: el mismo lugar en dos requisiciones es una partida con dos
  renglones. El lote es el del renglón de requisición y se nombra como en la requisición por
  insumo (`compras.por_insumo`): lo sin lote de un presupuesto es un lote, con el nombre del
  presupuesto si no tiene lotes y «Fuera de los lotes» si los tiene. La partida es su posición,
  con la retirada aparte. Sale del mismo lugar en el árbol que el orden, sin consultas nuevas.

Cada insumo del pedido es una línea del pedido (glosario), y de un pedido da tres cantidades
(spec #129), todas en `unidad`:

- Lo emitido (`emitido`, que es `cantidad`): lo pedido al emitir, sumado por sus renglones.
- Lo que sigue pedido (`sigue_pedido`): por cada renglón, lo emitido menos lo que dejó de contar
  (faltante al cerrar, devolución, cancelación: `RenglonDePedido.regresada`), sumado. Resta todo
  lo que dejó de contar, también lo que consumió el excedente del pedido y no volvió a quedar por
  pedir. Su importe sin IVA (`importe_que_sigue_pedido`) va al centavo por renglón, con la
  mitad hacia arriba, como el subtotal del pedido, y la línea suma esos importes. Las dos solo
  tienen sentido en los renglones de un pedido, no en los de una propuesta.
- Lo recibido neto (`recibido_neto`): lo recibido menos lo devuelto al proveedor, sumado por sus
  renglones y sus recepciones. Solo lo trae `lineas_de_varios`, que lo lee; en las demás queda
  en None.

`lineas_de_varios` lee las líneas de varios pedidos a la vez (`LineasDelPedido`: las de
`insumos_del_pedido`, con `recibido_neto`) y, de cada pedido, si tuvo recepciones: por su
existencia y no por el monto, porque lo recibido neto da 0 tanto sin recepciones como con todo
devuelto. Lo hace en un número fijo de consultas, sin importar cuántos pedidos ni renglones.

Para pocas consultas, los renglones traen cargados su origen con su requisición, su insumo, su
partida (con su presupuesto) y su lote; el orden del árbol se lee en unas cuantas consultas para
todos, como en `por_insumo`.

`insumos_para_contar` es para quien solo los cuenta y los nombra, pedido por pedido (Pendientes,
spec #693): los junta igual y los da en el mismo orden de la lista, pero sin leer el árbol, que
haría crecer las consultas con los pedidos. Por eso sus renglones van en el orden en que llegan
(no en el del reparto), dos del mismo insumo van en el orden de su primer renglón tal como llega,
y no traen `lotes`, `cuantos_lotes` ni `cuantas_partidas` (quedan en None). Sus renglones solo
necesitan traer cargado `CARGADO_PARA_CONTAR`.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal

from compras import recepciones
from compras.comprometido import origen_del_pedido
from compras.models import ArticuloDeLaBolsa, Pedido, Recepcion, RenglonDePedido
from compras.por_insumo import lugar_en_el_arbol
from presupuesto import vigente
from presupuesto.models import con_su_agrupador

CERO = Decimal(0)


@dataclass(frozen=True)
class PartidaDelPedido:
    """Una partida de control (su posición) en un lote de un insumo del pedido, con los renglones
    que van a ella en el orden del reparto: el mismo lugar en dos requisiciones son dos renglones,
    primero el de la más antigua. `clave`: su posición (`por_insumo.LugarEnElArbol`). Su nombre
    en dos partes, como `por_insumo.EnPartida`: `agrupador` (vacío si no lleva) y `propio`
    (con su «· retirada»)."""

    clave: tuple
    agrupador: str
    propio: str
    renglones: tuple

    @property
    def nombre(self) -> str:
        """Sus dos partes juntas, «MURO N1 › Malla» (`presupuesto.models.con_su_agrupador`)."""
        return con_su_agrupador(self.agrupador, self.propio)

    @property
    def cantidad(self) -> Decimal:
        return sum((r.cantidad for r in self.renglones), CERO)


@dataclass(frozen=True)
class LoteDelPedido:
    """Un lote de un insumo del pedido (o lo sin lote de un presupuesto) con sus partidas, en el
    orden del árbol. `clave` y `nombre`, los de `por_insumo.EnLote`. Con su `etiqueta` y su
    `cuenta` (cuántas partidas) para su banda de grupo (`templates/_banda_de_grupo.html`) en las
    dos pantallas del pedido."""

    clave: str
    nombre: str
    partidas: tuple[PartidaDelPedido, ...]

    @property
    def etiqueta(self) -> str:
        return self.nombre

    @property
    def cuenta(self) -> int:
        return len(self.partidas)

    @property
    def renglones(self) -> list:
        return [renglon for partida in self.partidas for renglon in partida.renglones]

    @property
    def cantidad(self) -> Decimal:
        return sum((p.cantidad for p in self.partidas), CERO)


# Lo que `insumos_para_contar` lee de cada `RenglonDePedido` además de sus campos: para su
# `select_related`.
CARGADO_PARA_CONTAR = ("renglon_de_requisicion__insumo", "articulo")


@dataclass(frozen=True)
class InsumoDelPedido:
    """Los renglones de un pedido (o de una propuesta) que comparten insumo, unidad, precio y
    tasa de IVA, en el orden del reparto.

    insumo        # el de Opus (None en la bolsa)
    articulo      # el de la bolsa (None en un insumo)
    clave         # «r<pk>» o «a<pk>» del origen del pedido de menor pk entre los suyos: única
                  # en el pedido y fija, no depende del orden del árbol (spec #842)
    item          # lo que se cotiza: el de Opus o el artículo de la bolsa (`OrigenDelPedido.item`)
    descripcion, unidad, su_unidad, precio, tasa_de_iva   # las de todos sus renglones
    cantidad      # la suma de `cantidad` de sus renglones, en `unidad`
    emitido       # lo mismo: lo pedido al emitir
    sigue_pedido  # lo emitido menos lo que dejó de contar, por renglón, sumado
    importe_que_sigue_pedido   # su importe sin IVA, al centavo por renglón, sumado
    recibido_neto # lo recibido menos lo devuelto al proveedor; None si no se leyó
                  # (solo lo lee `lineas_de_varios`)
    excedente     # su excedente del pedido (spec #78): la suma del de sus renglones, en `unidad`
    motivo_del_excedente   # el de su primer renglón con excedente; vacío sin él
    vigencia_vencida   # la de la cotización de su primer renglón que se venció
                  # (`RenglonDePedido.vigencia_con_que_se_pidio`); None si ninguna. Solo en los
                  # renglones de un pedido
    sku           # el de su primer renglón (el mismo en todos, spec #86); vacío si no lleva
    origenes      # el origen de cada renglón, en el mismo orden
    requisiciones # las de sus renglones, de la más antigua a la más nueva y sin repetir;
                  # vacío en la bolsa
    folios        # los de `requisiciones`
    lotes         # sus `LoteDelPedido` en el orden del árbol; None si no se leyeron
                  # (en la bolsa y en `insumos_para_contar`)
    cuantos_lotes, cuantas_partidas   # como la requisición por insumo; None si no se contaron

    `cuantos_lotes` y `cuantas_partidas` cuentan como `compras.por_insumo`: un lote por lote
    cargado (lo sin lote de un presupuesto es uno) y una partida por posición, con la retirada
    aparte. Salen de `lotes`, que sale del lugar de sus renglones en el árbol, sin consultas
    nuevas.
    """

    renglones: tuple
    lotes: tuple[LoteDelPedido, ...] | None = None
    recibido_neto: Decimal | None = None

    @property
    def cuantos_lotes(self) -> int | None:
        return None if self.lotes is None else len(self.lotes)

    @property
    def cuantas_partidas(self) -> int | None:
        if self.lotes is None:
            return None
        return len({partida.clave for lote in self.lotes for partida in lote.partidas})

    @property
    def _primero(self):
        return self.renglones[0]

    @property
    def es_de_la_bolsa(self) -> bool:
        return isinstance(self._primero.origen, ArticuloDeLaBolsa)

    @property
    def insumo(self):
        return None if self.es_de_la_bolsa else self._primero.origen.insumo

    @property
    def articulo(self) -> ArticuloDeLaBolsa | None:
        return self._primero.origen if self.es_de_la_bolsa else None

    @property
    def clave(self) -> str:
        """La del origen del pedido de menor pk entre los de sus renglones: un dato fijo de sus
        renglones, que no depende del orden del reparto (spec #842). Así no cambia al publicarse
        una versión que retira o reordena el lote de su primer renglón con Recibir o Devolver
        abierto."""
        return origen_del_pedido(min(self.origenes, key=lambda origen: origen.pk)).clave

    @property
    def item(self):
        return origen_del_pedido(self._primero.origen).item

    @property
    def descripcion(self) -> str:
        return self._primero.descripcion

    @property
    def unidad(self) -> str:
        return self._primero.unidad

    @property
    def su_unidad(self):
        return self._primero.su_unidad

    @property
    def precio(self) -> Decimal:
        return self._primero.precio

    @property
    def tasa_de_iva(self) -> int:
        return self._primero.tasa_de_iva

    @property
    def cantidad(self) -> Decimal:
        return sum((r.cantidad for r in self.renglones), CERO)

    @property
    def emitido(self) -> Decimal:
        """Lo pedido al emitir: `cantidad`."""
        return self.cantidad

    @property
    def sigue_pedido(self) -> Decimal:
        """Lo emitido menos lo que dejó de contar en el pedido (`RenglonDePedido.comprometida`),
        sumado por sus renglones. Solo en los renglones de un pedido."""
        return sum((r.comprometida for r in self.renglones), CERO)

    @property
    def importe_que_sigue_pedido(self) -> Decimal:
        """El importe sin IVA de lo que sigue pedido: el de cada renglón al centavo, con la mitad
        hacia arriba (`RenglonDePedido.subtotal`), sumado. Solo en los renglones de un pedido."""
        return sum((r.subtotal for r in self.renglones), CERO)

    @property
    def excedente(self) -> Decimal:
        """Lo que se pidió por encima de lo por pedir de sus renglones (spec #78): la suma de la
        parte de cada uno, en `unidad`; cero si no lleva."""
        return sum((r.excedente for r in self.renglones), CERO)

    @property
    def motivo_del_excedente(self) -> str:
        """Por qué se pidió de más: el motivo de su primer renglón con excedente (el mismo en
        todos los que lo llevan, `pedidos.crear`); vacío sin excedente."""
        return next((r.motivo_del_excedente for r in self.renglones if r.excedente), "")

    @property
    def vigencia_vencida(self) -> datetime.date | None:
        """La vigencia de la cotización con que se pidió, si ya pasó (la del primero de sus
        renglones que la tenga vencida, `RenglonDePedido.cotizacion_vencida`)."""
        return next(
            (r.vigencia_con_que_se_pidio for r in self.renglones if r.cotizacion_vencida), None
        )

    @property
    def sku(self) -> str:
        """El SKU del proveedor (spec #86): el de su primer renglón, el mismo en todos los suyos;
        vacío si no lleva."""
        return self._primero.sku

    @property
    def origenes(self) -> list:
        return [r.origen for r in self.renglones]

    @property
    def requisiciones(self) -> tuple:
        """Las requisiciones de sus renglones, de la más antigua a la más nueva y sin repetir (sus
        renglones van en el orden del reparto); ninguna en un artículo de la bolsa."""
        if self.es_de_la_bolsa:
            return ()
        return tuple(
            {origen.requisicion_id: origen.requisicion for origen in self.origenes}.values()
        )

    @property
    def folios(self) -> tuple[str, ...]:
        """Los folios de `requisiciones`, en su orden."""
        return tuple(requisicion.folio for requisicion in self.requisiciones)


def insumos_del_pedido(renglones) -> list[InsumoDelPedido]:
    de_requisicion, de_la_bolsa = _separar(renglones)
    return _del_pedido(
        de_requisicion, de_la_bolsa, lugar_en_el_arbol([r.origen for r in de_requisicion])
    )


def _del_pedido(de_requisicion: list, de_la_bolsa: list, lugar: dict) -> list[InsumoDelPedido]:
    """`insumos_del_pedido` con el lugar en el árbol ya leído (de estos renglones o de más)."""

    def en_orden(renglon) -> tuple:
        origen = renglon.origen
        return (origen.requisicion.numero, lugar[origen.pk].orden, origen.pk)

    juntos = _juntar(sorted(de_requisicion, key=en_orden))
    return _en_la_lista(
        [InsumoDelPedido(tuple(suyos), _por_lote(suyos, lugar)) for suyos in juntos], de_la_bolsa
    )


def _por_lote(suyos: list, lugar: dict) -> tuple[LoteDelPedido, ...]:
    """Los renglones de un insumo del pedido (ya en el orden del reparto) por lote y, en cada
    lote, por partida, ambos en el orden del árbol; los de una partida en un lote quedan en el
    orden del reparto (`sorted` es estable)."""
    por_lote: dict[str, dict[tuple, list]] = {}
    nombres: dict[str, str] = {}
    for renglon in sorted(suyos, key=lambda r: lugar[r.origen.pk].orden):
        donde = lugar[renglon.origen.pk]
        nombres.setdefault(donde.clave_del_lote, donde.nombre_del_lote)
        partidas = por_lote.setdefault(donde.clave_del_lote, {})
        partidas.setdefault(donde.clave_de_la_partida, []).append(renglon)

    def partida(renglones: list) -> PartidaDelPedido:
        donde = lugar[renglones[0].origen.pk]
        return PartidaDelPedido(
            donde.clave_de_la_partida, donde.agrupador, donde.propio, tuple(renglones)
        )

    return tuple(
        LoteDelPedido(
            clave, nombres[clave], tuple(partida(renglones) for renglones in partidas.values())
        )
        for clave, partidas in por_lote.items()
    )


def insumos_para_contar(renglones) -> list[InsumoDelPedido]:
    """Los mismos insumos del pedido que `insumos_del_pedido`, en el mismo orden de la lista, sin
    leer el árbol: sus renglones en el orden en que llegan y sin `cuantos_lotes` ni
    `cuantas_partidas` (ver el docstring del módulo)."""
    de_requisicion, de_la_bolsa = _separar(renglones)
    return _en_la_lista(
        [InsumoDelPedido(tuple(suyos)) for suyos in _juntar(de_requisicion)], de_la_bolsa
    )


def _separar(renglones) -> tuple[list, list]:
    """Los de requisición y los de la bolsa."""
    renglones = list(renglones)
    de_la_bolsa = [r for r in renglones if isinstance(r.origen, ArticuloDeLaBolsa)]
    de_requisicion = [r for r in renglones if not isinstance(r.origen, ArticuloDeLaBolsa)]
    return de_requisicion, de_la_bolsa


def _juntar(de_requisicion: list) -> list[list]:
    """Los renglones que comparten insumo, unidad (su nombre y su factor), precio y tasa de IVA,
    cada grupo en el orden en que llegan y los grupos en el orden de su primer renglón."""
    juntos: dict[tuple, list] = {}
    for renglon in de_requisicion:
        llave = (
            renglon.origen.insumo_id,
            renglon.su_unidad,
            renglon.precio,
            renglon.tasa_de_iva,
        )
        juntos.setdefault(llave, []).append(renglon)
    return list(juntos.values())


def _en_la_lista(de_insumos: list[InsumoDelPedido], de_la_bolsa: list) -> list[InsumoDelPedido]:
    """Los insumos por clave y, al final, cada artículo de la bolsa por folio."""
    # `sorted` es estable: dos del mismo insumo quedan en el orden de su primer renglón.
    por_clave = sorted(de_insumos, key=lambda insumo: insumo.insumo.clave)
    articulos = [
        InsumoDelPedido((renglon,))
        for renglon in sorted(de_la_bolsa, key=lambda r: r.origen.numero)
    ]
    return por_clave + articulos


@dataclass(frozen=True)
class LineasDelPedido:
    """Las líneas de un pedido (`insumos_del_pedido`, con `recibido_neto`) y si tuvo recepciones:
    por su existencia, aunque se haya devuelto todo lo recibido."""

    lineas: list[InsumoDelPedido]
    tuvo_recepciones: bool


def lineas_de_varios(pedidos: Iterable[Pedido]) -> dict[int, LineasDelPedido]:
    """Las líneas de cada uno de `pedidos`, por su pk, con lo recibido neto de cada una
    (`recepciones.recibido_de_varios`, sumado por sus renglones) y si el pedido tuvo recepciones.
    En un número fijo de consultas: los renglones de todos, el árbol de todos a la vez, lo
    recibido y lo devuelto, y qué pedidos tienen recepciones."""
    pks = [pedido.pk for pedido in pedidos]
    renglones = list(
        RenglonDePedido.objects.filter(pedido__in=pks)
        .select_related(
            "renglon_de_requisicion__requisicion",
            "renglon_de_requisicion__insumo",
            *vigente.para_nombrar(
                partida="renglon_de_requisicion__partida", lote="renglon_de_requisicion__lote"
            ),
            "articulo",
        )
        .order_by("pk")
    )
    de_requisicion, _ = _separar(renglones)
    lugar = lugar_en_el_arbol([r.origen for r in de_requisicion])
    neto = recepciones.recibido_de_varios(pks)
    con_recepciones = set(
        Recepcion.objects.filter(pedido__in=pks).values_list("pedido", flat=True).distinct()
    )
    por_pedido: dict[int, list] = {pk: [] for pk in pks}
    for renglon in renglones:
        por_pedido[renglon.pedido_id].append(renglon)

    def con_lo_recibido(linea: InsumoDelPedido) -> InsumoDelPedido:
        return replace(linea, recibido_neto=sum((neto[r.pk] for r in linea.renglones), CERO))

    def lineas(suyos: list) -> list[InsumoDelPedido]:
        de_requisicion, de_la_bolsa = _separar(suyos)
        return [con_lo_recibido(i) for i in _del_pedido(de_requisicion, de_la_bolsa, lugar)]

    return {
        pk: LineasDelPedido(lineas(suyos), pk in con_recepciones)
        for pk, suyos in por_pedido.items()
    }
