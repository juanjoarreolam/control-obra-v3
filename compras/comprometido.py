"""Lo comprometido del origen del pedido: lo que de cada renglón de requisición y de cada
artículo de la bolsa quedó en pedidos y lo que falta por pedir.

    apartar(renglones)   # los renglones de pedido recién creados dejan de estar por pedir
    regresar(lote) -> [Regreso]   # [(renglón de pedido, cantidad)] vuelve a quedar por pedir;
                                  # contesta, por renglón, cuánto dejó de contar y cuánto volvió
    ComprometidoRechazado   # no se pudo apartar; el mensaje es para quien lo intentó
    de_la_bolsa(obra) -> Decimal   # el importe pedido contra la bolsa (`bolsa.COMPROMETIDO`)
    de_la_bolsa_por_articulo(obra) -> {articulo_pk: Decimal}   # el mismo, por artículo
    origen_del_pedido(fila) -> OrigenDelPedido   # el adapter de un renglón de requisición o
                                                 # de un artículo de la bolsa
    llave_del_insumo(renglon) -> tuple   # la misma en los renglones de un insumo del pedido
    item(fila) -> Item       # el adapter de su item del comparativo (insumo o artículo)
    NoSeCotiza               # el item no se cotiza, o no en esa unidad (`Item`)

Por lotes y en términos de renglón de pedido. **Recibe el pedido ya bloqueado**: el candado del
pedido lo toma quien lo opera (`pedidos.bloquear`; al crearlo, el INSERT), y por eso aquí no se
bloquean los renglones de pedido. Quien crea el pedido le pasa a `apartar` todos sus renglones,
ya guardados; quien lo rechaza o cancela le pasa a `regresar` lo que sigue pedido de cada uno,
quien lo cierra con faltante, lo que no llegó, y quien le devuelve al proveedor, lo devuelto.
Las dos toman los candados de los orígenes en el orden del ADR 0010: las requisiciones por pk
(`requisiciones.bloquear_requisiciones`), después sus renglones por pk y al final los artículos
de la bolsa por pk (los dos son orígenes del pedido; ninguno arrastra la obra). El ciclo de vida
de la requisición (enviar, cancelar, rechazar, su estado) sigue en `requisiciones` y el del
artículo (pedir, cancelar, rechazar) en `bolsa`, que bloquean en el mismo orden; lo pedido de
sus orígenes solo lo mueve este module.

Cada origen tiene su adapter: el renglón de requisición convierte entre la unidad del renglón
de pedido y la suya con el valor `almacen.unidades.Cantidad` (lo que se regresa por partes, por
acumulados) y su requisición recalcula su estado; el artículo de la bolsa se pide en su propia
unidad. Un resto que es residuo de redondeo (`almacen.unidades`: un solo umbral, relativo a la
magnitud) no cuenta: lo pedido que cubre lo que falta salvo un residuo deja el origen `PEDIDO`
(entre dos unidades: `Cantidad.es_residuo_frente_a`), y lo que sigue pedido que es residuo
queda en cero al regresar; lo que quedaría por pedir que es residuo tampoco vuelve (se pidieron
744.0000008333 piezas y llegaron 744: el renglón sigue `PEDIDO`). En un renglón de requisición la
magnitud es siempre la cantidad del renglón, porque el error de convertir se acumula sobre todo él:
lo pedido de más o de menos y lo que queda por pedir al apartar, y lo que sigue pedido y lo que
vuelve al regresar, se juzgan frente a ella. Lo por pedir se pasa a la unidad de la cotización sin
ese resto (`por_pedir_en`).
Quien teclea el número redondo en otra unidad (1 500 rollos de 0.6666666667 m para 1 000 m, de
una vez o en varios pedidos) cubre lo que falta, y regresar esos rollos, juntos o por partes,
deja el renglón como estaba: todo por pedir y nada pedido. El artículo de la bolsa no convierte:
su residuo es una milmillonésima.

Un renglón de pedido con excedente del pedido (spec #78) aparta solo su cantidad menos su
excedente, y eso debe completar lo que falta (el origen queda `PEDIDO`): lo de más pasa solo si
es exactamente el excedente que declara el renglón. Al regresar, lo que deja de contar en el
renglón consume primero su excedente y después lo que apartó: a su origen solo vuelve lo que pasa
del excedente (por acumulados), así que lo que vuelve a quedar por pedir nunca pasa de lo
requisitado. Se pidieron 2.703 de 2.5, llegaron 2.6 y se cerró con faltante: deja de contar 0.103
y no vuelve nada.

Apartar más de lo que falta es un rechazo (`ComprometidoRechazado`). Regresar más de lo que
sigue pedido, o a un origen que ya no está vivo, es un invariante roto (quien regresa toma la
cantidad del propio pedido y un origen con algo pedido no se cancela ni se rechaza): truena con
`ValueError`, no es un mensaje para nadie.

Quien trabaja con orígenes del pedido sin saber de qué tipo son (`pedidos`) le pregunta a su
`OrigenDelPedido`: su clave para formularios, obra, descripción, unidad, factor, lo por pedir,
su item del comparativo y cómo lo apunta un renglón de pedido. El comparativo agrupa los
orígenes del pedido por ese item y le pregunta a su `Item` (`item`, que también sirve con un
item sin nada por pedir) en qué unidad y con qué costo de Opus se compara y cómo lo apuntan una
cotización, una elección y sus orígenes del pedido; `cotizaciones` le pregunta si se cotiza y
su renglón de cotización. El tipo solo se pregunta aquí, en
`origen_del_pedido` y en `item`.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from almacen.cifras import cifra, exacta
from almacen.models import UnidadDeCompra
from almacen.unidades import OPUS, Cantidad, NoLeAplica, Unidad, al_reabrir, aplica, es_residuo
from compras import requisiciones
from compras.models import (
    PEDIDOS_VIGENTES,
    VIVOS,
    ArticuloDeLaBolsa,
    BolsaDelArticulo,
    EstadoDeRenglon,
    RenglonDeCotizacion,
    RenglonDePedido,
    RenglonDeRequisicion,
    es_requisitable,
)
from presupuesto.models import Insumo

CERO = Decimal(0)


class ComprometidoRechazado(Exception):
    """No se pudo apartar lo pedido de un origen; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class Regreso:
    """Lo que `regresar` hizo con un renglón de pedido, en su unidad: cuánto dejó de contar en el
    pedido y, de eso, cuánto volvió a quedar por pedir en su origen (`vuelta_al_origen` antes y
    después). La diferencia es lo que consumió su excedente del pedido: dejó de contar, pero no
    volvió.

    renglon          # el RenglonDePedido, releído
    dejo_de_contar   # lo que regresó en esta llamada (la suma, si el lote lo trae dos veces)
    volvio           # de eso, lo que volvió a su origen
    """

    renglon: RenglonDePedido
    dejo_de_contar: Decimal
    volvio: Decimal


