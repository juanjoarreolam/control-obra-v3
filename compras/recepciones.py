"""Recepciones: lo que llega de un pedido emitido, con foto de la remisión, y su cierre.

    recibir(quien, pedido, cantidades, *, ficha_de_la_foto, remision="", nota="",
            directo_al_frente=(), token=None) -> Recepcion
    formulario_de_recibir(pedido) -> doble_envio.Formulario   # Recibir de ese pedido, en el
                                                              # registro común
    cerrar_con_faltante(quien, pedido, motivo="") -> [Regreso]   # lo que no llegó vuelve a
                                                    # quedar por pedir, salvo el excedente
    recibido(pedido) -> {renglon_de_pedido_pk: Decimal}   # en la unidad de cada renglón,
                                                          # menos lo devuelto al proveedor
    recibido_de_varios(pedidos) -> {renglon_de_pedido_pk: Decimal}   # lo mismo, en 2 consultas
    devuelto_al_proveedor(pedido) -> {renglon_de_pedido_pk: Decimal}
    por_recibir(renglones, recibido) -> {renglon_de_pedido_pk: Decimal}   # lo comprometido que
                                                           # no ha llegado, por insumo del pedido
    repartir(faltan, llego) -> cantidades                  # lo que llegó de un insumo, en orden
    sin_recibir(obra) -> {insumo_pk: Decimal}              # lo pedido que no ha llegado, en
                                                           # unidad de Opus (suministros, #216)
    entregas_directas(obra) -> [(PartidaDeControl, Lote | None, [RenglonDeRecepcion])]
    valuado(obra, al) -> Recibido(de_la_bolsa, bolsa_por_dia, indirectos_por_dia)   # sin IVA,
                                                        # al centavo como lo pedido
    valuado_por_articulo(obra, al, bolsa=OBRA) -> {articulo_pk: Decimal}   # lo de los
                                                               # artículos de esa bolsa, igual
    partidas_de_lo_recibido(insumo) -> [PartidaDeControl]   # la salida las propone (#45)
    recibido_al_almacen(insumo) -> {partida_pk: Decimal}    # la referencia de la salida, en
                                                            # unidad de Opus (#677)
    prefijo_de_fotos(pedido) -> str                        # de sus remisiones en el bucket
    TRAS_RECIBIR["…"] = revisar        # revisar(quien, recepcion): lo que otras apps revisan
                                       # tras cada recepción (`pagos`, la bolsa de indirectos)

`cantidades` = {RenglonDePedido: cantidad en su unidad}; los renglones sin cantidad (o en 0) no
llegaron en esta entrega. Se puede recibir **parcial**, y **más** de lo pedido con aviso a quienes
emiten pedidos, igual que una `nota` de lo que llegó distinto.

Lo recibido de una requisición entra al almacén de la obra en la unidad de trabajo del almacén
(`almacen.libro.unidad_de_trabajo`, abierta después de bloquear el pedido, con los insumos de
todo lo que llegó), en la unidad del renglón de pedido (el libro la convierte a la de Opus con
el valor `almacen.unidades.Cantidad`) y al precio sin IVA convertido por el mismo valor a la
unidad de Opus; lo de la bolsa de la obra y lo de indirectos se da por consumido y no entra. Lo
que el almacenista marca **directo al frente** (`directo_al_frente`, renglones de pedido) entra
y sale a la vez al mismo costo (`entrega_directa`), cargado a la partida de control y el lote de
su requisición: no cambia las existencias. Si el almacén rechaza un movimiento, la recepción se
rechaza entera con el error del almacén (`libro.MovimientoRechazado`, que nombra el insumo y la
causa). Cuando todo lo comprometido llegó, el pedido queda **cerrado**; compras también puede
cerrarlo con faltante. Un pedido con recepciones ya no se cancela (`pedidos.cancelar`).

**Foto de la remisión**: la subida se pide para un pedido (`archivos.subida` con
`prefijo_de_fotos(pedido)`), así que su ficha solo sirve para recibir ese pedido, de esa obra, y
solo una vez: la recepción que la usa se queda con la foto.

**El doble envío** lo reconoce el registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032), no la foto: la ficha no hace de token. Con el `token` del
formulario de Recibir, la operación lo aparta para Recibir de ese pedido
(`formulario_de_recibir`) justo después del candado del pedido y anota la recepción antes de
cerrar; si ese formulario ya se envió, lanza `doble_envio.YaSeEnvio` sin registrar nada, y si el
token es de otro formulario, `doble_envio.Caduco`. Un rechazo deshace lo apartado. Sin token (las
siembras, las pruebas de la operación) no aparta nada.
"""

