"""Lo por pagar de todas las obras del usuario (spec #35): lo que se le debe a cada proveedor por
sus pedidos, documento por documento, con los filtros de empresa y de obra.

    de(usuario, dia=None, *, empresa=None, obra=None) -> LoPorPagar
    empresas(usuario) -> [Empresa | SIN_EMPRESA]  # las que ofrece el filtro de empresa
    obras(usuario) -> QuerySet[Obra]              # las que ofrece el filtro de obra

Entran las obras donde el usuario abre Pagos (`acceso.PAGOS`: «Ver pagos» o «Registrar pagos», y
además ver costos). Cada pedido con folio que no está cancelado (emitido o cerrado) da un renglón
por cada factura con saldo y uno por lo por facturar, si queda algo: la lectura de
`compras.por_pagar`, que aplica lo pagado a sus facturas de la más antigua a la más nueva y
después a lo por facturar. Lo pagado de más queda **a favor** del pedido, aparte, también el de
un pedido cancelado con pagos: no se descuenta de ningún renglón.

El filtro de empresa ofrece las empresas con algo por pagar, pagado o retenido en esas obras
(`lo_retenido.empresas`), por nombre, y al final «Sin empresa» (`filtro.SIN_EMPRESA`) si algún
contrato con contratista de esas obras con algo retenido aún no la tiene; los pedidos siempre la
llevan, así que con «Sin empresa» no sale ninguno. `dia` es el de hoy de quien consulta (hoy, si
no se da).
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from compras import por_pagar
from compras.models import PEDIDOS_VIGENTES, Comprobante, Empresa, Pago, Pedido, Proveedor
from obras.models import Obra
from pagos import acceso, filtro, lo_retenido

CERO = Decimal(0)


@dataclass(frozen=True)
class Renglon:
    """Lo que se debe de un documento de un pedido: una de sus facturas o, sin factura, lo por
    facturar."""

    pedido: Pedido
    factura: Comprobante | None  # None: lo por facturar
    saldo: Decimal  # con IVA

    @property
    def obra(self) -> Obra:
        return self.pedido.obra

    @property
    def empresa(self) -> Empresa:
        return self.pedido.empresa

    @property
    def proveedor(self) -> Proveedor:
        return self.pedido.proveedor

    @property
    def folio(self) -> str:
        """El de la factura; vacío en lo por facturar."""
        return self.factura.folio_mostrado if self.factura else ""

    @property
    def fecha(self) -> datetime.date | None:
        """El día de la factura, en la hora de la app; ninguno en lo por facturar."""
        return timezone.localdate(self.factura.fecha_emision) if self.factura else None


@dataclass(frozen=True)
class AFavor:
    """Lo pagado de más a un pedido."""

    pedido: Pedido
    monto: Decimal


@dataclass(frozen=True)
class LoPorPagar:
    dia: datetime.date
    renglones: list[Renglon]  # por obra, empresa y folio del pedido; sus documentos en orden
    a_favor: list[AFavor]  # en el mismo orden

    @property
    def total(self) -> Decimal:
        return sum((r.saldo for r in self.renglones), CERO)


def de(
    usuario,
    dia: datetime.date | None = None,
    *,
    empresa: Empresa | filtro.SinEmpresa | None = None,
    obra: Obra | None = None,
) -> LoPorPagar:
    pedidos = (
        Pedido.objects.filter(obra__in=obras(usuario), numero__isnull=False)
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | Exists(Pago.objects.filter(pedido=OuterRef("pk"))))
        .select_related("obra", "empresa", "proveedor")
        .order_by("obra__nombre", "empresa__clave", "numero")
    )
    pedidos = filtro.de_la_empresa(pedidos, empresa)
    if obra is not None:
        pedidos = pedidos.filter(obra=obra)
    lecturas = por_pagar.de_varios(pedidos)
    renglones, a_favor = [], []
    for pedido in pedidos:
        lectura = lecturas[pedido.pk]
        if pedido.estado in PEDIDOS_VIGENTES:
            renglones += [
                Renglon(pedido, d.factura, d.saldo) for d in lectura.documentos if d.saldo > 0
            ]
        if lectura.a_favor > 0:
            a_favor.append(AFavor(pedido, lectura.a_favor))
    return LoPorPagar(dia or timezone.localdate(), renglones, a_favor)


def obras(usuario) -> QuerySet[Obra]:
    return acceso.PAGOS.obras_donde_abre(usuario).order_by("nombre")


def empresas(usuario) -> list:
    """Las empresas con algo por pagar, pagado o retenido en las obras donde el usuario abre
    Pagos, y «Sin empresa» si algún contrato con algo retenido aún no la tiene."""
    de_sus_obras = Pedido.objects.filter(obra__in=obras(usuario))
    con_saldo = por_pagar.con_saldo(de_sus_obras).values("empresa")
    con_pagos = Pago.objects.filter(pedido__in=de_sus_obras).values("pedido__empresa")
    con_retenido = lo_retenido.empresas(usuario).values("pk")
    ofrecidas = list(
        Empresa.objects.filter(
            Q(pk__in=con_saldo) | Q(pk__in=con_pagos) | Q(pk__in=con_retenido)
        ).order_by("nombre")
    )
    if lo_retenido.hay_sin_empresa(usuario):
        ofrecidas.append(filtro.SIN_EMPRESA)
    return ofrecidas