@dataclass(frozen=True)
class OrigenDelPedido:
    """Un origen del pedido visto sin su tipo. Lo da `origen_del_pedido`; cada tipo tiene su
    adapter.

    fila                  # el renglón de requisición o el artículo de la bolsa
    clave                 # «r<pk>» o «a<pk>», única entre los dos tipos (formularios)
    obra_id, descripcion
    unidad, factor        # la suya; el factor a la unidad de Opus (None en la bolsa)
    unidad_de_compra_id   # con la que se capturó (None en la de Opus y en la bolsa)
    unidad_de_compra      # la misma, con su nombre y su factor de hoy (None donde no hay)
    por_pedir             # en su unidad
    insumo_id             # el de Opus (None en la bolsa)
    unidad_de_opus        # la del insumo (en la bolsa, la del artículo)
    item                  # lo que se cotiza: el insumo, o el propio artículo de la bolsa
    clave_en_su_presupuesto   # (pk del presupuesto de su partida, clave de su insumo): dónde
                              # está su costo de Opus (`presupuesto.costos_de_opus`); None en
                              # la bolsa
    compromete_la_bolsa   # pedirlo cuenta contra la bolsa de la obra (no el de indirectos)
    entra_al_almacen      # lo que llega de él entra al libro (no un artículo de cualquiera de
                          # las dos bolsas: no es de Opus)
    referencia            # de dónde viene, para quien pide: «R-1 · <cargado a> · faltan 3
                          # bulto», «B-1 · bolsa de la obra» o «B-2 · bolsa de indirectos»
    en_el_pedido          # cómo lo apunta un renglón de pedido ({campo: fila})
    por_pedir_en(unidad)  # lo por pedir en otra `almacen.unidades.Unidad` (None en la bolsa)
    factor_en_el_pedido(factor)   # el que guarda su renglón de pedido (None en la bolsa)
    """

    fila: RenglonDeRequisicion | ArticuloDeLaBolsa