import datetime
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

import archivos
from almacen import libro, unidades
from almacen.cifras import cifra
from almacen.models import TipoDeDocumento
from compras import comprometido, reparto
from compras.acceso import PEDIDOS
from compras.models import (
    BolsaDelArticulo,
    EstadoDePedido,
    Pedido,
    Recepcion,
    RenglonDeDevolucion,
    RenglonDePedido,
    RenglonDeRecepcion,
    importe_al_centavo,
)
from compras.pedidos import bloquear
from cuentas import doble_envio
from cuentas.acciones import Accion
from obras import avisos
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl
from presupuesto.vigente import Cargo

CERO = Decimal(0)

# Lo que otras apps revisan después de cada recepción, por nombre: `revisar(quien, recepcion)`,
# dentro de su transacción. `compras` no conoce a las apps de arriba: `pagos` registra aquí la
# revisión de la bolsa de indirectos, que avisa si lo recibido la deja rebasada (spec #36).
TRAS_RECIBIR: dict[str, Callable[[object, Recepcion], None]] = {}


class RecepcionRechazada(Exception):
    """La recepción o el cierre no se pueden hacer; el mensaje es para quien lo intentó."""


@transaction.atomic
def recibir(
    quien,
    pedido: Pedido,
    cantidades: dict[RenglonDePedido, Decimal],
    *,
    ficha_de_la_foto: str,
    remision: str = "",
    nota: str = "",
    directo_al_frente=(),
    token=None,
) -> Recepcion:
    """Registra una entrega del pedido. La foto de la remisión es obligatoria: `ficha_de_la_foto`
    es la de su subida al bucket (`archivos.subida` con `prefijo_de_fotos(pedido)`), y no debe
    haberse usado en otra recepción. `directo_al_frente`: los renglones de pedido que llegaron
    directo a la obra. `token`: el del formulario de Recibir, si lo hay (`YaSeEnvio` si ya
    registró su recepción, `Caduco` si es de otro formulario). Quién puede lo decide la vista
    (`EDITAR_ALMACEN`)."""
    bloquear(pedido)
    doble_envio.apartar(token, formulario_de_recibir(pedido), quien)
    if pedido.estado != EstadoDePedido.EMITIDO:
        raise RecepcionRechazada(
            f"El {pedido} está {pedido.get_estado_display().lower()}: no se recibe."
        )
    llegaron = _validar(pedido, cantidades)
    directos = {r.pk for r in directo_al_frente}
    _validar_directos(pedido, [r for r, _ in llegaron if r.pk in directos])
    foto = _foto(pedido, ficha_de_la_foto)

    with libro.unidad_de_trabajo([renglon.insumo for renglon, _ in llegaron]) as trabajo:
        faltaban = {renglon.pk: falta for renglon, falta in _con_lo_que_falta(pedido)}
        recepcion = Recepcion.objects.create(
            pedido=pedido,
            foto=foto,
            remision=(remision or "").strip(),
            nota=(nota or "").strip(),
            recibida_por=quien,
        )
        de_mas = []
        for renglon, cantidad in llegaron:
            directo = renglon.pk in directos
            renglon_de_recepcion = RenglonDeRecepcion.objects.create(
                recepcion=recepcion, renglon=renglon, cantidad=cantidad, directo_al_frente=directo
            )
            if renglon.insumo is not None:  # lo de la bolsa no es de un insumo
                unidades.anotar(renglon.insumo, TipoDeDocumento.RECEPCION, renglon.unidad_de_compra)
            unidad = renglon.su_unidad
            if directo:
                trabajo.entrega_directa(
                    renglon.insumo,
                    unidades.Cantidad(cantidad, unidad),
                    costo_unitario=unidad.costo_a_opus(renglon.precio),
                    partida=renglon.renglon_de_requisicion.partida,
                    lote=renglon.renglon_de_requisicion.lote,
                    origen=renglon_de_recepcion,
                    quien=quien,
                )
            elif comprometido.origen_del_pedido(renglon.origen).entra_al_almacen:
                trabajo.entrada(
                    renglon.insumo,
                    unidades.Cantidad(cantidad, unidad),
                    costo_unitario=unidad.costo_a_opus(renglon.precio),
                    origen=renglon_de_recepcion,
                    quien=quien,
                )
            if cantidad > faltaban[renglon.pk]:
                de_mas.append(renglon)

    _avisar_si_difiere(quien, recepcion, de_mas)
    for revisar in TRAS_RECIBIR.values():
        revisar(quien, recepcion)
    if not any(falta for _, falta in _con_lo_que_falta(pedido)):
        _cerrar(quien, pedido, "")
    doble_envio.anotar(token, recepcion.pk)
    return recepcion


