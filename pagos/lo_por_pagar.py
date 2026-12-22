"""Lo por pagar de todas las obras del usuario (spec #35): lo que se le debe a cada proveedor por
sus pedidos y a cada contratista por sus contratos, documento por documento, con los filtros de
empresa y de obra.

    de(usuario, dia=None, *, empresa=None, obra=None) -> LoPorPagar
    al_cierre(usuario, dia, *, empresa=None, obra=None) -> LoPorPagar
                                                  # como quedó al cierre de `dia`: el pasivo
                                                  # del reporte de pagos
    empresas(usuario) -> [Empresa | SIN_EMPRESA]  # las que ofrece el filtro de empresa
    con_algo(usuario) -> QuerySet[Empresa]        # esas mismas, sin «Sin empresa»
    obras(usuario, obra=None) -> QuerySet[Obra]   # las que ofrece el filtro de obra; con
                                                  # `obra`, solo ella si es de ellas

Entran las obras donde el usuario abre Pagos (`acceso.PAGOS`: «Ver pagos» o «Registrar pagos», y
además ver costos). Cada pedido con folio que no está cancelado (emitido o cerrado) da un renglón
por cada factura con saldo y uno por lo por facturar, si queda algo: la lectura de
`compras.por_pagar`, que aplica cada pago que nombra una factura a esa factura, hasta lo que cobra,
y lo demás pagado al pedido (sus pagos sin factura, lo pagado de más a una factura y lo que nombra a
una que ya no cuenta) a lo que quede de sus facturas, de la más antigua a la más nueva, y después a
lo por facturar (ADR 0029). Lo que aún sobra queda **a favor** del pedido, aparte, también el de un
pedido cancelado con pagos: no se descuenta de ningún renglón.

Cada contrato con contratista (subcontrato o destajo) da un renglón por cada estimación autorizada
con saldo (su líquido menos lo pagado) y, si está autorizado, uno por cada anticipo que cuenta con
saldo, también los que entraron por un cambio al contrato, con el IVA de hoy (ADR 0028): lo pagado
del anticipo se aplica a sus anticipos del más antiguo al más nuevo
(`subcontratos.pagos.los_anticipos`), y lo pagado de más queda a favor del contrato, aparte.

Cada renglón lleva el monto que propone la página donde se registra su pago (#45,
`compras.pagos.monto_propuesto`): lo que se puede pagar ya de su factura (su saldo menos lo que de
ella o de su pedido espera autorización, `compras.por_pagar.PorPagar.pagable_de`) o de lo por
facturar de su pedido, que «Registrar pago» trae marcado (spec #172), el saldo de la estimación o lo
que falta de todo el anticipo de su contrato; ninguno con saldo cero o si nada se puede pagar ya.
Aquí siempre se propone, porque solo entran obras donde el usuario ve costos.

Con facturado de más en espera de autorización (`compras.facturado_de_mas`), el renglón conserva su
lugar, su color, sus fechas y su saldo, y el total también. La nota va solo en los que detiene, cada
uno con lo suyo: el que espera lleva cuánto espera de él (`espera`), y el que por él se podría
pagar pero detiene o limita su pedido, cuánto se le puede pagar hoy al pedido
(`pagable_del_pedido`). Al cierre de un día no espera nada: se ve todo lo que se debía.

Cada renglón lleva su fecha de vencimiento, su fecha programada y su color (#44), las de
`pagos.fechas`. Vence:

- una factura, en su fecha (el día, en la hora de la app) más los días de crédito de su pedido;
- una estimación, el día de su autorización, en la hora de la app, más los días de crédito que
  congeló al autorizarse;
- un anticipo, en su fecha;
- lo por facturar no vence;

salvo que contabilidad le haya puesto otra fecha de vencimiento (#47). La fecha programada es la
que contabilidad le puso o, si no puso ninguna, la de vencimiento vigente; lo por facturar solo
tiene la que le pusieron. El color dice su
proximidad contra `dia`, con las semanas de lunes a domingo (`cuentas.periodos.semana`), las
mismas para todas las obras: vencido si vence antes de `dia`; si no, lo da la programada: esta
semana si cae en la de `dia` o antes, la próxima si cae en la siguiente, y después si cae más
tarde o no tiene. Lo a favor no lleva color. Los renglones van por fecha programada, y al final
los que no tienen.

Cada renglón lleva la empresa de su pedido o de su contrato; un contrato de antes de Pagos que
aún no la tiene no lleva ninguna y sale como «Sin empresa». El filtro de empresa ofrece las
empresas con algo por pagar, pagado o retenido en esas obras (de un pedido o de un contrato con
contratista; lo retenido, `lo_retenido.empresas`), por nombre, y al final «Sin empresa»
(`filtro.SIN_EMPRESA`) si algún contrato con contratista de esas obras aún no la tiene, en
cualquier estado: con ella elegida salen solo esos, porque los pedidos siempre la llevan.
`empresa` es una `Empresa` o `filtro.SIN_EMPRESA`; sin ella, todas. `dia` es el de hoy de quien
consulta (hoy, si no se da).

**Al cierre de un día** (`al_cierre`, el pasivo del reporte de pagos): lo por pagar como quedó al
terminar `dia`, en la hora de la app, recalculado con lo que la app sabe hoy (no se guarda una
foto de cada cierre). Cada documento entra por su fecha: la factura, por la suya (el día, en la
hora de la app); lo por facturar, por la emisión de su pedido; la estimación, por su autorización;
el anticipo, por la autorización de su contrato o del cambio que lo agregó. Y cuentan los pagos con
fecha hasta ese día, aplicados como siempre (`compras.por_pagar`, `subcontratos.pagos`). Las
fechas de vencimiento y programadas son las de hoy, y el color, contra `dia`: vencido es lo que
venció antes de él.
"""