def origen_del_pedido(fila: RenglonDeRequisicion | ArticuloDeLaBolsa) -> OrigenDelPedido:
    """El adapter de un renglón de requisición o de un artículo de la bolsa."""
    if isinstance(fila, ArticuloDeLaBolsa):
        return _DeLaBolsa(fila)
    if isinstance(fila, RenglonDeRequisicion):
        return _DeRequisicion(fila)
    raise TypeError(f"{fila!r} no es un origen del pedido.")


def llave_del_insumo(renglon) -> tuple:
    """Lo que comparten los renglones de un pedido, o de una propuesta, que son el mismo insumo del
    pedido (ADR 0027): insumo, unidad (su nombre y su factor), precio y tasa de IVA. Un artículo
    de la bolsa es su propio insumo del pedido."""
    origen = origen_del_pedido(renglon.origen)
    if origen.insumo_id is None:
        return (origen.clave,)
    return (origen.insumo_id, renglon.su_unidad, renglon.precio, renglon.tasa_de_iva)


@dataclass(frozen=True)
class Item:
    """El item del comparativo (`OrigenDelPedido.item`) visto sin su tipo. Lo da `item`.

    fila             # el insumo, o el artículo de la bolsa
    es_de_la_bolsa
    unidad, factor   # la de Opus y su factor, 1 (en la bolsa, la del artículo y None)
    costo            # de Opus, por esa unidad (None en la bolsa)
    llave            # cómo lo apuntan una cotización y una elección ({campo: fila})
    en_las_requisiciones   # cómo lo apuntan sus renglones de requisición ({campo: valor};
                           # None en la bolsa)
    en_la_bolsa            # cómo lo apuntan sus artículos de la bolsa, él mismo ({campo:
                           # valor}; None en un insumo)
    en(unidad, factor) -> Unidad | None      # la unidad del comparativo (None en la bolsa)
    le_aplica(unidad_de_compra | None) -> bool   # si se cotiza en ella (nunca en la bolsa)
    costo_en(unidad) -> Decimal | None       # el costo de Opus en esa unidad (None en la bolsa)
    precio_en(cotizado, unidad) -> Decimal   # el precio de un renglón de cotización en ella
    por_que_no_se_cotiza   # None si se cotiza; si no, por qué (el artículo de la bolsa
                           # cancelado o rechazado, el insumo que ya no se requisita)
    renglon_de_cotizacion(precio, unidad, registrado=None) -> RenglonDeCotizacion
        # sin guardar ni cotización; el artículo de la bolsa en su unidad (`unidad=None`) y el
        # insumo en la de Opus (`None`) o en una `UnidadDeCompra` suya. `registrado`, el renglón
        # que se corrige: la unidad que ya tenía, por su pk, se acepta aunque haya dejado de
        # aplicar, con el nombre y el factor guardados en él (ADR 0019). Lo que no se cotiza, o
        # en esa unidad, es `NoSeCotiza`; su mensaje es para quien lo capturó.

    Iguales si son el mismo insumo o el mismo artículo: sirven de llave.
    """

    fila: Insumo | ArticuloDeLaBolsa


class NoSeCotiza(Exception):
    """El item no se cotiza, o no en esa unidad; el mensaje es para quien lo capturó."""


def item(fila: Insumo | ArticuloDeLaBolsa) -> Item:
    """El adapter del item de un renglón de requisición (su insumo) o de un artículo de la
    bolsa (él mismo)."""
    if isinstance(fila, ArticuloDeLaBolsa):
        return _ArticuloComoItem(fila)
    if isinstance(fila, Insumo):
        return _Insumo(fila)
    raise TypeError(f"{fila!r} no es un item del comparativo.")