# La clase del formulario de Recibir en el registro común de formularios ya enviados.
_RECIBIR = "recibir"


def formulario_de_recibir(pedido: Pedido) -> doble_envio.Formulario:
    """«El formulario» de Recibir de `pedido` en el registro común de formularios ya enviados:
    su segundo envío lleva a la recepción que anotó el primero."""
    return doble_envio.Formulario(_RECIBIR, pedido.pk)


@transaction.atomic
def cerrar_con_faltante(quien, pedido: Pedido, motivo: str = "") -> list[comprometido.Regreso]:
    """Compras da por terminado un pedido emitido que ya tiene recepciones: lo que no llegó
    vuelve a quedar por pedir en su requisición o artículo de la bolsa (`comprometido.regresar`,
    en un solo lote), salvo lo que era excedente del pedido, y deja de contar en el pedido (baja
    su importe y su saldo por pagar). Contesta lo que contestó `comprometido.regresar`: por
    renglón, lo que dejó de contar y lo que de eso volvió a su origen (lo demás era su excedente
    del pedido), para decirlo (`lo_que_volvio`). Quién puede lo decide la vista
    (`EDITAR_PEDIDOS`)."""
    bloquear(pedido)
    if pedido.estado != EstadoDePedido.EMITIDO:
        raise RecepcionRechazada(
            f"El {pedido} está {pedido.get_estado_display().lower()}: no se cierra."
        )
    if not pedido.recepciones.exists():
        raise RecepcionRechazada(f"El {pedido} no tiene recepciones: cancélalo en su lugar.")
    faltantes = [(renglon, falta) for renglon, falta in _con_lo_que_falta(pedido) if falta > 0]
    regresos = comprometido.regresar(faltantes)
    _cerrar(quien, pedido, (motivo or "").strip())
    return regresos


def prefijo_de_fotos(pedido: Pedido) -> str:
    """Dónde van en el bucket las fotos de las remisiones del pedido. La ficha de una subida con
    este prefijo no sirve para recibir otro pedido ni en otra obra."""
    return f"fotos/remisiones/obra-{pedido.obra_id}/pedido-{pedido.pk}/"