import dataclasses
import datetime
import enum
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from compras import cuadre, por_pagar
from compras.models import PEDIDOS_VIGENTES, Comprobante, Empresa, Pedido, Proveedor
from compras.pagos import en_la_obra_de_su_pedido, monto_propuesto
from cuentas import periodos
from cuentas.fechas import fecha as escrita
from cuentas.models import Contratista
from obras.models import Obra
from pagos import acceso, fechas, filtro, lo_retenido, registrar_pago
from subcontratos import pagos as del_contrato
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstimacionDeSubcontrato,
    PagoDelContrato,
)

CERO = Decimal(0)


class Color(enum.StrEnum):
    """La proximidad de un renglón de lo por pagar."""

    VENCIDO = "vencido"  # rojo
    ESTA_SEMANA = "esta-semana"  # ámbar
    LA_PROXIMA = "la-proxima"  # amarillo
    DESPUES = "despues"  # sin color

    @property
    def etiqueta(self) -> str:
        return {
            Color.VENCIDO: "Vencido",
            Color.ESTA_SEMANA: "Esta semana",
            Color.LA_PROXIMA: "La próxima",
            Color.DESPUES: "Después",
        }[self]


class _DeUnPedidoOUnContrato:
    """La obra, la empresa y el proveedor o el contratista de lo que es de un pedido (`pedido`) o
    de un contrato con contratista (`contrato`): un renglón o lo a favor."""

    pedido: Pedido | None
    contrato: ContratoConContratista | None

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