@transaction.atomic
def apartar(renglones: list[RenglonDePedido]) -> None:
    """Lo pedido en esos renglones de pedido deja de estar por pedir en sus orígenes: cada
    renglón de requisición o artículo de la bolsa queda `PEDIDO` cuando ya no le falta nada, y
    las requisiciones pasan a parcialmente pedidas o atendidas. Un renglón con excedente del
    pedido (spec #78) aparta solo su cantidad menos su excedente, que debe completar lo que falta.
    Se rechaza todo si algún origen no está por pedir, le falta menos de lo que se aparta o, con
    excedente, no queda completo. El pedido de los renglones ya está bloqueado por quien lo opera
    (`pedidos.bloquear`, o porque lo acaba de crear)."""
    origenes = _bloquear_origenes(renglones)
    for renglon in renglones:
        origenes[renglon.pk]._apartar(renglon)
    _recalcular(origenes.values())


@transaction.atomic
def regresar(lote: list[tuple[RenglonDePedido, Decimal]]) -> list[Regreso]:
    """Cada `cantidad` (en la unidad de su renglón de pedido) deja de contar en el pedido (baja
    su importe, su saldo por pagar y lo comprometido de la bolsa) y vuelve a quedar por pedir en
    su origen, salvo lo que consume el excedente del renglón (`vuelta_al_origen`); las
    requisiciones regresan a enviadas o parcialmente pedidas. Si el lote trae dos veces el mismo
    renglón de pedido, suma. El pedido de los renglones ya está bloqueado por quien lo opera
    (`pedidos.bloquear`); `ValueError` si algo rompe el invariante.

    Contesta lo que hizo (`Regreso`): un renglón de pedido por cada uno del lote, en el orden en
    que llegan y una vez aunque llegue dos veces, con lo que dejó de contar y lo que volvió a su
    origen. Sale de lo ya leído y escrito aquí (`regresada` y `vuelta_al_origen` antes y
    después), sin otra cuenta ni otra consulta."""
    origenes = _bloquear_origenes([renglon for renglon, _ in lote])
    releidos = {}
    antes = {}  # por renglón: (`regresada`, `vuelta_al_origen`) al releerlo
    for renglon, cantidad in lote:
        if renglon.pk not in releidos:
            renglon.refresh_from_db()
            releidos[renglon.pk] = renglon
            antes[renglon.pk] = (renglon.regresada, renglon.vuelta_al_origen)
        renglon = releidos[renglon.pk]
        if cantidad <= 0 or cantidad > renglon.comprometida:
            raise ValueError(
                f"De «{renglon.descripcion}» del {renglon.pedido} solo siguen pedidos "
                f"{renglon.comprometida.normalize():f} {renglon.unidad}: no se regresan {cantidad}."
            )
        ya_vuelto = renglon.vuelta_al_origen
        renglon.regresada += cantidad
        renglon.save(update_fields=["regresada"])
        if (vuelve := renglon.vuelta_al_origen - ya_vuelto) > 0:
            origenes[renglon.pk]._regresar(renglon, vuelve, antes=ya_vuelto)
    _recalcular(origenes.values())
    return [
        Regreso(
            renglon,
            dejo_de_contar=renglon.regresada - antes[pk][0],
            volvio=renglon.vuelta_al_origen - antes[pk][1],
        )
        for pk, renglon in releidos.items()
    ]


def _bloquear_origenes(renglones: list[RenglonDePedido]) -> dict[int, OrigenDelPedido]:
    """Los candados de los orígenes de esos renglones de pedido en el orden del ADR 0010:
    requisiciones, sus renglones y al final los artículos de la bolsa, cada uno por pk. Da, por
    pk de cada renglón de pedido, el adapter de su origen ya bloqueado y releído (la misma fila
    si dos renglones apuntan al mismo origen)."""
    de_requisicion = _bloquear_renglones(
        [r.renglon_de_requisicion for r in renglones if r.renglon_de_requisicion_id]
    )
    de_la_bolsa = _bloquear_articulos([r.articulo for r in renglones if r.articulo_id])
    return {
        r.pk: _DeLaBolsa(de_la_bolsa[r.articulo_id])
        if r.articulo_id
        else _DeRequisicion(de_requisicion[r.renglon_de_requisicion_id])
        for r in renglones
    }