def entregas_directas(
    obra,
) -> list[tuple[PartidaDeControl, Lote | None, list[RenglonDeRecepcion]]]:
    """Lo que llegó directo al frente en la obra, agrupado por partida de control y lote: el que
    guarda el renglón de requisición, que no cambia si una versión nueva mueve la partida a
    otro lote (#69). Primero las partidas vigentes en el orden del árbol, al final las
    retiradas; en cada grupo, lo más reciente primero."""
    renglones = (
        RenglonDeRecepcion.objects.filter(recepcion__pedido__obra=obra, directo_al_frente=True)
        .select_related(
            "recepcion__pedido__empresa",
            "recepcion__recibida_por",
            "renglon__renglon_de_requisicion__insumo",
            *vigente.para_nombrar(
                partida="renglon__renglon_de_requisicion__partida",
                lote="renglon__renglon_de_requisicion__lote",
            ),
        )
        .order_by("-recepcion__recibida_en", "-pk")
    )
    grupos: dict[tuple[int, int | None], tuple[PartidaDeControl, Lote | None, list]] = {}
    for renglon in renglones:
        de_requisicion = renglon.renglon.renglon_de_requisicion
        clave = (de_requisicion.partida_id, de_requisicion.lote_id)
        grupos.setdefault(clave, (de_requisicion.partida, de_requisicion.lote, []))[2].append(
            renglon
        )
    presupuestos = vigente.lista_de_presupuestos(obra).en_orden
    partidas = [p for pre in presupuestos for p in vigente.partidas(pre)]
    lotes = [lote for pre in presupuestos for lote in vigente.lotes(pre)]
    orden = {p.pk: i for i, p in enumerate(partidas)}
    orden_de_lotes = {lote.pk: i for i, lote in enumerate(lotes)}

    def posicion(clave):
        partida, lote = clave
        return (
            orden.get(partida, len(orden)),
            partida,
            orden_de_lotes.get(lote, len(orden_de_lotes)),
            lote or 0,
        )

    return [grupos[clave] for clave in sorted(grupos, key=posicion)]


def partidas_de_lo_recibido(insumo) -> list[PartidaDeControl]:
    """Las partidas de control de las requisiciones con que el insumo llegó al almacén (no
    directo al frente), la de la recepción más reciente primero. Para proponerlas en la salida
    (`almacen.salidas.registrar_propuestas`)."""
    pks = (
        _al_almacen(insumo)
        .order_by("-recepcion__recibida_en", "-pk")
        .values_list("renglon__renglon_de_requisicion__partida", flat=True)
    )
    pks = list(dict.fromkeys(pks))
    por_pk = PartidaDeControl.objects.select_related(*vigente.para_nombrar(partida="")).in_bulk(pks)
    return [por_pk[pk] for pk in pks]


def recibido_al_almacen(insumo) -> dict[int, Decimal]:
    """Lo recibido al almacén del insumo para cada partida de control de sus requisiciones (no
    directo al frente), menos lo devuelto al proveedor, en unidad de Opus. La referencia de la
    salida por concepto (`almacen.salidas.registrar_propuestas`)."""
    filas = (
        _al_almacen(insumo)
        .annotate(devuelto=Sum("devoluciones__cantidad"))
        .values_list(
            "renglon__renglon_de_requisicion__partida",
            "cantidad",
            "devuelto",
            "renglon__unidad",
            "renglon__factor",
        )
    )
    por_partida: dict[int, Decimal] = defaultdict(lambda: CERO)
    for partida, cantidad, devuelto, unidad, factor in filas:
        neto = cantidad - (devuelto or CERO)
        por_partida[partida] += unidades.Cantidad(neto, unidades.Unidad(unidad, factor)).en_opus
    return dict(por_partida)


def _al_almacen(insumo):
    """Los renglones de recepción del insumo que llegaron al almacén con una requisición (no
    directo al frente)."""
    return RenglonDeRecepcion.objects.filter(
        renglon__renglon_de_requisicion__insumo=insumo, directo_al_frente=False
    )


def recibido(pedido: Pedido) -> dict[int, Decimal]:
    """Lo recibido de cada renglón del pedido (solo los que tienen algo), en su unidad, menos lo
    que se devolvió al proveedor."""
    filas = (
        RenglonDeRecepcion.objects.filter(renglon__pedido=pedido)
        .values("renglon")
        .annotate(total=Sum("cantidad"))
        .order_by()
    )
    llegado = {fila["renglon"]: fila["total"] for fila in filas}
    for renglon, devuelto in devuelto_al_proveedor(pedido).items():
        llegado[renglon] -= devuelto
    return {renglon: cantidad for renglon, cantidad in llegado.items() if cantidad}


