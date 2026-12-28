"""Devolución a proveedor: material ya recibido de un pedido que regresa al proveedor.

    devolver(quien, recepcion, cantidades, *, motivo, token=None) -> DevolucionAProveedor
        # con .regresos (lo que contestó `comprometido.regresar`: lo que volvió y lo que cubría
        # el excedente) y .de_mas ([(renglón de pedido, cantidad)]: lo que era de más)
    formulario(recepcion) -> doble_envio.Formulario   # Devolver de la recepción, en el registro
                                                      # común de formularios ya enviados
    devuelto(recepcion) -> {renglon_de_recepcion_pk: Decimal}   # en la unidad del renglón de pedido
    queda(recibido, ya_devuelto) -> Decimal   # lo que aún se puede devolver: el tope (el máx)
    repartir(quedan, cantidad) -> cantidades  # lo escrito para un insumo, en orden inverso
    DevolucionRechazada                                          # mensaje para el usuario

`cantidades` = {RenglonDeRecepcion: cantidad en la unidad del renglón de pedido}; los renglones
sin cantidad (o en 0) no se devuelven. De cada renglón de recepción se devuelve a lo más lo que
llegó en ella menos lo ya devuelto.

Devolver se escribe por insumo del pedido (spec #667, ADR 0027): `repartir` reparte lo escrito
para un insumo entre sus renglones de la recepción que no llegaron directo al frente, en orden
inverso (`compras.reparto`): empieza por el último renglón en el orden del reparto, así que lo
devuelto vuelve a quedar por pedir en un solo lote. El tope es lo que queda del insumo en la
recepción, con el mismo mensaje que el de un renglón.

El formulario de Devolver lleva el token del registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032). El formulario es Devolver de la recepción (`formulario`): su
segundo envío lleva a la recepción, así que no se anota la devolución. Con token, devolver lo
aparta justo después del candado del pedido: si ese formulario ya registró su devolución (doble
toque, reenvío del celular, «Atrás»), lanza `doble_envio.YaSeEnvio` sin registrar otra, aunque lo
escrito ya no cupiera; un segundo envío a la vez espera al primero en el pedido y se entera. El
token que apartó otro formulario (Devolver de otra recepción, el pedido nuevo; solo llega mandado
a mano) lanza `doble_envio.Caduco`, sin registrar nada. Una devolución rechazada no deja apartado
el token. Sin token no aparta nada.

Lo que sale del almacén en cada parte se convierte a unidad de Opus por acumulados (el valor
`almacen.unidades.Cantidad`, con lo ya devuelto del renglón de recepción en `despues_de`, igual
que la entrada): la última parte saca exactamente lo que entró menos lo que ya salió.

Lo devuelto de una requisición sale del almacén al costo promedio (`almacen.libro`, sin
partida: no se carga a ningún frente); lo de la bolsa no estaba en el almacén. Lo que llegó
**directo al frente** (#45) no está en el almacén ni se le dio salida: no se devuelve (se
rechaza el renglón y no se registra nada). Luego vuelve a quedar por pedir en su requisición o
artículo de la bolsa, salvo lo que consume el excedente del pedido, y deja de contar en el
pedido: baja su importe y lo por facturar; lo ya facturado se sigue debiendo hasta que llega el
egreso del proveedor (`compras.por_pagar`, ADR 0029). Lo hace `comprometido.regresar`, todo el
lote al final, después de las salidas y dentro de la unidad de trabajo del almacén, que se abre de
entrada con todos los insumos (los candados de los insumos antes que los de los orígenes, ADR
0010), como en el cierre con faltante. Lo que ya salió del almacén no se devuelve: el error del
almacén (`libro.MovimientoRechazado`, con el insumo y la causa) llega tal cual a quien llama.
Lo que llegó **de más** (más de lo que sigue pedido) nunca se pidió: devolverlo no cambia el
pedido. Se cuenta por insumo del pedido, con todos sus renglones juntos (`_separar`): si el
proveedor repuso lo malo en otro viaje, la reposición pudo acreditarse a otro lote, y devolver lo
malo desde su recepción no lo vuelve a pedir. Se devuelve de pedidos emitidos o cerrados; un
pedido cerrado sigue cerrado (lo devuelto se vuelve a pedir en otro pedido). Quién puede lo decide
la vista (`EDITAR_ALMACEN` o `EDITAR_PEDIDOS`).

La devolución que entrega `devolver` trae, además, lo que pasó con lo pedido, para que Devolver
lo diga (`lo_que_volvio`): en `regresos`, lo que contestó `comprometido.regresar` (por renglón
de pedido, lo que dejó de contar y lo que volvió a su origen; lo demás cubría el excedente del
pedido), y en `de_mas`, lo que era de más de lo pedido, que no pasa por regresar: [(renglón de
pedido, cantidad)], solo los que tienen algo.
"""