@dataclass(frozen=True)
class Renglon(_DeUnPedidoOUnContrato):
    """Lo que se debe de un documento: de un pedido (`pedido`), una de sus facturas o, sin
    factura, lo por facturar; de un contrato con contratista (`contrato`), una estimación
    autorizada o un anticipo."""

    saldo: Decimal  # con IVA
    pedido: Pedido | None = None
    factura: Comprobante | None = None  # de un pedido; None: lo por facturar
    contrato: ContratoConContratista | None = None
    estimacion: EstimacionDeSubcontrato | None = None  # de un contrato; None: un anticipo
    anticipo: AnticipoDelContrato | None = None
    color: Color | None = None  # contra el día de la consulta; lo pone `de`
    # Con el que se abre el registro de su pago (`para_registrar`); ninguno sin saldo, o si nada de
    # él se puede pagar ya.
    propuesto: Decimal | None = None
    # Lo que de su saldo espera autorización, por facturado de más (`compras.facturado_de_mas`);
    # None si nada de él espera.
    espera: Decimal | None = None
    # Lo que se le puede pagar hoy a su pedido, si es menos de lo que se podría pagar de sus
    # documentos: lo detiene o lo limita lo facturado de más de otra factura. None si no.
    pagable_del_pedido: Decimal | None = None

    @property
    def documento(self) -> fechas.Documento:
        """La factura, la estimación o el anticipo; en lo por facturar, su pedido."""
        return self.factura or self.estimacion or self.anticipo or self.pedido

    @property
    def tipo(self) -> str:
        """Qué documento es, como lo nombra la dirección de sus fechas (`pagos:fechas`)."""
        if self.factura is not None:
            return "factura"
        if self.estimacion is not None:
            return "estimacion"
        return "anticipo" if self.anticipo is not None else "por-facturar"

    @property
    def vence(self) -> datetime.date | None:
        """Su fecha de vencimiento vigente (`pagos.fechas`); ninguna en lo por facturar."""
        return fechas.vence(self.documento)

    @property
    def programada(self) -> datetime.date | None:
        """Cuándo piensa pagarlo contabilidad: la que puso o, si no puso ninguna, su vencimiento
        vigente; en lo por facturar, solo la que puso."""
        return fechas.programada(self.documento)

    @property
    def folio(self) -> str:
        """El de la factura; vacío en lo por facturar y en un contrato."""
        return self.factura.folio_mostrado if self.factura else ""

    @property
    def nombre(self) -> str:
        """Qué documento es, como lo nombran el reporte de pagos y su Excel: «Factura G1»,
        «Estimación de subcontrato 1», «Anticipo al contratista del 16/11/2026» o «Por facturar»
        (`CONTEXT.md`: ni «Estimación» ni «Anticipo» a secas)."""
        if self.factura is not None:
            return f"Factura {self.folio}"
        if self.estimacion is not None:
            return f"Estimación de subcontrato {self.estimacion.numero}"
        if self.anticipo is not None:
            return f"Anticipo al contratista del {escrita(self.anticipo.fecha)}"
        return "Por facturar"

    @property
    def folio_del_pedido_o_contrato(self) -> str:
        return (self.pedido or self.contrato).folio

    @property
    def proveedor_o_contratista(self) -> str:
        """El nombre de su proveedor o de su contratista."""
        return (self.proveedor or self.contratista).nombre

    @property
    def fecha(self) -> datetime.date | None:
        """El día de la factura, en la hora de la app, o el del anticipo; ninguno en lo por
        facturar ni en una estimación."""
        if self.factura:
            return timezone.localdate(self.factura.fecha_emision)
        return self.anticipo.fecha if self.anticipo else None

    @property
    def para_registrar(self) -> str:
        """Dónde se registra su pago, con su documento ya elegido y lo suyo propuesto: la de un
        pedido, en «Registrar pago» de su empresa y su proveedor con su factura, o su lo por
        facturar, marcado (`registrar_pago.direccion`; el que hoy no se puede pagar se ve ahí, sin
        casilla); la de un contrato, en su página de pagos
        con la estimación o el anticipo elegido."""
        if self.pedido:
            return registrar_pago.direccion(
                self.pedido.empresa, self.pedido.proveedor, self.factura or self.pedido
            )
        return del_contrato.para_registrar(self.contrato, self.estimacion)


@dataclass(frozen=True)
class AFavor(_DeUnPedidoOUnContrato):
    """Lo pagado de más a un pedido o al anticipo de un contrato con contratista."""

    monto: Decimal
    pedido: Pedido | None = None
    contrato: ContratoConContratista | None = None


@dataclass(frozen=True)
class LoPorPagar:
    dia: datetime.date
    renglones: list[Renglon]  # por fecha programada; al final, los que no tienen
    a_favor: list[AFavor]  # por obra, empresa y folio del pedido; después, los contratos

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
    return _de(usuario, dia or timezone.localdate(), empresa, obra, al=None)


def al_cierre(
    usuario,
    dia: datetime.date,
    *,
    empresa: Empresa | filtro.SinEmpresa | None = None,
    obra: Obra | None = None,
) -> LoPorPagar:
    return _de(usuario, dia, empresa, obra, al=dia)