def _recalcular(origenes) -> None:
    """Cada requisición tocada recalcula su estado una vez, en orden de pk."""
    tocadas = {r.pk: r for o in origenes for r in o._requisiciones}
    for pk in sorted(tocadas):
        requisiciones.recalcular_estado(tocadas[pk])


# Renglón de requisición


class _DeRequisicion(OrigenDelPedido):
    compromete_la_bolsa = False
    entra_al_almacen = True

    @property
    def clave(self) -> str:
        return f"r{self.fila.pk}"

    @property
    def obra_id(self) -> int:
        return self.fila.requisicion.obra_id

    @property
    def descripcion(self) -> str:
        return self.fila.insumo.descripcion

    @property
    def unidad(self) -> str:
        return self.fila.unidad

    @property
    def factor(self) -> Decimal:
        return self.fila.factor

    @property
    def unidad_de_compra_id(self) -> int | None:
        return self.fila.unidad_de_compra_id

    @property
    def unidad_de_compra(self) -> UnidadDeCompra | None:
        return self.fila.unidad_de_compra

    @property
    def por_pedir(self) -> Decimal:
        return self.fila.por_pedir

    @property
    def insumo_id(self) -> int:
        return self.fila.insumo_id

    @property
    def unidad_de_opus(self) -> str:
        return self.fila.insumo.unidad

    @property
    def item(self):
        return self.fila.insumo

    @property
    def clave_en_su_presupuesto(self) -> tuple[int, str]:
        return self.fila.partida.presupuesto_id, self.fila.insumo.clave

    @property
    def referencia(self) -> str:
        return (
            f"{self.fila.requisicion.folio} · {self.fila.cargado_a} · "
            f"faltan {cifra(self.por_pedir)} {self.unidad}"
        )

    @property
    def en_el_pedido(self) -> dict:
        return {"renglon_de_requisicion": self.fila}

    def por_pedir_en(self, unidad: Unidad) -> Decimal:
        """Sin el resto de convertir (`Cantidad.lo_mas_corto_en`), juzgado frente a la cantidad del
        renglón, como al apartar: es la cifra que guarda el pedido y contra la que se recibe."""
        return Cantidad(self.por_pedir, self.fila.su_unidad).lo_mas_corto_en(
            unidad, magnitud=self.fila.cantidad
        )

    def factor_en_el_pedido(self, factor: Decimal) -> Decimal:
        return factor

    @property
    def _requisiciones(self) -> tuple:
        return (self.fila.requisicion,)

    def _apartar(self, renglon: RenglonDePedido) -> None:
        _apartar_renglon(
            self.fila,
            Cantidad(renglon.apartada, renglon.su_unidad),
            con_excedente=renglon.excedente > 0,
        )

    def _regresar(self, renglon: RenglonDePedido, cantidad: Decimal, *, antes: Decimal) -> None:
        regresa = Cantidad(cantidad, renglon.su_unidad, despues_de=antes)  # por acumulados
        _regresar_renglon(self.fila, regresa)


class _Insumo(Item):
    """El item de un renglón de requisición: se compara en la unidad de Opus."""

    es_de_la_bolsa = False
    factor = OPUS.factor
    en_la_bolsa = None

    @property
    def unidad(self) -> str:
        return self.fila.unidad

    @property
    def costo(self) -> Decimal:
        return self.fila.costo

    @property
    def llave(self) -> dict:
        return {"insumo": self.fila}

    @property
    def en_las_requisiciones(self) -> dict:
        return {"insumo": self.fila}

    def en(self, unidad: str, factor: Decimal) -> Unidad:
        return Unidad(unidad, factor)

    def le_aplica(self, unidad: UnidadDeCompra | None) -> bool:
        return unidad is not None and aplica(unidad, self.fila)

    def costo_en(self, unidad: Unidad) -> Decimal:
        return unidad.costo_desde_opus(self.costo)

    def precio_en(self, cotizado: RenglonDeCotizacion, unidad: Unidad) -> Decimal:
        return cotizado.su_unidad.costo_en(cotizado.precio, unidad)

    @property
    def por_que_no_se_cotiza(self) -> str | None:
        if not es_requisitable(self.fila):
            return f"«{self.fila}» no se requisita."
        return None

    def renglon_de_cotizacion(
        self,
        precio: Decimal,
        unidad: UnidadDeCompra | None,
        registrado: RenglonDeCotizacion | None = None,
    ) -> RenglonDeCotizacion:
        if self.por_que_no_se_cotiza:
            raise NoSeCotiza(self.por_que_no_se_cotiza)
        try:
            en = al_reabrir(unidad, self.fila, registrado)
        except NoLeAplica as error:
            raise NoSeCotiza(f"«{unidad.nombre}» no es una unidad de «{self.fila}».") from error
        return RenglonDeCotizacion(
            insumo=self.fila,
            unidad_de_compra=unidad,
            unidad=en.nombre_en(self.fila),
            factor=en.factor,
            precio=precio,
        )