import uuid
from collections.abc import Iterable
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from almacen import libro, unidades
from almacen.models import TipoDeDocumento
from compras import comprometido, pedidos, recepciones, reparto
from compras.insumo_del_pedido import CARGADO_PARA_CONTAR, insumos_para_contar
from compras.models import (
    DevolucionAProveedor,
    EstadoDePedido,
    Recepcion,
    RenglonDeDevolucion,
    RenglonDePedido,
    RenglonDeRecepcion,
)
from cuentas import doble_envio

CERO = Decimal(0)
_SE_DEVUELVEN = (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)


class DevolucionRechazada(Exception):
    """La devolución no se puede registrar; el mensaje es para quien lo intentó."""


@transaction.atomic
def devolver(
    quien,
    recepcion: Recepcion,
    cantidades: dict[RenglonDeRecepcion, Decimal],
    *,
    motivo: str,
    token: uuid.UUID | None = None,
) -> DevolucionAProveedor:
    """Registra lo que se devuelve al proveedor de una recepción (ver el docstring del módulo).
    `token`: el de Devolver de la recepción; si ese formulario ya registró su devolución,
    `doble_envio.YaSeEnvio`, y si el token es de otro formulario, `doble_envio.Caduco`, sin
    registrar nada. La devolución trae `regresos` y `de_mas`: lo que pasó con lo pedido."""
    pedido = recepcion.pedido
    pedidos.bloquear(pedido)
    doble_envio.apartar(token, formulario(recepcion), quien)
    if pedido.estado not in _SE_DEVUELVEN:
        raise DevolucionRechazada(
            f"El {pedido} está {pedido.get_estado_display().lower()}: no se devuelve."
        )
    motivo = (motivo or "").strip()
    if not motivo:
        raise DevolucionRechazada("Anota el motivo de la devolución.")
    ya_devuelto = devuelto(recepcion)
    salen = _validar(recepcion, cantidades, ya_devuelto)

    de_pedido = {
        renglon.pk: renglon
        for renglon in RenglonDePedido.objects.filter(pedido=pedido).select_related(
            *CARGADO_PARA_CONTAR
        )
    }
    lo_de_mas, a_regresar = _separar(
        de_pedido.values(),
        recepciones.recibido(pedido),
        {recibido.renglon_id: cantidad for recibido, cantidad in salen},
    )
    sus_insumos = [de_pedido[recibido.renglon_id].insumo for recibido, _ in salen]
    with libro.unidad_de_trabajo(sus_insumos) as trabajo:
        devolucion = DevolucionAProveedor.objects.create(
            recepcion=recepcion, motivo=motivo, devuelta_por=quien
        )
        for recibido, cantidad in salen:
            renglon_de_devolucion = RenglonDeDevolucion.objects.create(
                devolucion=devolucion, renglon=recibido, cantidad=cantidad
            )
            renglon = de_pedido[recibido.renglon_id]
            if renglon.insumo is not None:  # lo de la bolsa no es de un insumo
                unidades.anotar(
                    renglon.insumo, TipoDeDocumento.DEVOLUCION_A_PROVEEDOR, renglon.unidad_de_compra
                )
            sale = _sale(renglon, cantidad, antes=ya_devuelto.get(recibido.pk, CERO))
            # 0 si la parte es tan chica que no alcanza a moverse en unidad de Opus.
            if sale is not None and sale.en_opus:
                trabajo.salida(renglon.insumo, sale, origen=renglon_de_devolucion, quien=quien)
        # Los orígenes después de los insumos (ADR 0010), dentro de la unidad: sus candados los
        # toma `regresar`.
        devolucion.regresos = comprometido.regresar(a_regresar)
    devolucion.de_mas = lo_de_mas
    return devolucion


