"""Cotizaciones: lo que un proveedor ofrece en una obra, capturado por compras.

    capturar(quien, obra, proveedor, precios, *, fecha=None, condiciones=SIN_CONDICIONES)
    corregir(quien, cotizacion, precios, *, fecha, condiciones, proveedor=None)  # reemplaza
    Precio(item, precio, unidad=None)  # item: Insumo o ArticuloDeLaBolsa de la obra
    Condiciones(vigencia, dias_de_entrega, flete, forma_de_pago, dias_de_credito, otras)

La fecha es la de la cotización, hoy o antes: una futura taparía en el comparativo, hasta ese día,
los precios que el proveedor dé después.

El precio es por unidad y sin IVA. Un insumo se cotiza en su unidad de Opus (`unidad=None`) o en
una de sus unidades de compra; cada renglón guarda el nombre y el factor con que se capturó. Un
artículo de la bolsa se cotiza en su propia unidad, sin factor (no hay costo de Opus). Si se
cotiza y su renglón los da su `comprometido.Item`: no se cotiza un artículo de la bolsa cancelado
o rechazado ni un insumo que ya no se requisita. Al corregir, el renglón ya registrado de uno de
ellos se conserva tal cual si llega con su mismo precio y en su misma unidad; con otro, se
rechaza. También al corregir, un precio que llega en la unidad de compra que su renglón ya tenía
conserva el nombre y el factor guardados, aunque haya dejado de aplicar (ADR 0019); cualquier otra
tiene que aplicar. Quién puede capturar lo decide la vista (`EDITAR_PEDIDOS`). La confrontación
está en `compras.comparativo`.

Toda corrección que cambia algo de una cotización deja un renglón en el historial de cambios, la use
un pedido o no, con lo que decía antes: «Corrigió la cotización de <proveedor · fecha> en <obra>»
y, si algún pedido ya la usa, «, ya usada en PE-12, PE-14». Así queda a la vista también lo que se
corrigió antes de pedir, como una vigencia que se alargó. Los precios y las otras condiciones, que
son montos, solo en su detalle: sus cifras las ve en el historial quien ve costos en la obra.
Guardarla sin cambiar nada no deja renglón, y capturar una nueva tampoco. Corregir no se protege
contra el doble envío (ADR 0032): fija los valores, y el segundo envío no encuentra nada que
cambiar. El pedido no cambia: guarda su precio y la vigencia que tenía su cotización al crearlo
(`compras.pedidos`).
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from almacen.cifras import exacta
from almacen.models import UnidadDeCompra
from compras import comprometido
from compras.models import (
    TOPE_DE_LOS_DIAS_DE_CREDITO,
    ArticuloDeLaBolsa,
    Cotizacion,
    Flete,
    FormaDePago,
    Pedido,
    Proveedor,
    RenglonDeCotizacion,
    RenglonDePedido,
)
from cuentas import historial
from cuentas.historial import Dato
from presupuesto.models import Insumo


class CotizacionRechazada(Exception):
    """El mensaje es para quien la capturó."""


@dataclass(frozen=True)
class Precio:
    item: Insumo | ArticuloDeLaBolsa
    precio: Decimal
    unidad: UnidadDeCompra | None = None


@dataclass(frozen=True)
class Condiciones:
    """Las condiciones de la cotización completa; cada una es opcional (en blanco: el proveedor
    no la dijo). `otras` es el texto libre para lo que no cabe en los campos."""

    vigencia: datetime.date | None = None
    dias_de_entrega: int | None = None
    flete: Flete | str = ""
    forma_de_pago: FormaDePago | str = ""
    dias_de_credito: int | None = None
    otras: str = ""


SIN_CONDICIONES = Condiciones()


@transaction.atomic
def capturar(
    quien,
    obra,
    proveedor: Proveedor,
    precios: list[Precio],
    *,
    fecha: datetime.date | None = None,
    condiciones: Condiciones = SIN_CONDICIONES,
) -> Cotizacion:
    renglones = _renglones(obra, precios)
    fecha = fecha or timezone.localdate()
    cotizacion = Cotizacion.objects.create(
        obra=obra,
        proveedor=proveedor,
        fecha=fecha,
        **_condiciones(condiciones, fecha),
        capturada_por=quien,
    )
    _guardar(cotizacion, renglones)
    return cotizacion


@transaction.atomic
def corregir(
    quien,
    cotizacion: Cotizacion,
    precios: list[Precio],
    *,
    fecha: datetime.date,
    condiciones: Condiciones = SIN_CONDICIONES,
    proveedor: Proveedor | None = None,
) -> None:
    """Corrige lo capturado (un precio mal escrito, uno que faltaba, una condición): sus precios
    y sus condiciones pasan a ser exactamente `precios` y `condiciones`. Si algo cambió, queda en
    el historial de cambios, la use un pedido o no; la frase nombra los pedidos que ya la usan.
    Toma la cotización antes de leerla (ADR 0010), para que el renglón diga lo que de verdad
    había."""
    tomada = Cotizacion.objects.select_for_update(no_key=True, of=("self",)).get(pk=cotizacion.pk)
    la_usan = list(
        Pedido.objects.filter(
            pk__in=RenglonDePedido.objects.filter(cotizacion=tomada).values("pedido")
        )
        .select_related("empresa", "proveedor")
        .order_by("pk")
    )
    antes = _datos(tomada)
    registrados = {
        comprometido.item(r.item): r
        for r in cotizacion.renglones.select_related("insumo", "articulo")
    }
    renglones = _renglones(cotizacion.obra, precios, registrados)
    campos = _condiciones(condiciones, fecha)
    cotizacion.proveedor = proveedor or cotizacion.proveedor
    cotizacion.fecha = fecha
    for campo, valor in campos.items():
        setattr(cotizacion, campo, valor)
    cotizacion.save(update_fields=["proveedor", "fecha", *campos])
    cotizacion.renglones.all().delete()
    _guardar(cotizacion, renglones)
    que = f"Corrigió la cotización de {tomada} en {tomada.obra}"
    if la_usan:
        que += f", ya usada en {', '.join(map(str, la_usan))}"
    historial.registrar_cambio(
        quien,
        que,
        antes,
        _datos(cotizacion),
        detalle={
            "cotizacion": tomada.pk,
            "obra": tomada.obra_id,
            "pedidos": [pedido.pk for pedido in la_usan],
        },
    )


def _datos(cotizacion: Cotizacion) -> dict[str, Dato]:
    """Lo que dice la cotización, para su renglón del historial: sus condiciones y, por cada cosa
    que cotiza, su precio en su unidad."""
    datos = {
        "proveedor": Dato("proveedor", cotizacion.proveedor.nombre),
        "fecha": Dato("fecha", cotizacion.fecha),
        "vigencia": Dato("vigencia", cotizacion.vigencia),
        "dias_de_entrega": Dato("días de entrega", cotizacion.dias_de_entrega),
        "flete": Dato("flete", cotizacion.get_flete_display()),
        "forma_de_pago": Dato("forma de pago", cotizacion.get_forma_de_pago_display()),
        "dias_de_credito": Dato("días de crédito", cotizacion.dias_de_credito),
        # Texto libre: puede llevar montos, así que la frase solo lo nombra.
        "otras_condiciones": Dato("otras condiciones", cotizacion.otras_condiciones, es_monto=True),
    }
    for renglon in cotizacion.renglones.select_related("insumo", "articulo"):
        clave = renglon.insumo.clave if renglon.insumo_id else renglon.articulo.folio
        precio = f"{exacta(renglon.precio)} por {renglon.unidad}"
        if renglon.factor not in (None, 1):
            precio += f" (factor {exacta(renglon.factor)})"
        datos[f"precio de {clave}"] = Dato(f"precio de {renglon.item}", precio, es_monto=True)
    return datos


def _condiciones(condiciones: Condiciones, fecha: datetime.date) -> dict:
    """Los campos de la cotización de esa `fecha` (hoy o antes) para `condiciones`, o
    `CotizacionRechazada`."""
    if condiciones.flete and condiciones.flete not in Flete.values:
        raise CotizacionRechazada("Elige si el flete va incluido o aparte.")
    if condiciones.forma_de_pago and condiciones.forma_de_pago not in FormaDePago.values:
        raise CotizacionRechazada("Elige la forma de pago: contado o crédito.")
    if condiciones.dias_de_credito is not None:
        if condiciones.forma_de_pago != FormaDePago.CREDITO:
            raise CotizacionRechazada("Los días de crédito van solo con crédito.")
        if condiciones.dias_de_credito <= 0:
            raise CotizacionRechazada("Los días de crédito deben ser mayores que cero.")
        if condiciones.dias_de_credito > TOPE_DE_LOS_DIAS_DE_CREDITO:
            raise CotizacionRechazada(
                f"Los días de crédito van hasta {TOPE_DE_LOS_DIAS_DE_CREDITO}."
            )
    if condiciones.dias_de_entrega is not None and condiciones.dias_de_entrega < 0:
        raise CotizacionRechazada("Los días de entrega no pueden ser negativos.")
    if fecha > timezone.localdate():
        # El comparativo toma el último precio de cada proveedor por la fecha de su cotización.
        raise CotizacionRechazada("La fecha de la cotización no puede ser futura.")
    if condiciones.vigencia is not None and condiciones.vigencia < fecha:
        raise CotizacionRechazada("La vigencia no puede ser anterior a la fecha de la cotización.")
    return {
        "vigencia": condiciones.vigencia,
        "dias_de_entrega": condiciones.dias_de_entrega,
        "flete": condiciones.flete or "",
        "forma_de_pago": condiciones.forma_de_pago or "",
        "dias_de_credito": condiciones.dias_de_credito,
        "otras_condiciones": (condiciones.otras or "").strip(),
    }


def _guardar(cotizacion, renglones) -> None:
    for renglon in renglones:
        renglon.cotizacion = cotizacion
    RenglonDeCotizacion.objects.bulk_create(renglones)


def _renglones(
    obra, precios: list[Precio], registrados: dict | None = None
) -> list[RenglonDeCotizacion]:
    """Los renglones de `precios`, sin guardar, o `CotizacionRechazada`. `registrados` son los
    de la cotización que se corrige, por item: el de un item que ya no se cotiza se conserva si
    llega con su mismo precio y en su misma unidad."""
    if not precios:
        raise CotizacionRechazada("Escribe al menos un precio.")
    registrados = registrados or {}
    vistos = set()
    renglones = []
    for precio in precios:
        item = comprometido.item(precio.item)
        if item.fila.obra_id != obra.pk:
            raise CotizacionRechazada(f"«{item.fila}» no es de esta obra.")
        if item in vistos:
            raise CotizacionRechazada(f"«{item.fila}» viene dos veces.")
        vistos.add(item)
        if precio.precio is None or precio.precio <= 0:
            raise CotizacionRechazada(f"El precio de «{item.fila}» debe ser mayor que cero.")
        renglones.append(_renglon(item, precio, registrados.get(item)))
    return renglones


def _renglon(item, precio: Precio, registrado: RenglonDeCotizacion | None) -> RenglonDeCotizacion:
    if item.por_que_no_se_cotiza and _sin_cambio(registrado, precio):
        return RenglonDeCotizacion(
            insumo_id=registrado.insumo_id,
            articulo_id=registrado.articulo_id,
            unidad_de_compra_id=registrado.unidad_de_compra_id,
            unidad=registrado.unidad,
            factor=registrado.factor,
            precio=registrado.precio,
        )
    try:
        return item.renglon_de_cotizacion(precio.precio, precio.unidad, registrado)
    except comprometido.NoSeCotiza as error:
        raise CotizacionRechazada(str(error)) from None


def _sin_cambio(registrado: RenglonDeCotizacion | None, precio: Precio) -> bool:
    """El precio llega como quedó registrado: el mismo precio, en la misma unidad de compra (o
    en ninguna)."""
    return (
        registrado is not None
        and registrado.precio == precio.precio
        and registrado.unidad_de_compra_id == (precio.unidad.pk if precio.unidad else None)
    )