def _bloquear_renglones(origenes: list[RenglonDeRequisicion]) -> dict[int, RenglonDeRequisicion]:
    """Toma los candados de las requisiciones de esos renglones (por pk) y después los de los
    renglones (por pk), y los relee. Solo sus filas (`of`): el orden por omisión del renglón pasa
    por la requisición y la obra."""
    if not origenes:
        return {}
    requisiciones.bloquear_requisiciones(o.requisicion_id for o in origenes)
    pks = sorted({o.pk for o in origenes})
    en_orden = RenglonDeRequisicion.objects.select_for_update(of=("self",)).filter(pk__in=pks)
    list(en_orden.order_by("pk").values_list("pk", flat=True))
    for origen in origenes:
        origen.refresh_from_db()
    return {o.pk: o for o in origenes}


def _apartar_renglon(
    origen: RenglonDeRequisicion, pedida: Cantidad, *, con_excedente: bool
) -> None:
    """`pedida` (en la unidad del renglón de pedido, sin su excedente) quedó en un pedido. Lo
    que falta se compara en la unidad del pedido (en la que se redondeó la propuesta): si lo
    cubre, salvo un residuo de convertir entre las dos unidades, queda `PEDIDO`; si falta, sigue
    por pedir. Un solo umbral, relativo a la cantidad del renglón: lo pedido de más o de menos y
    lo que queda por pedir son residuo frente a ella (el último rollo de varios pedidos cubre lo
    que falta). Un renglón de pedido `con_excedente` debe dejarlo `PEDIDO`: el excedente solo
    va sobre todo lo que falta."""
    if origen.estado != EstadoDeRenglon.POR_PEDIR or origen.requisicion.sin_enviar:
        raise ComprometidoRechazado(f"«{origen.insumo}» de {origen.requisicion} no está por pedir.")
    suya, del_pedido = origen.su_unidad, pedida.unidad
    falta = Cantidad(origen.por_pedir, suya).convertida_a(del_pedido)
    resto = Cantidad(pedida.cantidad - falta, del_pedido)  # de más (> 0) o lo que falta (< 0)
    renglon = Cantidad(origen.cantidad, suya).convertida_a(del_pedido)
    cubre = resto.es_residuo_frente_a(suya, magnitud=renglon)
    if pedida.cantidad <= 0 or (resto.cantidad > 0 and not cubre):
        raise ComprometidoRechazado(
            f"De «{origen.insumo}» de {origen.requisicion} solo faltan por pedir "
            f"{exacta(origen.por_pedir)} {origen.unidad}."
        )
    origen.cantidad_pedida = min(
        origen.cantidad_pedida + pedida.convertida_a(suya), origen.cantidad
    )
    queda = Cantidad(origen.por_pedir, suya)
    if cubre or queda.es_residuo_frente_a(del_pedido, magnitud=origen.cantidad):
        origen.cantidad_pedida = origen.cantidad
        origen.estado = EstadoDeRenglon.PEDIDO
    elif con_excedente:
        raise _sin_completar(f"«{origen.insumo}» de {origen.requisicion}")
    origen.save(update_fields=["cantidad_pedida", "estado"])


def _sin_completar(origen: str) -> ComprometidoRechazado:
    return ComprometidoRechazado(
        f"De {origen} se pide un excedente sin completar lo por pedir: el excedente solo va "
        "sobre todo lo que falta."
    )