type _Partes = list[tuple[RenglonDePedido, Decimal]]


def _separar(
    renglones: Iterable[RenglonDePedido],
    llegado: dict[int, Decimal],
    devueltas: dict[int, Decimal],
) -> tuple[_Partes, _Partes]:
    """De lo que se devuelve, lo que era de más de lo pedido y lo que regresa (deja de contar en el
    pedido): ([(renglón, de más)], [(renglón, regresa)]), solo los que tienen algo. `renglones`:
    todos los del pedido; `llegado`: lo recibido de cada uno antes de esta devolución
    (`recepciones.recibido`); `devueltas`: lo que se devuelve de cada uno, en el orden del
    reparto.

    Lo de más se cuenta por insumo del pedido (ADR 0027): lo recibido de todos sus renglones menos
    lo que sigue pedido de ellos. Lo demás regresa, y nunca de un renglón más de lo que le va a
    faltar por recibir: primero de los devueltos, del último al primero y a lo más lo devuelto de
    cada uno; lo que no quepa ahí, de los otros renglones del insumo a los que les falta, porque lo
    de más que cubría su falta es lo que ahora se va."""
    lo_de_mas, a_regresar = [], []
    lugar = {pk: i for i, pk in enumerate(devueltas)}
    for insumo in insumos_para_contar(renglones):
        devueltos = sorted(
            (r for r in insumo.renglones if r.pk in devueltas), key=lambda r: lugar[r.pk]
        )
        if not devueltos:
            continue
        sale = sum((devueltas[r.pk] for r in devueltos), CERO)
        sobra = sum((llegado.get(r.pk, CERO) for r in insumo.renglones), CERO) - insumo.sigue_pedido
        de_mas = min(sale, max(sobra, CERO))

        va_a_faltar = {
            r.pk: max(r.comprometida - llegado.get(r.pk, CERO) + devueltas.get(r.pk, CERO), CERO)
            for r in insumo.renglones
        }
        regresa = dict.fromkeys(va_a_faltar, CERO)
        queda = sale - de_mas
        for renglon, tope in [
            *((r, min(devueltas[r.pk], va_a_faltar[r.pk])) for r in reversed(devueltos)),
            *((r, va_a_faltar[r.pk]) for r in reversed(insumo.renglones)),
        ]:
            toca = min(queda, tope - regresa[renglon.pk])
            regresa[renglon.pk] += toca
            queda -= toca
        a_regresar += [(r, regresa[r.pk]) for r in insumo.renglones if regresa[r.pk] > 0]

        for renglon in devueltos:
            suyo = min(de_mas, max(devueltas[renglon.pk] - regresa[renglon.pk], CERO))
            de_mas -= suyo
            if suyo > 0:
                lo_de_mas.append((renglon, suyo))
    return lo_de_mas, a_regresar


# La clase del formulario de Devolver al proveedor en el registro común de formularios ya
# enviados. La migración que copió los tokens de las devoluciones al registro escribe la misma.
DEVOLUCION_A_PROVEEDOR = "devolución a proveedor"


