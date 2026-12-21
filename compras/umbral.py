"""Cómo se mide una compra contra el umbral de autorización de su obra (ADR 0036).

    valor(pedido) -> Decimal          # lo que el pedido cuenta para el umbral
    a_16(importes) -> Decimal         # importes sin IVA al centavo, con IVA de 16 % cada uno
    recientes(obra, proveedor, hoy, excepto=None) -> Recientes   # .pedidos, .suma
    medir(suyo, recientes, tope) -> Medida   # .rebasa, .por_la_suma
    DIAS                              # los días naturales que se suman: hoy y los 6 anteriores

**Lo que cuenta un pedido** (`valor`) es lo mayor entre lo que sigue pedido con IVA de 16 % por
renglón (su importe al centavo más el 16 % de ese importe al centavo, con la mitad hacia arriba,
como `importe_al_centavo` e `iva_al_centavo`), sin el ajuste de IVA, y su total real
(`Pedido.total`, con su IVA y su ajuste). Así un pedido con IVA de 0 % u 8 % cuenta como si fuera
de 16 %, un ajuste negativo no le resta y uno positivo que deje el total real por encima sí cuenta:
el umbral nunca mira menos de lo que se va a pagar. Incluye el excedente del pedido. No cambia lo
que se paga ni se muestra como importe: el total, el PDF, lo por pagar, el cuadre y el ahorro de
compra siguen con el IVA y el ajuste reales. El formulario del pedido nuevo hace la misma cuenta con
lo escrito (`FormularioDePedido.valor_para_el_umbral`, con `a_16`).

**Una compra partida en varios pedidos** se mide junta: a lo que cuenta un pedido nuevo se suma lo
que cuentan hoy (por lo que sigue pedido) los demás pedidos de la misma obra al mismo proveedor (la
misma fila de `Proveedor`, a nombre de cualquier empresa y también los de la bolsa) creados en los
últimos `DIAS` días naturales: hoy y los 6 anteriores, por la fecha de su creación en la hora de la
app, desde las 00:00 de hoy - 6. Cuentan los por autorizar, los emitidos (también los ya
autorizados) y los cerrados (`PEDIDOS_VIGENTES`); los rechazados y los cancelados, no. Lo calcula
`recientes` en Python con los renglones precargados: son pocos pedidos.

Rebasa si lo suyo más lo de los recientes pasa del umbral; igual, no (`medir`: la regla vive solo
ahí, y la usan `pedidos.crear` y el aviso del pedido nuevo; static/js/total-del-pedido.js la sigue
en vivo). `pedidos.crear` lo decide una vez, al crearlo, y guarda las dos cifras y cuáles pedidos se
sumaron: no se reevalúa al pasar los días, al cancelar uno de los sumados ni al cambiar el umbral.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Prefetch
from django.utils import timezone

from compras.models import PEDIDOS_VIGENTES, Pedido, RenglonDePedido, TasaDeIva, iva_al_centavo

DIAS = 7

_CERO = Decimal("0.00")


def a_16(importes: Iterable[Decimal]) -> Decimal:
    """Cada importe sin IVA (ya al centavo) más su IVA de 16 % al centavo, sumados."""
    return sum((i + iva_al_centavo(i, TasaDeIva.DIECISEIS) for i in importes), _CERO)


def valor(pedido: Pedido) -> Decimal:
    """Lo que `pedido` cuenta para el umbral: lo mayor entre lo que sigue pedido con IVA de 16 %
    por renglón, sin ajuste, y su total real."""
    return max(a_16(r.subtotal for r in pedido.renglones.all()), pedido.total)


@dataclass(frozen=True)
class Recientes:
    """Los pedidos recientes de la misma obra al mismo proveedor y lo que suman para el umbral."""

    pedidos: list[Pedido]
    suma: Decimal


@dataclass(frozen=True)
class Medida:
    """Cómo queda lo que cuenta un pedido, con lo de sus recientes, frente al umbral de su obra."""

    rebasa: bool
    por_la_suma: bool  # rebasa con los recientes, y solo no lo haría


def medir(suyo: Decimal, recientes: Decimal, tope: Decimal) -> Medida:
    """Lo que cuenta el pedido (`suyo`) más lo de sus recientes contra el umbral `tope`: rebasa si
    pasa de él; igual, no."""
    return Medida(rebasa=suyo + recientes > tope, por_la_suma=suyo <= tope < suyo + recientes)


def recientes(obra, proveedor, hoy: datetime.date, excepto: Pedido | None = None) -> Recientes:
    """Los pedidos de `obra` a `proveedor` por autorizar, emitidos o cerrados, creados de las
    00:00 de `hoy` - 6 días (en la hora de la app) en adelante, salvo `excepto`, y la suma de lo
    que cuenta cada uno hoy (`valor`)."""
    desde = timezone.make_aware(
        datetime.datetime.combine(hoy - datetime.timedelta(days=DIAS - 1), datetime.time.min)
    )
    consulta = (
        Pedido.objects.filter(
            obra=obra, proveedor=proveedor, estado__in=PEDIDOS_VIGENTES, creado_en__gte=desde
        )
        .select_related("empresa")
        .prefetch_related(Prefetch("renglones", queryset=RenglonDePedido.objects.order_by("pk")))
        .order_by("creado_en", "pk")
    )
    if excepto is not None:
        consulta = consulta.exclude(pk=excepto.pk)
    encontrados = list(consulta)
    return Recientes(encontrados, sum((valor(p) for p in encontrados), _CERO))