def _regresar_renglon(origen: RenglonDeRequisicion, regresa: Cantidad) -> None:
    """`regresa` (en la unidad del renglón de pedido, por acumulados) vuelve a quedar por pedir;
    lo que sigue pedido que es residuo de convertir entre las dos unidades queda en cero, y si lo
    que queda por pedir es solo ese residuo, no vuelve: el renglón queda `PEDIDO`. Un solo
    umbral, relativo a la cantidad del renglón: los dos se juzgan frente a ella
    (3 000 piezas de 0.3333333333 m regresan 999.9999999 de 1 000 m, juntas o por partes)."""
    if origen.estado not in VIVOS:
        raise ValueError(f"«{origen.insumo}» de {origen.requisicion} ya no está vivo.")
    suya = origen.su_unidad

    def es_resto(cantidad: Decimal) -> bool:
        return Cantidad(cantidad, suya).es_residuo_frente_a(
            regresa.unidad, magnitud=origen.cantidad
        )

    pedida = origen.cantidad_pedida - regresa.convertida_a(suya)
    if pedida <= 0 or es_resto(pedida):
        pedida = CERO
    elif es_resto(origen.cantidad - pedida):
        pedida = origen.cantidad
    origen.cantidad_pedida = pedida
    origen.estado = EstadoDeRenglon.POR_PEDIR if origen.por_pedir > 0 else EstadoDeRenglon.PEDIDO
    origen.save(update_fields=["cantidad_pedida", "estado"])


# Artículo de la bolsa


class _DeLaBolsa(OrigenDelPedido):
    """Sin insumo de Opus: su unidad es la del artículo y no tiene factor. El de indirectos no
    compromete la bolsa de la obra."""

    entra_al_almacen = False
    factor = None
    unidad_de_compra_id = None
    unidad_de_compra = None
    insumo_id = None
    clave_en_su_presupuesto = None
    _requisiciones = ()

    @property
    def compromete_la_bolsa(self) -> bool:
        return not self.fila.de_indirectos

    @property
    def clave(self) -> str:
        return f"a{self.fila.pk}"

    @property
    def obra_id(self) -> int:
        return self.fila.obra_id

    @property
    def descripcion(self) -> str:
        return self.fila.descripcion

    @property
    def unidad(self) -> str:
        return self.fila.unidad

    @property
    def por_pedir(self) -> Decimal:
        return self.fila.por_pedir

    @property
    def unidad_de_opus(self) -> str:
        return self.fila.unidad

    @property
    def item(self) -> ArticuloDeLaBolsa:
        return self.fila

    @property
    def referencia(self) -> str:
        return self.fila.con_su_bolsa

    @property
    def en_el_pedido(self) -> dict:
        return {"articulo": self.fila}

    def por_pedir_en(self, unidad: None) -> Decimal:
        return self.por_pedir

    def factor_en_el_pedido(self, factor: Decimal) -> None:
        return None

    def _apartar(self, renglon: RenglonDePedido) -> None:
        _apartar_articulo(self.fila, renglon.apartada, con_excedente=renglon.excedente > 0)

    def _regresar(self, renglon: RenglonDePedido, cantidad: Decimal, *, antes: Decimal) -> None:
        _regresar_articulo(self.fila, cantidad)


class _ArticuloComoItem(Item):
    """El artículo de la bolsa es su propio item: se compara en su unidad, sin costo de Opus."""

    es_de_la_bolsa = True
    factor = None
    costo = None
    en_las_requisiciones = None

    @property
    def unidad(self) -> str:
        return self.fila.unidad

    @property
    def llave(self) -> dict:
        return {"articulo": self.fila}

    @property
    def en_la_bolsa(self) -> dict:
        return {"pk": self.fila.pk}

    def en(self, unidad: str, factor: None) -> None:
        return None

    def le_aplica(self, unidad: UnidadDeCompra | None) -> bool:
        return False

    def costo_en(self, unidad) -> None:
        return None

    def precio_en(self, cotizado: RenglonDeCotizacion, unidad: None) -> Decimal:
        return cotizado.precio

    @property
    def por_que_no_se_cotiza(self) -> str | None:
        if self.fila.estado in (EstadoDeRenglon.CANCELADO, EstadoDeRenglon.RECHAZADO):
            return f"{self.fila} está {self.fila.get_estado_display().lower()}."
        return None

    def renglon_de_cotizacion(
        self, precio: Decimal, unidad: None, registrado: RenglonDeCotizacion | None = None
    ) -> RenglonDeCotizacion:
        if unidad is not None:
            raise NoSeCotiza(f"«{self.fila}» se cotiza en {self.fila.unidad}.")
        if self.por_que_no_se_cotiza:
            raise NoSeCotiza(self.por_que_no_se_cotiza)
        return RenglonDeCotizacion(articulo=self.fila, unidad=self.fila.unidad, precio=precio)


