"""Pagos de los contratos con contratistas (#228): contabilidad registra lo que pagó de cada
estimación autorizada y del anticipo, en parcialidades, como los pagos de pedidos.

    registrar(quien, contrato, *, estimacion=None, fecha, monto, referencia,
              folio_de_factura="", token=None) -> PagoDelContrato  # sin estimación: pago del
                                                           # anticipo
    formulario(contrato) -> doble_envio.Formulario         # sus pagos, para el doble envío
    saldo_por_pagar(contrato, estimacion=None) -> Decimal  # de la estimación o del anticipo
    cuenta(contrato) -> Cuenta                             # sus documentos: total, pagado, saldo
    cuentas(obra) -> [Cuenta]                              # las de sus contratos autorizados
    de(contrato) -> [PagoDelContrato]
    de_la_estimacion(estimacion) -> [PagoDelContrato]
    estimaciones_por_pagar(al=None) -> QuerySet            # autorizadas con saldo (`pagado`)
    anticipos_por_pagar() -> QuerySet                      # contratos autorizados con saldo del
                                                           # anticipo (`anticipo`, `pagado`)
    lo_que_falta_del_anticipo(contrato, iva) -> LoQueFaltaDelAnticipo | None
                                                           # con el IVA de hoy y con `iva` (None
                                                           # sin anticipos que cuenten)
    los_anticipos(contratos, al=None) -> [LosAnticipos]    # de cada contrato, lo que falta de
                                                           # cada anticipo y lo pagado de más
    tiene_anticipos_de_antes_del_alta(contrato) -> bool    # los que Pagos deja fuera
    para_registrar(contrato, estimacion=None) -> str       # su página de pagos con ese
                                                           # documento elegido (sin estimación:
                                                           # el anticipo)

**Saldos derivados, no guardados.** De una estimación autorizada: su líquido (congelado al
enviarla) menos sus pagos. Del anticipo: lo que sus pagos no han cubierto de los anticipos que
cuentan (sin IVA), con el IVA de hoy, a centavos. Cada pago cubre su monto entre uno más el IVA
con que se pagó, que guarda al registrarse (ADR 0028): un cambio al contrato que cambia el IVA no
mueve lo ya pagado. El total con IVA del anticipo es lo pagado más lo que falta; si los pagos
cubren más que los anticipos que cuentan, lo de más queda a favor con el IVA con que se pagó, en
proporción a lo pagado. Sin cambio de IVA, el total son los anticipos por (1 + IVA del contrato),
a centavos, y el saldo, ese total menos los pagos sin estimación. Lo pagado se aplica a los
anticipos que cuentan del más antiguo al más nuevo (por fecha y, en empate, el que se capturó
primero): lo que falta de cada uno, con el IVA de hoy, es lo que falta del anticipo hasta él menos
lo que faltaba hasta el anterior, cada uno a centavos, así que los de un contrato suman lo que
falta de su anticipo (`los_anticipos`). Cuentan los de la carátula
(`caratula.ANTICIPOS_QUE_CUENTAN`, spec #805): en un contrato nuevo, todos; en uno que ya iba
antes de la app, solo los de fecha posterior a su alta, porque los de hasta ese día se dan por
pagados y ya van en su saldo del anticipo por amortizar a la fecha de alta. Un pago de uno de
esos que ya se había registrado queda a favor. Del contrato, la suma. Se
calculan en la base (`estimaciones_por_pagar`, `anticipos_por_pagar`, que lee también la bandeja
de pendientes) y aquí con las mismas expresiones, así que nunca discrepan. No se paga de más, ni
una estimación que no está autorizada, ni un contrato que no lo está. La carátula amortiza desde
el monto capturado del anticipo, esté pagado o no: el pago no la toca.

**Al cierre de un día** (`al`, el pasivo del reporte de pagos de Pagos), con lo que la app sabe
hoy: cuentan las estimaciones autorizadas hasta ese día y los anticipos que habían entrado al
contrato autorizado hasta ese día (por la autorización de su contrato o del cambio que los agregó,
`AnticipoDelContrato.cambio`), cada día en la hora de la app, y los pagos con fecha hasta ese día.
Un anticipo que un cambio quitó después ya no está: no cuenta.

Los datos de un pago (monto a centavos, referencia, fecha que ya pasó) y su error son los de
`compras.pagos`. Registrar toma primero el candado del contrato (`contratos.bloquear`, ADR 0010)
y no va al historial de cambios: el pago ya dice quién lo registró.

El formulario de los pagos de un contrato, con cualquier estimación o el anticipo elegido, lleva el
token del registro común de formularios ya enviados (`cuentas.doble_envio`, ADR 0032): registrar
lo aparta con el contrato ya bloqueado, y su segundo envío no registra otro pago
(`doble_envio.YaSeEnvio`), aunque se mande con otro documento. Sin token, como lo llaman las
siembras y las pruebas de la operación, no aparta nada.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import (
    Case,
    DecimalField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Round
from django.db.models.lookups import LessThanOrEqual
from django.urls import reverse

from cobro.contratos import centavos
from compras import pagos as de_compras
from compras.pagos import PagoRechazado
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.permisos import puede
from subcontratos import contratos
from subcontratos.caratula import ANTICIPOS_QUE_CUENTAN
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    PagoDelContrato,
)

__all__ = ["PagoRechazado"]

CERO = Decimal("0.00")
# La clase de «el formulario» de los pagos de un contrato en el registro común del doble envío: con
# el contrato, es `formulario(contrato)`.
PAGOS_DE_UN_CONTRATO = "pagos de un contrato"
# Cómo nombran al anticipo el formulario de registro y la dirección de la página de pagos del
# contrato (`?documento=`); una estimación va por su pk.
ANTICIPO = "anticipo"
_CIEN_POR_CIENTO = Decimal(100)
_DINERO = DecimalField(max_digits=24, decimal_places=4)
_CIEN = Value(Decimal(100))


@dataclass(frozen=True)
class Documento:
    """Lo que se le debe al contratista por un concepto: el anticipo (sin estimación) o una
    estimación autorizada."""

    estimacion: EstimacionDeSubcontrato | None
    total: Decimal  # con IVA: del anticipo, lo pagado más lo que falta; o el líquido
    pagado: Decimal

    @property
    def concepto(self) -> str:
        return "Anticipo" if self.estimacion is None else f"Estimación {self.estimacion.numero}"

    @property
    def valor(self) -> str:
        """Cómo lo nombran el formulario de registro y la dirección (`?documento=`)."""
        return ANTICIPO if self.estimacion is None else str(self.estimacion.pk)

    @property
    def saldo(self) -> Decimal:
        """Por pagar; negativo si se pagó más (a favor: un anticipo que un cambio quitó)."""
        return self.total - self.pagado


@dataclass(frozen=True)
class LoQueFaltaDelAnticipo:
    """Del anticipo de un contrato, lo pagado y lo que falta por pagar con el IVA de hoy (`hoy`)
    y con otro (`con_el_otro_iva`), con la regla del saldo del anticipo (ADR 0028): lo pagado
    conserva el IVA con que se pagó y el otro aplica solo a lo que falta. Negativos si los pagos
    cubren de más (a favor): lo de más se valúa con el IVA con que se pagó."""

    pagado: Decimal
    hoy: Decimal
    con_el_otro_iva: Decimal

    @property
    def esta_pagado(self) -> bool:
        """Si con el IVA de hoy ya no falta nada, o los pagos cubren de más."""
        return self.hoy <= 0


@dataclass(frozen=True)
class SaldoDeUnAnticipo:
    """Lo que falta por pagar de un anticipo que cuenta, con el IVA de hoy de su contrato, con lo
    pagado del anticipo aplicado del más antiguo al más nuevo (`los_anticipos`)."""

    anticipo: AnticipoDelContrato
    total: Decimal  # su monto con el IVA de hoy, a centavos
    saldo: Decimal  # lo que falta; cero si lo pagado ya lo cubre


@dataclass(frozen=True)
class LosAnticipos:
    """Los anticipos de un contrato: lo que falta de cada uno que cuenta, del más antiguo al más
    nuevo, y lo pagado de más (de un anticipo que un cambio quitó ya pagado, por ejemplo)."""

    contrato: ContratoConContratista
    anticipos: list[SaldoDeUnAnticipo]
    a_favor: Decimal  # con el IVA con que se pagó, como en `_el_anticipo`; cero sin pagar de más

    @property
    def por_pagar(self) -> Decimal:
        """Lo que falta de su anticipo: lo que falta de cada uno (`saldo_por_pagar`)."""
        return sum((a.saldo for a in self.anticipos), CERO)


@dataclass(frozen=True)
class Cuenta:
    contrato: ContratoConContratista
    documentos: list[Documento]

    @property
    def total(self) -> Decimal:
        return sum((d.total for d in self.documentos), CERO)

    @property
    def pagado(self) -> Decimal:
        return sum((d.pagado for d in self.documentos), CERO)

    @property
    def saldo(self) -> Decimal:
        return self.total - self.pagado

    @property
    def por_pagar(self) -> Decimal:
        """Lo que falta de cada documento (sin restar lo que otro tenga a favor)."""
        return sum((d.saldo for d in self.documentos if d.saldo > 0), CERO)


@transaction.atomic
def registrar(
    quien,
    contrato: ContratoConContratista,
    *,
    estimacion: EstimacionDeSubcontrato | None = None,
    fecha,
    monto: Decimal,
    referencia: str,
    folio_de_factura: str = "",
    token=None,
) -> PagoDelContrato:
    """Contabilidad (o quien tenga `REGISTRAR_PAGOS` en la obra) registra un pago (con IVA, si
    el contrato lo lleva) de una estimación autorizada del contrato o, sin estimación, de su
    anticipo, sin pasarse de su saldo.

    Con el `token` de su formulario, lo aparta justo después de bloquear el contrato
    (`doble_envio.apartar`): si ese formulario ya registró su pago, lanza `doble_envio.YaSeEnvio`
    sin registrar otro; si el token es de otro formulario, `doble_envio.Caduco`. Un pago
    rechazado deshace lo apartado."""
    referencia = (referencia or "").strip()
    de_compras.validar(fecha, monto, referencia)
    contrato = contratos.bloquear(contrato)
    doble_envio.apartar(token, formulario(contrato), quien)
    if not puede(quien, Accion.REGISTRAR_PAGOS, contrato.obra):
        raise PagoRechazado("No puedes registrar pagos en esta obra.")
    if contrato.estado != EstadoDeContrato.AUTORIZADO:
        raise PagoRechazado(f"El contrato {contrato} no se puede pagar: aún no está autorizado.")
    if estimacion is not None:
        estimacion = EstimacionDeSubcontrato.objects.get(pk=estimacion.pk)
        if estimacion.contrato_id != contrato.pk:
            raise PagoRechazado(f"La {estimacion} no es del {contrato.folio}.")
        if estimacion.estado != EstadoDeEstimacion.AUTORIZADA:
            raise PagoRechazado(f"La {estimacion} no se puede pagar: aún no está autorizada.")
    saldo = saldo_por_pagar(contrato, estimacion)
    if monto > saldo:
        # Al saldo a favor solo llega el anticipo: el líquido de una estimación se congela al
        # enviarla y ningún pago pasa del saldo.
        raise PagoRechazado(
            de_compras.rebasa_el_saldo(
                str(estimacion) if estimacion else f"anticipo del {contrato.folio}",
                saldo,
                femenino=estimacion is not None,
                ve_costos=puede(quien, Accion.VER_COSTOS, contrato.obra),
            )
        )
    pago = PagoDelContrato.objects.create(
        contrato=contrato,
        estimacion=estimacion,
        fecha=fecha,
        monto=monto,
        # El del anticipo guarda el IVA que el contrato tiene hoy: cubre su monto entre uno más
        # esa tasa (ADR 0028). El de una estimación no: la estimación congeló la suya al enviarse.
        tasa_de_iva=contrato.iva if estimacion is None else None,
        referencia=referencia,
        folio_de_factura=(folio_de_factura or "").strip(),
        registrado_por=quien,
    )
    return pago


def formulario(contrato: ContratoConContratista) -> doble_envio.Formulario:
    """Los pagos de `contrato`, con cualquier documento elegido, como formulario del registro
    común del doble envío."""
    return doble_envio.Formulario(PAGOS_DE_UN_CONTRATO, contrato.pk)


def saldo_por_pagar(
    contrato: ContratoConContratista, estimacion: EstimacionDeSubcontrato | None = None
) -> Decimal:
    """Lo que falta por pagar de la estimación o, sin ella, del anticipo del contrato."""
    if estimacion is not None:
        fila = _con_lo_pagado(EstimacionDeSubcontrato.objects.filter(pk=estimacion.pk)).get()
        return (fila.liquido or CERO) - fila.pagado
    fila = _con_el_anticipo(ContratoConContratista.objects.filter(pk=contrato.pk)).get()
    return fila.anticipo - fila.pagado


def cuenta(contrato: ContratoConContratista) -> Cuenta:
    return cuentas(contrato.obra, solo=contrato)[0]


def cuentas(obra, *, solo: ContratoConContratista | None = None) -> list[Cuenta]:
    """Por contrato autorizado de la obra (o solo uno, aunque no esté autorizado), su anticipo
    (si tiene anticipos o pagos del anticipo) y sus estimaciones autorizadas, con lo pagado.
    Dos consultas."""
    elegidos = ContratoConContratista.objects.filter(obra=obra).select_related("contratista")
    if solo is None:
        elegidos = elegidos.filter(estado=EstadoDeContrato.AUTORIZADO)
    else:
        elegidos = elegidos.filter(pk=solo.pk)
    estimaciones: dict[int, list] = {}
    autorizadas = _con_lo_pagado(
        EstimacionDeSubcontrato.objects.filter(
            contrato__in=elegidos.values("pk"), estado=EstadoDeEstimacion.AUTORIZADA
        )
    ).order_by("contrato", "numero")
    for una in autorizadas:
        estimaciones.setdefault(una.contrato_id, []).append(Documento(una, una.liquido, una.pagado))
    resultado = []
    for contrato in _con_el_anticipo(elegidos).order_by("numero"):
        documentos = estimaciones.get(contrato.pk, [])
        if contrato.anticipo or contrato.pagado:
            documentos = [Documento(None, contrato.anticipo, contrato.pagado), *documentos]
        resultado.append(Cuenta(contrato, documentos))
    return resultado


def de(contrato: ContratoConContratista) -> list[PagoDelContrato]:
    return list(
        PagoDelContrato.objects.filter(contrato=contrato)
        .select_related("estimacion", "registrado_por")
        .order_by("fecha", "pk")
    )


def de_la_estimacion(estimacion: EstimacionDeSubcontrato) -> list[PagoDelContrato]:
    return list(
        PagoDelContrato.objects.filter(estimacion=estimacion)
        .select_related("estimacion", "registrado_por")
        .order_by("fecha", "pk")
    )


def estimaciones_por_pagar(al: datetime.date | None = None) -> QuerySet[EstimacionDeSubcontrato]:
    """Las estimaciones autorizadas con saldo por pagar, anotadas con `pagado`; con `al`, al
    cierre de ese día (ver arriba)."""
    autorizadas = EstimacionDeSubcontrato.objects.filter(estado=EstadoDeEstimacion.AUTORIZADA)
    if al is not None:
        autorizadas = autorizadas.filter(autorizada_en__date__lte=al)
    return _con_lo_pagado(autorizadas, al).filter(liquido__gt=F("pagado"))


def anticipos_por_pagar() -> QuerySet[ContratoConContratista]:
    """Los contratos autorizados con saldo del anticipo por pagar, anotados con `anticipo` (el
    total con IVA: lo pagado más lo que falta) y `pagado`."""
    return _con_el_anticipo(
        ContratoConContratista.objects.filter(estado=EstadoDeContrato.AUTORIZADO)
    ).filter(anticipo__gt=F("pagado"))


def lo_que_falta_del_anticipo(
    contrato: ContratoConContratista, iva: Decimal
) -> LoQueFaltaDelAnticipo | None:
    """Lo que falta por pagar del anticipo del contrato con el IVA de hoy y con `iva` (el que le
    propone un cambio), y lo pagado; None si no tiene anticipos que cuenten. La misma cuenta que
    el saldo del anticipo (`_el_anticipo`), con los dos IVA en una consulta."""
    hoy, con_el_otro_iva = _el_anticipo(), _el_anticipo(iva)
    fila = (
        ContratoConContratista.objects.filter(pk=contrato.pk)
        .annotate(
            cuentan=hoy.cuentan,
            pagado=hoy.pagado,
            total_hoy=hoy.total,
            total_con_el_otro_iva=con_el_otro_iva.total,
        )
        .get()
    )
    if not fila.cuentan:
        return None
    return LoQueFaltaDelAnticipo(
        pagado=fila.pagado,
        hoy=fila.total_hoy - fila.pagado,
        con_el_otro_iva=fila.total_con_el_otro_iva - fila.pagado,
    )


def los_anticipos(
    contratos: QuerySet[ContratoConContratista], al: datetime.date | None = None
) -> list[LosAnticipos]:
    """De cada contrato de `contratos`, en su orden, lo pagado del anticipo aplicado a sus
    anticipos que cuentan del más antiguo al más nuevo, y lo pagado de más. Lo que falta de cada
    uno es lo que falta del anticipo hasta él (lo acumulado con el IVA de hoy menos lo que cubren
    los pagos, `_el_anticipo`) menos lo que faltaba hasta el anterior, cada uno a centavos: los de
    un contrato suman lo que falta de su anticipo (`saldo_por_pagar`). Con `al`, al cierre de ese
    día (ver arriba). Dos consultas."""
    anticipo = _el_anticipo(al=al)
    elegidos = list(
        contratos.annotate(
            pagado=anticipo.pagado, anticipo=anticipo.total, cubierto=anticipo.cubierto
        )
    )
    de_cada_uno: dict[int, list[AnticipoDelContrato]] = {}
    que_cuentan = _anticipos_al(
        AnticipoDelContrato.objects.filter(
            ANTICIPOS_QUE_CUENTAN, contrato__in=[c.pk for c in elegidos]
        ),
        al,
    ).order_by("fecha", "pk")
    for uno in que_cuentan:
        de_cada_uno.setdefault(uno.contrato_id, []).append(uno)
    return [_aplicados(c, de_cada_uno.get(c.pk, [])) for c in elegidos]


def para_registrar(
    contrato: ContratoConContratista, estimacion: EstimacionDeSubcontrato | None = None
) -> str:
    """La página de pagos del contrato con la estimación (o, sin ella, el anticipo) ya elegida
    para registrar su pago, con su saldo propuesto."""
    documento = ANTICIPO if estimacion is None else estimacion.pk
    return f"{reverse('subcontratos:pagos', args=[contrato.pk])}?documento={documento}"


def tiene_anticipos_de_antes_del_alta(contrato: ContratoConContratista) -> bool:
    """Si el contrato ya iba antes de la app y tiene anticipos con fecha hasta su alta: los que
    Pagos no cuenta."""
    return (
        AnticipoDelContrato.objects.filter(contrato=contrato)
        .exclude(ANTICIPOS_QUE_CUENTAN)
        .exists()
    )


# Lo de dentro.


def _suma(consulta: QuerySet, campo: str, agrupar: str) -> Coalesce:
    """La suma de `campo` de las filas de `consulta` (ya ligada a `OuterRef`), o cero."""
    suma = consulta.values(agrupar).annotate(suma=Sum(campo)).values("suma")
    return Coalesce(Subquery(suma), Value(CERO), output_field=_DINERO)


def _con_lo_pagado(estimaciones: QuerySet, al: datetime.date | None = None) -> QuerySet:
    pagos = _pagos_al(PagoDelContrato.objects.filter(estimacion=OuterRef("pk")), al)
    return estimaciones.annotate(pagado=_suma(pagos, "monto", "estimacion"))


def _pagos_al(pagos: QuerySet, al: datetime.date | None) -> QuerySet:
    """De una consulta de pagos del contrato, los de fecha hasta `al`; sin `al`, todos."""
    return pagos if al is None else pagos.filter(fecha__lte=al)


def _anticipos_al(anticipos: QuerySet, al: datetime.date | None) -> QuerySet:
    """De una consulta de anticipos del contrato, los que habían entrado al contrato autorizado
    hasta `al`, en la hora de la app: por la autorización de su contrato o la del cambio que los
    agregó. Sin `al`, todos."""
    if al is None:
        return anticipos
    return anticipos.filter(
        Q(cambio__isnull=True, contrato__autorizado_en__date__lte=al)
        | Q(cambio__resuelto_en__date__lte=al)
    )


@dataclass(frozen=True)
class _Anticipo:
    """Las expresiones del anticipo de cada contrato de una consulta (`_el_anticipo`)."""

    cuentan: Exists  # si tiene anticipos que cuentan
    pagado: Coalesce  # Σ pagos sin estimación
    cubierto: Coalesce  # lo que cubren, llevado al IVA de hoy
    total: Case  # el total con IVA: lo pagado más lo que falta


def _el_anticipo(iva: Decimal | None = None, al: datetime.date | None = None) -> _Anticipo:
    """El anticipo de cada contrato de una consulta (ADR 0028). Con `iva`, como si el contrato
    tuviera ese en lugar del de hoy.

    Al IVA de hoy, los anticipos que cuentan (`ANTICIPOS_QUE_CUENTAN`) valen Σ montos × (100 +
    IVA) / 100, y cada pago cubre monto × (100 + IVA) / (100 + su tasa): su monto entre uno más la
    tasa con que se pagó, llevado al IVA de hoy. Lo que falta es la diferencia a centavos (ROUND
    de Postgres redondea los positivos la mitad hacia arriba, como `cobro.contratos.centavos`).
    Si los pagos cubren más que los anticipos (uno que un cambio quitó ya pagado), el total son
    los anticipos con el IVA con que se pagó, en proporción a lo pagado: anticipos × pagado /
    cubierto, y lo demás queda a favor. Se multiplica antes de dividir: un pago a la tasa de hoy
    cubre su monto exacto, así que sin cambio de IVA el total son los anticipos con IVA a
    centavos y lo que falta, ese total menos lo pagado. Con `al`, al cierre de ese día
    (`_anticipos_al`, `_pagos_al`)."""
    del_contrato = _anticipos_al(
        AnticipoDelContrato.objects.filter(ANTICIPOS_QUE_CUENTAN, contrato=OuterRef("pk")), al
    )
    pagos = _pagos_al(
        PagoDelContrato.objects.filter(contrato=OuterRef("pk"), estimacion__isnull=True), al
    )
    con_iva = ExpressionWrapper(
        _suma(del_contrato, "monto", "contrato") * (_CIEN + _el_iva(iva, "iva")) / _CIEN,
        output_field=_DINERO,
    )
    cubre = ExpressionWrapper(
        F("monto") * (_CIEN + _el_iva(iva, "contrato__iva")) / (_CIEN + F("tasa_de_iva")),
        output_field=_DINERO,
    )
    cubierto = _suma(pagos, cubre, "contrato")
    pagado = _suma(pagos, "monto", "contrato")
    total = Case(
        When(LessThanOrEqual(cubierto, con_iva), then=pagado + Round(con_iva - cubierto, 2)),
        default=Round(con_iva * pagado / cubierto, 2),
        output_field=_DINERO,
    )
    return _Anticipo(cuentan=Exists(del_contrato), pagado=pagado, cubierto=cubierto, total=total)


def _aplicados(contrato, anticipos: list[AnticipoDelContrato]) -> LosAnticipos:
    """Lo pagado del anticipo del contrato (anotado por `los_anticipos`) aplicado a sus
    `anticipos`, ya en orden: lo que falta hasta cada uno, a centavos, menos lo que faltaba hasta
    el anterior. La misma cuenta que `_el_anticipo`, que la base hace a centavos con ROUND (la
    mitad hacia arriba, como `centavos`)."""
    saldos, hasta_el_anterior = [], CERO
    for uno in anticipos:
        uno.contrato = contrato
        con_iva = uno.monto * (_CIEN_POR_CIENTO + contrato.iva) / _CIEN_POR_CIENTO
        hasta_este = hasta_el_anterior + con_iva
        saldo = _falta(hasta_este, contrato.cubierto) - _falta(hasta_el_anterior, contrato.cubierto)
        saldos.append(SaldoDeUnAnticipo(uno, centavos(con_iva), saldo))
        hasta_el_anterior = hasta_este
    return LosAnticipos(contrato, saldos, max(contrato.pagado - contrato.anticipo, CERO))


def _falta(con_iva: Decimal, cubierto: Decimal) -> Decimal:
    """Lo que falta de `con_iva` si los pagos cubren `cubierto`, a centavos; cero si lo cubren."""
    return centavos(max(con_iva - cubierto, CERO))


def _con_el_anticipo(consulta: QuerySet) -> QuerySet:
    """Con `pagado` (Σ pagos sin estimación) y `anticipo` (el total con IVA: lo pagado más lo
    que falta), de `_el_anticipo`."""
    anticipo = _el_anticipo()
    return consulta.annotate(pagado=anticipo.pagado, anticipo=anticipo.total)


def _el_iva(iva: Decimal | None, campo: str):
    """El IVA del contrato en una cuenta: el de hoy (`campo`) o, si se da, `iva`."""
    return F(campo) if iva is None else Value(iva, output_field=_DINERO)