def _de(usuario, dia: datetime.date, empresa, obra, *, al: datetime.date | None) -> LoPorPagar:
    sus_obras = obras(usuario, obra)
    renglones, a_favor = _de_los_pedidos(sus_obras, empresa, al)
    de_los_contratos, a_favor_de_los_contratos = _de_los_contratos(sus_obras, empresa, al)
    # Por fecha programada; en un empate, por obra y documento, como los arman los de abajo.
    renglones = sorted(
        renglones + de_los_contratos,
        key=lambda r: (r.programada is None, r.programada or datetime.date.min),
    )
    return LoPorPagar(
        dia,
        [dataclasses.replace(r, color=color(r, dia)) for r in renglones],
        a_favor + a_favor_de_los_contratos,
    )


def color(renglon: Renglon, dia: datetime.date) -> Color:
    """La proximidad del renglón contra `dia`, con las semanas de lunes a domingo."""
    if renglon.vence is not None and renglon.vence < dia:
        return Color.VENCIDO
    programada = renglon.programada
    esta_semana = periodos.semana(dia)
    if programada is None:
        return Color.DESPUES
    if programada <= esta_semana.fin:
        return Color.ESTA_SEMANA
    if programada in periodos.semana(esta_semana.fin + datetime.timedelta(days=1)):
        return Color.LA_PROXIMA
    return Color.DESPUES


def _de_los_pedidos(
    sus_obras: QuerySet[Obra], empresa, al: datetime.date | None
) -> tuple[list[Renglon], list[AFavor]]:
    """Con `al`, los pedidos emitidos hasta ese día, como quedaron al cierre de él."""
    pedidos = (
        Pedido.objects.filter(obra__in=sus_obras, numero__isnull=False)
        .filter(Q(estado__in=PEDIDOS_VIGENTES) | cuadre.con_pagos())
        .select_related("obra", "empresa", "proveedor")
        .order_by("obra__nombre", "empresa__clave", "numero")
    )
    if al is not None:
        pedidos = pedidos.filter(
            Q(emitido_en__date__lte=al) | Q(emitido_en__isnull=True, creado_en__date__lte=al)
        )
    pedidos = filtro.de_la_empresa(pedidos, empresa)
    lecturas = por_pagar.de_varios(pedidos, al=al)
    renglones, a_favor = [], []
    for pedido in pedidos:
        # El cancelado no trae documentos: cancelarlo deja su total en cero y sus facturas por
        # ligar (`compras.pedidos.cancelar`), y a uno cancelado no se le liga ninguna.
        lectura = lecturas[pedido.pk]
        for d in lectura.documentos:
            if d.factura is not None:
                d.factura.pedido = pedido  # para su vencimiento, sin volver a leerlo
        renglones += [
            Renglon(
                d.saldo,
                pedido=pedido,
                factura=d.factura,
                propuesto=monto_propuesto(lectura.pagable_de(d), ve_costos=True),
                espera=d.espera or None,
                pagable_del_pedido=max(lectura.pagable, CERO)
                if lectura.lo_detiene_el_pedido(d)
                else None,
            )
            for d in lectura.documentos
            if d.saldo > 0
        ]
        if lectura.a_favor > 0:
            a_favor.append(AFavor(lectura.a_favor, pedido=pedido))
    return renglones, a_favor


