"""Lo por pagar de todas las obras del usuario (spec #35): lo que se le debe a cada proveedor por
sus pedidos y a cada contratista por sus contratos, documento por documento, con los filtros de
empresa y de obra.

    de(usuario, dia=None, *, empresa=None, obra=None) -> LoPorPagar
                                            # `empresa`: una Empresa o SIN_EMPRESA
    empresas(usuario) -> [Empresa | SIN_EMPRESA]  # las que ofrece el filtro de empresa
    obras(usuario) -> QuerySet[Obra]        # las que ofrece el filtro de obra
    SIN_EMPRESA                             # la opción de los contratos que aún no la tienen

Entran las obras donde el usuario abre Pagos (`acceso.PAGOS`: «Ver pagos» o «Registrar pagos», y
además ver costos). Cada pedido con folio que no está cancelado (emitido o cerrado) da un renglón
por cada factura con saldo y uno por lo por facturar, si queda algo: la lectura de
`compras.por_pagar`, que aplica lo pagado a sus facturas de la más antigua a la más nueva y
después a lo por facturar. Lo pagado de más queda **a favor** del pedido, aparte, también el de
un pedido cancelado con pagos: no se descuenta de ningún renglón.

Cada contrato con contratista (subcontrato o destajo) da un renglón por cada estimación autorizada
con saldo (su líquido menos lo pagado) y, si está autorizado, uno por cada anticipo que cuenta con
saldo, también los que entraron por un cambio al contrato, con el IVA de hoy (ADR 0028): lo pagado
del anticipo se aplica a sus anticipos del más antiguo al más nuevo
(`subcontratos.pagos.los_anticipos`), y lo pagado de más queda a favor del contrato, aparte.

Cada renglón lleva la empresa de su pedido o de su contrato; un contrato de antes de Pagos que
aún no la tiene no lleva ninguna y sale como «Sin empresa». El filtro de empresa ofrece las
empresas con algo por pagar o pagado en esas obras (de un pedido o de un contrato) y, al final,
«Sin empresa» (`SIN_EMPRESA`) si hay contratos sin ella con algo por pagar o pagado: con ella
elegida salen solo esos. `dia` es el de hoy de quien consulta (hoy, si no se da).
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from compras import por_pagar
from compras.models import PEDIDOS_VIGENTES, Comprobante, Empresa, Pago, Pedido, Proveedor
from cuentas.models import Contratista
from obras.models import Obra
from pagos import acceso
from subcontratos import pagos as del_contrato
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstimacionDeSubcontrato,
    PagoDelContrato,
)

CERO = Decimal(0)


@dataclass(frozen=True)
class _SinEmpresa:
    """La opción del filtro de empresa que junta los contratos con contratista que aún no tienen
    empresa (los de antes de Pagos). Se escribe como una empresa: `pk` (el de la dirección) y
    `nombre`."""

    pk: str = "sin-empresa"
    nombre: str = "Sin empresa"

    def __str__(self) -> str:
        return self.nombre


SIN_EMPRESA = _SinEmpresa()


@dataclass(frozen=True)
class Renglon:
    """Lo que se debe de un documento: de un pedido (`pedido`), una de sus facturas o, sin
    factura, lo por facturar; de un contrato con contratista (`contrato`), una estimación
    autorizada o un anticipo."""

    saldo: Decimal  # con IVA
    pedido: Pedido | None = None
    factura: Comprobante | None = None  # de un pedido; None: lo por facturar
    contrato: ContratoConContratista | None = None
    estimacion: EstimacionDeSubcontrato | None = None  # de un contrato; None: un anticipo
    anticipo: AnticipoDelContrato | None = None

    @property
    def obra(self) -> Obra:
        return (self.pedido or self.contrato).obra

    @property
    def empresa(self) -> Empresa | None:
        """La del pedido o la del contrato; ninguna en un contrato de antes de Pagos que aún no
        la tiene («Sin empresa»)."""
        return (self.pedido or self.contrato).empresa

    @property
    def proveedor(self) -> Proveedor | None:
        """El del pedido; ninguno en un contrato."""
        return self.pedido.proveedor if self.pedido else None

    @property
    def contratista(self) -> Contratista | None:
        """El del contrato; ninguno en un pedido."""
        return self.contrato.contratista if self.contrato else None

    @property
    def folio(self) -> str:
        """El de la factura; vacío en lo por facturar y en un contrato."""
        return self.factura.folio_mostrado if self.factura else ""

    @property
    def fecha(self) -> datetime.date | None:
        """El día de la factura, en la hora de la app, o el del anticipo; ninguno en lo por
        facturar ni en una estimación."""
        if self.factura:
            return timezone.localdate(self.factura.fecha_emision)
        return self.anticipo.fecha if self.anticipo else None


@dataclass(frozen=True)
class AFavor:
    """Lo pagado de más a un pedido o al anticipo de un contrato con contratista."""

    monto: Decimal
    pedido: Pedido | None = None
    contrato: ContratoConContratista | None = None

    @property
    def obra(self) -> Obra:
        return (self.pedido or self.contrato).obra

    @property
    def empresa(self) -> Empresa | None:
        return (self.pedido or self.contrato).empresa

    @property
    def proveedor(self) -> Proveedor | None:
        return self.pedido.proveedor if self.pedido else None

    @property
    def contratista(self) -> Contratista | None:
        return self.contrato.contratista if self.contrato else None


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
    empresa: Empresa | _SinEmpresa | None = None,
    obra: Obra | None = None,
) -> LoPorPagar:
    sus_obras = obras(usuario)
    if obra is not None:
        sus_obras = sus_obras.filter(pk=obra.pk)
    renglones, a_favor = _de_los_pedidos(sus_obras, empresa)
    de_los_contratos, a_favor_de_los_contratos = _de_los_contratos(sus_obras, empresa)
    return LoPorPagar(
        dia or timezone.localdate(),
        renglones + de_los_contratos,
        a_favor + a_favor_de_los_contratos,
    )


def _de_los_pedidos(sus_obras: QuerySet[Obra], empresa) -> tuple[list[Renglon], list[AFavor]]:
    if empresa == SIN_EMPRESA:
        return [], []  # todo pedido tiene empresa
    pedidos = (
        Pedido.objects.filter(obra__in=sus_obras, numero__isnull=False)
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | Exists(Pago.objects.filter(pedido=OuterRef("pk"))))
        .select_related("obra", "empresa", "proveedor")
        .order_by("obra__nombre", "empresa__clave", "numero")
    )
    if empresa is not None:
        pedidos = pedidos.filter(empresa=empresa)
    lecturas = por_pagar.de_varios(pedidos)
    renglones, a_favor = [], []
    for pedido in pedidos:
        lectura = lecturas[pedido.pk]
        if pedido.estado in PEDIDOS_VIGENTES:
            renglones += [
                Renglon(d.saldo, pedido=pedido, factura=d.factura)
                for d in lectura.documentos
                if d.saldo > 0
            ]
        if lectura.a_favor > 0:
            a_favor.append(AFavor(lectura.a_favor, pedido=pedido))
    return renglones, a_favor


def _de_los_contratos(sus_obras: QuerySet[Obra], empresa) -> tuple[list[Renglon], list[AFavor]]:
    """De los contratos con contratista de esas obras, por obra y número: de cada uno, sus
    anticipos con saldo, del más antiguo al más nuevo, y después sus estimaciones autorizadas con
    saldo, por número; y aparte, lo pagado de más a su anticipo."""
    contratos = ContratoConContratista.objects.filter(obra__in=sus_obras).select_related(
        "obra", "empresa", "contratista"
    )
    if empresa == SIN_EMPRESA:
        contratos = contratos.filter(empresa__isnull=True)
    elif empresa is not None:
        contratos = contratos.filter(empresa=empresa)
    renglones, a_favor = [], []
    autorizados = contratos.filter(estado=EstadoDeContrato.AUTORIZADO)
    for los in del_contrato.los_anticipos(autorizados.order_by("obra__nombre", "obra", "numero")):
        renglones += [
            Renglon(a.saldo, contrato=los.contrato, anticipo=a.anticipo)
            for a in los.anticipos
            if a.saldo > 0
        ]
        if los.a_favor > 0:
            a_favor.append(AFavor(los.a_favor, contrato=los.contrato))
    estimaciones = (
        del_contrato.estimaciones_por_pagar()
        .filter(contrato__in=contratos)
        .select_related("contrato__obra", "contrato__empresa", "contrato__contratista")
        .order_by("numero")
    )
    renglones += [
        Renglon(e.liquido - e.pagado, contrato=e.contrato, estimacion=e) for e in estimaciones
    ]
    # Por obra y contrato; dentro, los anticipos antes que las estimaciones, cada uno en su orden.
    renglones.sort(key=lambda r: (r.obra.nombre, r.obra.pk, r.contrato.numero, r.anticipo is None))
    return renglones, a_favor


def obras(usuario) -> QuerySet[Obra]:
    return acceso.PAGOS.obras_donde_abre(usuario).order_by("nombre")


def empresas(usuario) -> list[Empresa | _SinEmpresa]:
    """Las empresas con algo por pagar o pagado en las obras donde el usuario abre Pagos, de un
    pedido o de un contrato con contratista, por nombre; y al final «Sin empresa» si hay ahí
    contratos sin ella con algo por pagar o pagado."""
    sus_obras = obras(usuario)
    de_sus_obras = Pedido.objects.filter(obra__in=sus_obras)
    con_saldo = por_pagar.con_saldo(de_sus_obras).values("empresa")
    con_pagos = Pago.objects.filter(pedido__in=de_sus_obras).values("pedido__empresa")
    contratos = _contratos_con_algo(sus_obras)
    ofrecidas: list[Empresa | _SinEmpresa] = list(
        Empresa.objects.filter(
            Q(pk__in=con_saldo) | Q(pk__in=con_pagos) | Q(pk__in=contratos.values("empresa"))
        ).order_by("nombre")
    )
    if contratos.filter(empresa__isnull=True).exists():
        ofrecidas.append(SIN_EMPRESA)
    return ofrecidas


def _contratos_con_algo(sus_obras: QuerySet[Obra]) -> QuerySet[ContratoConContratista]:
    """Los contratos con contratista de esas obras con algo por pagar (una estimación o su
    anticipo) o pagado."""
    return ContratoConContratista.objects.filter(obra__in=sus_obras).filter(
        Q(pk__in=del_contrato.estimaciones_por_pagar().values("contrato"))
        | Q(pk__in=del_contrato.anticipos_por_pagar().values("pk"))
        | Exists(PagoDelContrato.objects.filter(contrato=OuterRef("pk")))
    )