def devuelto_al_proveedor(pedido: Pedido) -> dict[int, Decimal]:
    """Lo devuelto al proveedor de cada renglón del pedido (solo los que tienen algo)."""
    filas = (
        RenglonDeDevolucion.objects.filter(renglon__renglon__pedido=pedido)
        .values("renglon__renglon")
        .annotate(total=Sum("cantidad"))
        .order_by()
    )
    return {fila["renglon__renglon"]: fila["total"] for fila in filas}


def recibido_de_varios(pedidos) -> dict[int, Decimal]:
    """`recibido` de varios pedidos (o sus pk) en dos consultas: lo llegado de cada renglón de
    pedido, en su unidad, menos lo devuelto al proveedor (0 los que no tienen nada)."""
    llegado = defaultdict(
        Decimal,
        RenglonDeRecepcion.objects.filter(renglon__pedido__in=pedidos)
        .values("renglon")
        .annotate(total=Sum("cantidad"))
        .order_by()
        .values_list("renglon", "total"),
    )
    devuelto = (
        RenglonDeDevolucion.objects.filter(renglon__renglon__pedido__in=pedidos)
        .values("renglon__renglon")
        .annotate(total=Sum("cantidad"))
        .order_by()
        .values_list("renglon__renglon", "total")
    )
    for renglon, cantidad in devuelto:
        llegado[renglon] -= cantidad
    return llegado


@dataclass(frozen=True)
class Recibido:
    """Lo recibido de los artículos de la bolsa de la obra y de indirectos de una obra, contado
    como lo pedido (`valuado`): `de_la_bolsa`, lo de la bolsa de la obra, y `bolsa_por_dia`, lo
    mismo por día (de recepción o de devolución), solo los días con algo. Lo de indirectos va
    aparte, por día como el de la bolsa, en `indirectos_por_dia` (lo carga a su bolsa
    `pagos.bolsa_de_indirectos`). Lo de requisición no está: lo valúa el almacén
    (`almacen.libro`), al costo y sin redondear."""

    de_la_bolsa: Decimal
    bolsa_por_dia: dict[datetime.date, Decimal]
    indirectos_por_dia: dict[datetime.date, Decimal]


def valuado(obra, al: datetime.date) -> Recibido:
    """Lo recibido de los artículos de la bolsa de la obra y de los de indirectos (spec #36)
    hasta `al` inclusive, menos lo devuelto al proveedor hasta ese día, contado como lo pedido
    (ADR 0016): de cada renglón del pedido, su cantidad neta acumulada al fin de cada día (lo
    llegado menos lo devuelto, juntos si son del mismo día) a su precio, sin IVA y al centavo
    como el renglón (`importe_al_centavo`), y cada día vale su acumulado menos el del día
    anterior. Así un renglón recibido completo vale su subtotal en cuantas entregas llegue, los
    días suman el total, una semana (la suma de sus días) es su acumulado menos el de la semana
    anterior y un día puede diferir un centavo de su cantidad por el precio. Lo que llegó de más
    cuenta a su precio, sin tope. El día es el local de la recepción o de la devolución. Dos
    consultas."""
    bolsa_por_dia: dict[datetime.date, Decimal] = defaultdict(lambda: CERO)
    indirectos_por_dia: dict[datetime.date, Decimal] = defaultdict(lambda: CERO)
    for neto in _netos(obra, al, BolsaDelArticulo.values):
        de_su_bolsa = bolsa_por_dia if neto.bolsa == BolsaDelArticulo.OBRA else indirectos_por_dia
        acumulado = antes = CERO
        for dia, cantidad in sorted(neto.por_dia.items()):
            acumulado += cantidad
            al_fin_del_dia = importe_al_centavo(acumulado, neto.precio)
            de_su_bolsa[dia] += al_fin_del_dia - antes
            antes = al_fin_del_dia
    return Recibido(
        de_la_bolsa=sum(bolsa_por_dia.values(), CERO),
        bolsa_por_dia=_con_algo(bolsa_por_dia),
        indirectos_por_dia=_con_algo(indirectos_por_dia),
    )


def _con_algo(por_dia: dict[datetime.date, Decimal]) -> dict[datetime.date, Decimal]:
    """Los días con algo, en orden."""
    return {dia: importe for dia, importe in sorted(por_dia.items()) if importe}