def _de_los_contratos(
    sus_obras: QuerySet[Obra], empresa, al: datetime.date | None
) -> tuple[list[Renglon], list[AFavor]]:
    """De los contratos con contratista de esas obras, por obra y número: de cada uno, sus
    anticipos con saldo, del más antiguo al más nuevo, y después sus estimaciones autorizadas con
    saldo, por número; y aparte, lo pagado de más a su anticipo. Con `al`, como quedaron al
    cierre de ese día (`subcontratos.pagos`)."""
    contratos = filtro.de_la_empresa(
        ContratoConContratista.objects.filter(obra__in=sus_obras).select_related(
            "obra", "empresa", "contratista"
        ),
        empresa,
    )
    renglones, a_favor = [], []
    autorizados = contratos.filter(estado=EstadoDeContrato.AUTORIZADO)
    for los in del_contrato.los_anticipos(
        autorizados.order_by("obra__nombre", "obra", "numero"), al
    ):
        # Desde cualquiera de sus anticipos se propone lo que falta de todo el anticipo.
        propuesto = monto_propuesto(los.por_pagar, ve_costos=True)
        renglones += [
            Renglon(a.saldo, contrato=los.contrato, anticipo=a.anticipo, propuesto=propuesto)
            for a in los.anticipos
            if a.saldo > 0
        ]
        if los.a_favor > 0:
            a_favor.append(AFavor(los.a_favor, contrato=los.contrato))
    estimaciones = (
        del_contrato.estimaciones_por_pagar(al)
        .filter(contrato__in=contratos)
        .select_related("contrato__obra", "contrato__empresa", "contrato__contratista")
        .order_by("numero")
    )
    for e in estimaciones:
        saldo = e.liquido - e.pagado
        propuesto = monto_propuesto(saldo, ve_costos=True)
        renglones.append(Renglon(saldo, contrato=e.contrato, estimacion=e, propuesto=propuesto))
    # Por obra y contrato; dentro, los anticipos antes que las estimaciones, cada uno en su orden.
    renglones.sort(key=lambda r: (r.obra.nombre, r.obra.pk, r.contrato.numero, r.anticipo is None))
    return renglones, a_favor


def obras(usuario, obra: Obra | None = None) -> QuerySet[Obra]:
    sus_obras = acceso.PAGOS.obras_donde_abre(usuario).order_by("nombre")
    return sus_obras if obra is None else sus_obras.filter(pk=obra.pk)


def empresas(usuario) -> list[Empresa | filtro.SinEmpresa]:
    """Las que ofrece el filtro de empresa: `con_algo`, por nombre, y al final «Sin empresa» si
    algún contrato con contratista de las obras donde el usuario abre Pagos aún no la tiene, en
    cualquier estado."""
    ofrecidas: list[Empresa | filtro.SinEmpresa] = list(con_algo(usuario))
    sin_ella = ContratoConContratista.objects.filter(obra__in=obras(usuario), empresa__isnull=True)
    if sin_ella.exists():
        ofrecidas.append(filtro.SIN_EMPRESA)
    return ofrecidas


def con_algo(usuario) -> QuerySet[Empresa]:
    """Las empresas con algo por pagar, pagado o retenido en las obras donde el usuario abre
    Pagos, de un pedido o de un contrato con contratista, por nombre. Lo pagado cuenta en la
    empresa de su pedido (`compras.pagos.en_la_obra_de_su_pedido`). Entre ellas se busca la que
    pide la dirección (con otra, la pantalla se abre sin ese filtro y lo dice); la obra, entre
    `obras`."""
    sus_obras = obras(usuario)
    de_sus_obras = Pedido.objects.filter(obra__in=sus_obras)
    con_saldo = por_pagar.con_saldo(de_sus_obras).values("empresa")
    con_pagos = (
        en_la_obra_de_su_pedido()
        .filter(obra_de_su_pedido__in=sus_obras.values("pk"))
        .values("empresa_de_su_pedido")
    )
    contratos = _contratos_con_algo(sus_obras)
    con_retenido = lo_retenido.empresas(usuario).values("pk")
    return Empresa.objects.filter(
        Q(pk__in=con_saldo)
        | Q(pk__in=con_pagos)
        | Q(pk__in=contratos.values("empresa"))
        | Q(pk__in=con_retenido)
    ).order_by("nombre")


def _contratos_con_algo(sus_obras: QuerySet[Obra]) -> QuerySet[ContratoConContratista]:
    """Los contratos con contratista de esas obras con algo por pagar (una estimación o su
    anticipo) o pagado."""
    return ContratoConContratista.objects.filter(obra__in=sus_obras).filter(
        Q(pk__in=del_contrato.estimaciones_por_pagar().values("contrato"))
        | Q(pk__in=del_contrato.anticipos_por_pagar().values("pk"))
        | Exists(PagoDelContrato.objects.filter(contrato=OuterRef("pk")))
    )