def formulario(recepcion: Recepcion) -> doble_envio.Formulario:
    """El formulario de Devolver al proveedor de `recepcion`, en el registro común de formularios
    ya enviados: su segundo envío lleva a la recepción."""
    return doble_envio.Formulario(DEVOLUCION_A_PROVEEDOR, recepcion.pk)


def devuelto(recepcion: Recepcion) -> dict[int, Decimal]:
    """Lo ya devuelto de cada renglón de la recepción (solo los que tienen algo)."""
    filas = (
        RenglonDeDevolucion.objects.filter(renglon__recepcion=recepcion)
        .values("renglon")
        .annotate(total=Sum("cantidad"))
        .order_by()
    )
    return {fila["renglon"]: fila["total"] for fila in filas}


def queda(recibido: RenglonDeRecepcion, ya_devuelto: dict[int, Decimal]) -> Decimal:
    """Lo que aún se puede devolver de un renglón de la recepción: lo que llegó en ella menos lo
    ya devuelto (`devuelto(recepcion)`), en la unidad del renglón de pedido."""
    return recibido.cantidad - ya_devuelto.get(recibido.pk, CERO)


def repartir(
    quedan: list[tuple[RenglonDeRecepcion, Decimal]], cantidad: Decimal
) -> dict[RenglonDeRecepcion, Decimal]:
    """`cantidad` de un insumo repartida en orden inverso entre sus renglones de la recepción:
    `quedan` son los que llegaron al almacén, con lo que queda por devolver de cada uno, en el
    orden del reparto. Regresa las `cantidades` de `devolver` (sin los que quedan en cero).
    `DevolucionRechazada` si es más de lo que queda entre todos."""
    se_puede = sum((queda for _, queda in quedan), CERO)
    if cantidad > se_puede:
        raise DevolucionRechazada(_solo_quedan(quedan[0][0], se_puede))
    return {r: toca for r, toca in reparto.en_orden_inverso(cantidad, quedan) if toca > 0}


def _solo_quedan(recibido: RenglonDeRecepcion, se_puede: Decimal) -> str:
    return (
        f"De «{recibido.renglon.descripcion}» en esta recepción solo quedan "
        f"{se_puede.normalize():f} {recibido.renglon.unidad} por devolver."
    )


def _sale(renglon: RenglonDePedido, cantidad: Decimal, *, antes: Decimal):
    """Lo que sale del almacén al devolver `cantidad` cuando ya se habían devuelto `antes` del
    mismo renglón de recepción (los dos en la unidad del renglón de pedido), por acumulados.
    None si es de la bolsa (no estaba en el almacén)."""
    if not comprometido.origen_del_pedido(renglon.origen).entra_al_almacen:
        return None
    return unidades.Cantidad(cantidad, renglon.su_unidad, despues_de=antes)


def _validar(
    recepcion: Recepcion, cantidades, ya_devuelto: dict[int, Decimal]
) -> list[tuple[RenglonDeRecepcion, Decimal]]:
    salen = []
    for recibido, cantidad in cantidades.items():
        descripcion = recibido.renglon.descripcion
        if recibido.recepcion_id != recepcion.pk:
            raise DevolucionRechazada(f"«{descripcion}» no es de esta recepción.")
        if cantidad is None or cantidad == 0:
            continue
        if cantidad < 0:
            raise DevolucionRechazada(f"La cantidad de «{descripcion}» no puede ser negativa.")
        if recibido.directo_al_frente:
            raise DevolucionRechazada(
                f"«{descripcion}» llegó directo al frente: no está en el almacén, así que no se "
                "devuelve al proveedor desde esta recepción."
            )
        se_puede = queda(recibido, ya_devuelto)
        if cantidad > se_puede:
            raise DevolucionRechazada(_solo_quedan(recibido, se_puede))
        salen.append((recibido, cantidad))
    if not salen:
        raise DevolucionRechazada("Anota cuánto se devuelve de al menos un insumo.")
    return salen