def valuado_por_articulo(
    obra, al: datetime.date, *, bolsa: str = BolsaDelArticulo.OBRA
) -> dict[int, Decimal]:
    """Lo recibido de los artículos de `bolsa` hasta `al` inclusive, menos lo devuelto hasta ese
    día, contado como en `valuado` (cada renglón del pedido, su cantidad neta a `al` a su
    precio, sin IVA y al centavo), por pk del artículo (solo los que tienen algo). Con la bolsa
    de la obra suma lo mismo que `valuado(...).de_la_bolsa`; con la de indirectos, lo que ella
    carga (spec #36). Un pedido que junta varios artículos lleva a cada uno lo suyo, y un
    artículo en varios pedidos suma lo de cada renglón. Dos consultas."""
    recibido: dict[int, Decimal] = defaultdict(lambda: CERO)
    for neto in _netos(obra, al, [bolsa]):
        cantidad = sum(neto.por_dia.values(), CERO)
        recibido[neto.articulo_pk] += importe_al_centavo(cantidad, neto.precio)
    return {articulo: importe for articulo, importe in recibido.items() if importe}


@dataclass
class _Neto:
    """Lo llegado menos lo devuelto de un renglón de pedido de un artículo, por día local: lo va
    llenando `_netos`."""

    articulo_pk: int
    bolsa: str
    precio: Decimal
    por_dia: dict[datetime.date, Decimal]


def _netos(obra, al: datetime.date, bolsas: Iterable[str]) -> list[_Neto]:
    """Los renglones de pedido de los artículos de `bolsas` con algo llegado hasta `al`, cada uno
    con lo llegado menos lo devuelto hasta ese día por el día local de la recepción o de la
    devolución. Dos consultas, agrupadas por renglón y día: lo llegado y lo devuelto."""
    netos: dict[int, _Neto] = {}
    # De cada fila, la ruta a su renglón del pedido y a la fecha que le da el día.
    for signo, filas, al_renglon, a_la_fecha in (
        (1, _llegado_hasta(obra, al), "renglon", "recepcion__recibida_en"),
        (-1, _devuelto_hasta(obra, al), "renglon__renglon", "devolucion__devuelta_en"),
    ):
        por_renglon_y_dia = (
            filas.filter(**{f"{al_renglon}__articulo__bolsa__in": bolsas})
            .annotate(dia=TruncDate(a_la_fecha))
            .order_by()
            .values_list(
                al_renglon,
                f"{al_renglon}__articulo",
                f"{al_renglon}__articulo__bolsa",
                f"{al_renglon}__precio",
                "dia",
            )
            .annotate(cantidad_del_dia=Sum("cantidad"))
        )
        for renglon_pk, articulo_pk, bolsa, precio, dia, cantidad in por_renglon_y_dia:
            neto = netos.setdefault(
                renglon_pk, _Neto(articulo_pk, bolsa, precio, defaultdict(lambda: CERO))
            )
            neto.por_dia[dia] += signo * cantidad
    return list(netos.values())


def _llegado_hasta(obra, al: datetime.date):
    return RenglonDeRecepcion.objects.filter(
        recepcion__pedido__obra=obra, recepcion__recibida_en__date__lte=al
    )


def _devuelto_hasta(obra, al: datetime.date):
    return RenglonDeDevolucion.objects.filter(
        renglon__recepcion__pedido__obra=obra, devolucion__devuelta_en__date__lte=al
    )