def _bloquear_articulos(articulos: list[ArticuloDeLaBolsa]) -> dict[int, ArticuloDeLaBolsa]:
    """Toma los candados de esos artículos (por pk) y los relee. Solo sus filas (`of`): el orden
    por omisión del artículo pasa por la obra."""
    if not articulos:
        return {}
    pks = sorted({a.pk for a in articulos})
    en_orden = ArticuloDeLaBolsa.objects.select_for_update(of=("self",)).filter(pk__in=pks)
    list(en_orden.order_by("pk").values_list("pk", flat=True))
    for articulo in articulos:
        articulo.refresh_from_db()
    return {a.pk: a for a in articulos}


def _apartar_articulo(
    articulo: ArticuloDeLaBolsa, cantidad: Decimal, *, con_excedente: bool
) -> None:
    """`cantidad` (en la unidad del artículo, sin el excedente) quedó en un pedido. Cuando ya
    no falta nada queda `PEDIDO`; si falta, sigue por pedir, salvo `con_excedente`: se
    rechaza."""
    if articulo.estado != EstadoDeRenglon.POR_PEDIR:
        raise ComprometidoRechazado(f"{articulo} no está por pedir.")
    de_mas = cantidad - articulo.por_pedir
    if cantidad <= 0 or (de_mas > 0 and not es_residuo(de_mas)):
        raise ComprometidoRechazado(
            f"De {articulo} solo faltan por pedir {articulo.por_pedir.normalize():f} "
            f"{articulo.unidad}."
        )
    articulo.cantidad_pedida = min(articulo.cantidad_pedida + cantidad, articulo.cantidad)
    if es_residuo(articulo.por_pedir):
        articulo.cantidad_pedida = articulo.cantidad
        articulo.estado = EstadoDeRenglon.PEDIDO
    elif con_excedente:
        raise _sin_completar(str(articulo))
    articulo.save(update_fields=["cantidad_pedida", "estado"])


def de_la_bolsa(obra) -> Decimal:
    """Lo comprometido contra la bolsa de la obra: el subtotal sin IVA de los renglones de sus
    artículos en pedidos vigentes; los de indirectos no cuentan. Es la fuente «pedidos» de
    `bolsa.COMPROMETIDO` (la registra `compras.apps`)."""
    return sum(de_la_bolsa_por_articulo(obra).values(), CERO)


def de_la_bolsa_por_articulo(obra, *, bolsa: str = BolsaDelArticulo.OBRA) -> dict[int, Decimal]:
    """Lo mismo, por pk del artículo (solo los que están en pedidos vigentes). Cada renglón se
    redondea a centavos como en su pedido, así que suma lo mismo. Con `bolsa` de indirectos, lo
    pedido de sus artículos, que no compromete nada. Una consulta."""
    renglones = RenglonDePedido.objects.filter(
        pedido__obra=obra,
        pedido__estado__in=PEDIDOS_VIGENTES,
        articulo__bolsa=bolsa,
    )
    por_articulo: dict[int, Decimal] = {}
    for renglon in renglones:
        por_articulo[renglon.articulo_id] = (
            por_articulo.get(renglon.articulo_id, CERO) + renglon.subtotal
        )
    return por_articulo


def _regresar_articulo(articulo: ArticuloDeLaBolsa, cantidad: Decimal) -> None:
    """`cantidad` (en la unidad del artículo) vuelve a quedar por pedir."""
    if articulo.estado not in VIVOS:
        raise ValueError(f"{articulo} ya no está vivo.")
    pedida = articulo.cantidad_pedida - cantidad
    articulo.cantidad_pedida = pedida if pedida > 0 and not es_residuo(pedida) else CERO
    if articulo.por_pedir > 0:
        articulo.estado = EstadoDeRenglon.POR_PEDIR
    articulo.save(update_fields=["cantidad_pedida", "estado"])