def por_recibir(
    renglones: Iterable[RenglonDePedido], recibido: Mapping[int, Decimal]
) -> dict[int, Decimal]:
    """Lo comprometido de cada renglón que no ha llegado, por su pk (0 si ya llegó todo o más).
    `renglones`: todos los de su pedido, o los de varios; `recibido`: lo llegado de cada uno
    (`recibido`, `recibido_de_varios`).

    Se cuenta por insumo del pedido (ADR 0027): lo que a un renglón le llegó de más cubre lo que le
    falta a otro del mismo insumo, así que entre todos falta lo pedido menos lo recibido, y nada
    si el insumo está completo. Pasa cuando lo malo se devuelve desde la recepción de un lote y su
    reposición se acreditó a otro."""
    por_insumo: dict[tuple, list[RenglonDePedido]] = defaultdict(list)
    for renglon in sorted(renglones, key=lambda r: r.pk):
        llave = (renglon.pedido_id, comprometido.llave_del_insumo(renglon))
        por_insumo[llave].append(renglon)
    faltan = {}
    for suyos in por_insumo.values():
        sobra = {r.pk: recibido.get(r.pk, CERO) - r.comprometida for r in suyos}
        de_mas = sum((s for s in sobra.values() if s > 0), CERO)
        for renglon in suyos:
            falta = max(-sobra[renglon.pk], CERO)
            cubierto = min(falta, de_mas)
            de_mas -= cubierto
            faltan[renglon.pk] = falta - cubierto
    return faltan


def repartir(
    faltan: list[tuple[RenglonDePedido, Decimal]], llego: Decimal
) -> dict[RenglonDePedido, Decimal]:
    """Lo que llegó de un insumo del pedido, como lo acredita Recibir (ADR 0027): en orden
    (`compras.reparto.en_orden`) entre sus renglones con algo por recibir, y lo de más al último
    de ellos; si ninguno tiene, todo al último. `faltan`: todos sus renglones, en el orden del
    reparto, cada uno con lo que le falta (`por_recibir`). Regresa las `cantidades` de `recibir`,
    sin los que quedan en cero."""
    admiten = [(renglon, falta) for renglon, falta in faltan if falta > 0] or faltan
    return {renglon: toca for renglon, toca in reparto.en_orden(llego, admiten) if toca}


def sin_recibir(obra) -> dict[int, Decimal]:
    """Lo pedido de cada insumo de la obra que no ha llegado, en unidad de Opus, por pk del
    insumo (solo los que tienen algo): `por_recibir` de los renglones de requisición en pedidos
    por autorizar o emitidos. Un pedido cerrado ya no espera nada; lo de la bolsa no es de
    ningún insumo."""
    renglones = list(
        RenglonDePedido.objects.filter(
            pedido__obra=obra,
            pedido__estado__in=(EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.EMITIDO),
            renglon_de_requisicion__isnull=False,
        ).select_related("renglon_de_requisicion")
    )
    llegado = recibido_de_varios({r.pedido_id for r in renglones})
    por_renglon = por_recibir(renglones, llegado)
    faltan: dict[int, Decimal] = defaultdict(Decimal)
    for renglon in renglones:
        if falta := por_renglon[renglon.pk]:
            insumo = renglon.renglon_de_requisicion.insumo_id  # sin leer el insumo
            faltan[insumo] += unidades.Cantidad(falta, renglon.su_unidad).en_opus
    return {insumo: cantidad for insumo, cantidad in faltan.items() if cantidad}


def _foto(pedido: Pedido, ficha: str) -> str:
    """La clave de la foto de la remisión, si la ficha es de una subida para este pedido que
    llegó al bucket y que ninguna recepción ha usado. Va con el pedido bloqueado: dos
    recepciones con la misma ficha se forman en fila y la segunda ve a la primera."""
    try:
        clave = archivos.confirmar(ficha, prefijo_de_fotos(pedido))
    except archivos.AlmacenamientoNoDisponible as error:
        raise RecepcionRechazada(str(error)) from None
    except archivos.ArchivoRechazado as error:
        raise RecepcionRechazada(f"Falta la foto de la remisión. {error}") from None
    if Recepcion.objects.filter(pedido=pedido, foto=clave).exists():
        raise RecepcionRechazada(
            "Esa foto de la remisión ya se usó en otra recepción: toma una nueva."
        )
    return clave


def _validar(pedido: Pedido, cantidades) -> list[tuple[RenglonDePedido, Decimal]]:
    llegaron = []
    for renglon, cantidad in cantidades.items():
        if renglon.pedido_id != pedido.pk:
            raise RecepcionRechazada(f"«{renglon.descripcion}» no es de este pedido.")
        if cantidad is None or cantidad == 0:
            continue
        if cantidad < 0:
            raise RecepcionRechazada(
                f"La cantidad de «{renglon.descripcion}» no puede ser negativa."
            )
        llegaron.append((renglon, cantidad))
    if not llegaron:
        raise RecepcionRechazada("Anota cuánto llegó de al menos un insumo.")
    return llegaron


def _validar_directos(pedido: Pedido, renglones: list[RenglonDePedido]) -> None:
    """Lo directo al frente se carga a la partida y al lote de su requisición (el que guardó
    el renglón): deben admitir cargos."""
    for renglon in renglones:
        if renglon.renglon_de_requisicion_id is None:
            raise RecepcionRechazada(
                f"«{renglon.descripcion}» es de la {renglon.articulo.marca}: no se marca directo "
                "al frente (no entra al almacén)."
            )
    origenes = [r.renglon_de_requisicion for r in renglones]
    cargos = vigente.admite_cargos(pedido.obra_id, [(o.partida, o.lote) for o in origenes])
    for renglon, origen in zip(renglones, origenes, strict=True):
        if cargos[origen.partida, origen.lote] is not Cargo.ADMITE:
            raise RecepcionRechazada(
                f"«{origen.cargado_a}» ya no está en el presupuesto vigente: recibe "
                f"«{renglon.descripcion}» en el almacén y dale salida a otra partida."
            )


def _con_lo_que_falta(pedido: Pedido) -> list[tuple[RenglonDePedido, Decimal]]:
    """Los renglones del pedido, cada uno con lo que le falta por recibir (`por_recibir`)."""
    renglones = list(pedido.renglones.select_related("renglon_de_requisicion", "articulo"))
    faltan = por_recibir(renglones, recibido(pedido))
    return [(renglon, faltan[renglon.pk]) for renglon in renglones]


def _lo_que_va(pedido: Pedido, de_mas: list[RenglonDePedido]) -> list[str]:
    """De cada insumo del pedido de `de_mas`, lo pedido y lo que va recibido entre todos sus
    renglones: «Cemento gris» (se pidieron 15 bulto, van 17)."""
    por_insumo: dict[tuple, list[RenglonDePedido]] = defaultdict(list)
    for renglon in pedido.renglones.select_related("renglon_de_requisicion", "articulo"):
        por_insumo[comprometido.llave_del_insumo(renglon)].append(renglon)
    llegado = recibido(pedido)
    textos = []
    for llave in dict.fromkeys(comprometido.llave_del_insumo(r) for r in de_mas):
        suyos = por_insumo[llave]
        pedidos = sum((r.comprometida for r in suyos), CERO)
        van = sum((llegado.get(r.pk, CERO) for r in suyos), CERO)
        textos.append(
            f"«{suyos[0].descripcion}» (se pidieron {cifra(pedidos)} {suyos[0].unidad}, "
            f"van {cifra(van)})"
        )
    return textos


def _avisar_si_difiere(quien, recepcion: Recepcion, de_mas: list[RenglonDePedido]) -> None:
    pedido = recepcion.pedido
    partes = []
    if de_mas:
        partes.append(f"llegó más de lo pedido de {', '.join(_lo_que_va(pedido, de_mas))}")
    if recepcion.nota:
        partes.append(f"llegó distinto: {recepcion.nota}")
    if partes:
        # El punto final es de la app solo si el texto final es suyo: la nota del almacenista
        # termina como él la escribió.
        final = "" if recepcion.nota else "."
        avisos.avisar(
            pedido.obra,
            f"En la recepción del {pedido} " + "; ".join(partes) + final,
            a_quienes_puedan=[Accion.EDITAR_PEDIDOS],
            de=quien,
            enlace=reverse("compras:pedido", args=[pedido.pk]),
            abre=PEDIDOS.abre,
        )


def _cerrar(quien, pedido: Pedido, motivo: str) -> None:
    pedido.estado = EstadoDePedido.CERRADO
    pedido.motivo = motivo
    pedido.resuelto_por = quien
    pedido.resuelto_en = timezone.now()
    pedido.save(update_fields=["estado", "motivo", "resuelto_por", "resuelto_en"])
