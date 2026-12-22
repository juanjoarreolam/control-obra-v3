"""La carátula de una estimación de subcontrato (#227, ADR 0012): una fila por cada estimación
autorizada del contrato hasta ella y ella, con sus montos, y los saldos del contrato que arrancan
en sus tres saldos a la fecha de alta. La misma aritmética para un subcontrato con IVA y un
destajo con todo en cero (entonces el líquido es el importe).

    de(estimacion, renglones=()) -> Caratula   # renglones: los del borrador (`estimaciones`)
    amortizar(importe, anticipos, monto, *, saldo) / retener(importe, %) / iva(subtotal, %)
    por_amortizar_inicial(contrato) -> Decimal
    por_amortizar_del_alta(contrato) -> Decimal   # lo que queda del saldo a la fecha de alta
    ANTICIPOS_QUE_CUENTAN: Q   # sobre AnticipoDelContrato; la leen también los pagos
    retenido_en_cada_estimacion() -> expresión   # Σ retenciones aplicadas de cada enviada de una
                                                 # consulta (la lee el reporte por pagar)
    devuelto_en_cada_estimacion() -> expresión   # Σ devoluciones de retención de cada una
    Caratula.por_retencion -> [SaldoDeRetencion]   # lo retenido, lo devuelto y lo por devolver
                                                   # (nunca menos de cero; `devuelto_de_mas`
                                                   # si se le devolvió más de lo retenido) de
                                                   # cada una del contrato
    Caratula.para_devolver -> [SaldoDeRetencion]   # el tope de una devolución más en la estimación
    SE_LE_DEVOLVIO_DE_MAS                          # la nota de un saldo devuelto de más
    saldos_autorizados(contratos, al=None) -> {pk: [SaldoDeRetencion]}
                                                   # los de `por_retencion` hasta la última
                                                   # autorizada (con `al`, hasta ese día), de
                                                   # muchos a la vez

- **Importe** del periodo: Σ renglones (cada uno, la diferencia de dos acumulados desde el paso
  base, en `estimaciones`). Los negativos (avance
  que bajó) ya van restados: son lo **por descontar**, que la carátula muestra aparte.
- **Amortización**: lo que los anticipos del contrato representan de su monto, aplicado al
  importe, hasta agotar el saldo por amortizar (`cobro.caratula.amortizar`). Un solo saldo para
  todos los anticipos: arranca en `por_amortizar_inicial`.
- **Subtotal** = importe - amortización; **IVA** = % del contrato × subtotal.
- **Retenciones** (spec #3): cada retención al contratista del contrato retiene su % × importe
  (sin IVA).
- **Devoluciones de retención** (spec #3): lo que la estimación le regresa al contratista de una
  retención, sin IVA.
- **Líquido** = subtotal + IVA - Σ retenciones aplicadas + Σ devoluciones - deducciones.

Amortización y cada retención se sobrescriben con motivo; la calculada se conserva. Con importe
cero o negativo (un borrador que no se envía) no hay amortización ni retenciones.

Una estimación enviada usa solo lo que congeló (`estimaciones.enviar`, también cada retención):
ni un anticipo nuevo, ni otro monto, ni otro % de retención del contrato cambian su fila ni sus
saldos. Lo retenido arranca en lo retenido a la fecha de alta de sus retenciones, y se lee también
por retención: lo de su fecha de alta más lo que retuvo en cada fila.
"""

import datetime
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.db.models import DecimalField, Exists, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, TruncDate

from cobro import caratula as del_cliente
from cobro.contratos import centavos
from subcontratos import contratos
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    DeduccionDeLaEstimacion,
    DevolucionDeRetencion,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
)

CERO = Decimal("0.00")

amortizar = del_cliente.amortizar
retener = del_cliente.retener


def iva(subtotal: Decimal, porcentaje: Decimal) -> Decimal:
    return centavos(subtotal * porcentaje / 100)


@dataclass(frozen=True)
class Sobrescribible:
    """La amortización o la retención: la calculada y, si la hay, la sobrescrita con motivo."""

    calculada: Decimal
    sobrescrita: Decimal | None
    motivo: str

    @property
    def aplicada(self) -> Decimal:
        return self.calculada if self.sobrescrita is None else self.sobrescrita


@dataclass(frozen=True)
class RetencionDeLaFila(Sobrescribible):
    """Lo que una retención al contratista le retiene a la estimación."""

    retencion: RetencionDelContrato


@dataclass(frozen=True)
class Fila:
    estimacion: EstimacionDeSubcontrato
    importe: Decimal  # neto: ya sin lo por descontar
    por_descontar: Decimal  # lo que bajó (renglones negativos), en positivo
    amortizacion: Sobrescribible
    tasa_de_iva: Decimal
    retenciones: tuple[RetencionDeLaFila, ...] = ()  # en el orden de las del contrato
    lista_de_deducciones: list[DeduccionDeLaEstimacion] = field(default_factory=list)
    devoluciones: tuple[DevolucionDeRetencion, ...] = ()  # en el orden en que se agregaron

    @property
    def avanzado(self) -> Decimal:
        """Lo que avanzó en el periodo, antes de descontar lo que bajó."""
        return self.importe + self.por_descontar

    @property
    def subtotal(self) -> Decimal:
        return self.importe - self.amortizacion.aplicada

    @property
    def iva(self) -> Decimal:
        return iva(self.subtotal, self.tasa_de_iva)

    @property
    def deducciones(self) -> Decimal:
        return sum((d.monto for d in self.lista_de_deducciones), CERO)

    @property
    def retenido(self) -> Decimal:
        """Σ retenciones aplicadas: lo que se le retiene al contratista en la estimación."""
        return sum((r.aplicada for r in self.retenciones), CERO)

    def retenido_de(self, retencion: RetencionDelContrato) -> Decimal:
        """Lo que `retencion` le retiene a la estimación; cero si no la lleva."""
        return sum((r.aplicada for r in self.retenciones if r.retencion.pk == retencion.pk), CERO)

    @property
    def devuelto(self) -> Decimal:
        """Σ devoluciones de retención: lo que se le regresa al contratista, sin IVA."""
        return sum((d.monto for d in self.devoluciones), CERO)

    @property
    def liquido(self) -> Decimal:
        return self.subtotal + self.iva - self.retenido + self.devuelto - self.deducciones


@dataclass(frozen=True)
class SaldoDeRetencion:
    """Lo que lleva una retención del contrato: lo retenido (con lo de la fecha de alta), lo
    devuelto y lo que le queda por devolver, que nunca es menos de cero.

    Si se le devolvió más de lo retenido (`devuelto_de_mas`), lo por devolver es cero: este es el
    único piso y el único predicado, y quien lee el saldo no pone otro. La app no deja devolver más
    de lo retenido; así quedó un contrato al que la migración `0012` le pasó una liberación a
    devolución sin tener capturado lo retenido a la fecha de alta."""

    retencion: RetencionDelContrato
    retenido: Decimal
    devuelto: Decimal

    @property
    def por_devolver(self) -> Decimal:
        return max(self.retenido - self.devuelto, CERO)

    @property
    def devuelto_de_mas(self) -> bool:
        """Lo devuelto rebasa lo retenido."""
        return self.devuelto > self.retenido


# La nota que acompaña al $0.00 de un saldo devuelto de más (`SaldoDeRetencion.devuelto_de_mas`),
# escrita solo aquí: las plantillas la piden con `{% nota_de_lo_devuelto_de_mas %}`
# (`templatetags/del_subcontrato.py`).
SE_LE_DEVOLVIO_DE_MAS = "Se le devolvió más de lo retenido."


def _saldos(retenciones, filas) -> list[SaldoDeRetencion]:
    """Por cada una de `retenciones`: lo de su fecha de alta más lo que retuvo cada una de
    `filas`, y lo que le devolvieron."""
    return [
        SaldoDeRetencion(
            r,
            r.retenido_al_alta + sum((f.retenido_de(r) for f in filas), CERO),
            sum((d.monto for f in filas for d in f.devoluciones if d.retencion_id == r.pk), CERO),
        )
        for r in retenciones
    ]


@dataclass(frozen=True)
class Alta:
    """Los saldos del contrato a la fecha de alta, antes de su primera estimación."""

    ya_estimado: Decimal
    por_ejercer: Decimal
    por_amortizar: Decimal
    retenido: Decimal  # Σ lo retenido a la fecha de alta de sus retenciones


@dataclass(frozen=True)
class Caratula:
    contrato: ContratoConContratista
    monto: Decimal  # el del contrato (el que tenía al enviarla, si ya se envió)
    anticipos: Decimal  # Σ anticipos: su parte del monto es la que amortiza
    alta: Alta
    filas: list[Fila]  # las autorizadas anteriores y la estimación, por número
    retenciones: tuple[RetencionDelContrato, ...] = ()  # las del contrato, en su orden

    @property
    def actual(self) -> Fila:
        return self.filas[-1]

    def _suma(self, que) -> Decimal:
        return sum((que(f) for f in self.filas), CERO)

    @property
    def importe_acumulado(self) -> Decimal:
        return self.alta.ya_estimado + self._suma(lambda f: f.importe)

    @property
    def liquido_acumulado(self) -> Decimal:
        """De las estimaciones en la app (sin lo de antes de la fecha de alta)."""
        return self._suma(lambda f: f.liquido)

    @property
    def saldo_por_ejercer(self) -> Decimal:
        return self.monto - self.importe_acumulado

    @property
    def saldo_por_amortizar(self) -> Decimal:
        return self.alta.por_amortizar - self._suma(lambda f: f.amortizacion.aplicada)

    @property
    def retenido(self) -> Decimal:
        return self.alta.retenido + self._suma(lambda f: f.retenido)

    @property
    def por_retencion(self) -> list[SaldoDeRetencion]:
        """Cada retención del contrato, en su orden, con lo de su fecha de alta y lo de todas las
        filas: lo retenido de todas suma `retenido`."""
        return _saldos(self.retenciones, self.filas)

    @property
    def para_devolver(self) -> list[SaldoDeRetencion]:
        """Lo que cada retención tiene por devolver al capturar una devolución en la estimación,
        su tope: lo de la fecha de alta, más lo retenido en las autorizadas anteriores, menos lo
        devuelto en ellas y en las devoluciones que la estimación ya lleva. Lo que ella retiene
        no cuenta."""
        sin_lo_que_retiene = replace(self.actual, retenciones=())
        return _saldos(self.retenciones, [*self.filas[:-1], sin_lo_que_retiene])


# Qué anticipos cuentan (spec #805): de un contrato nuevo (sus saldos a la fecha de alta en cero:
# ya estimado, anticipo por amortizar y lo retenido a la fecha de alta de cada una de sus
# retenciones), todos; de uno que ya iba antes de la app, solo los de fecha posterior al día de su
# alta en la zona horaria de la app (`TruncDate` toma la actual, como `timezone.localdate`): los
# de hasta ese día ya van en su saldo del anticipo por amortizar y se dan por pagados. Es una
# condición que evalúa la base, sobre `AnticipoDelContrato`, porque `subcontratos.pagos` suma con
# ella en la base el anticipo que se paga. El % de la amortización sí sale de todos (`de`).
_RETUVO_ANTES_DEL_ALTA = Exists(
    RetencionDelContrato.objects.filter(contrato=OuterRef("contrato"), retenido_al_alta__gt=0)
)
ANTICIPOS_QUE_CUENTAN = (
    Q(contrato__ya_estimado=0, contrato__anticipo_por_amortizar=0) & ~_RETUVO_ANTES_DEL_ALTA
) | Q(fecha__gt=TruncDate("contrato__creado_en"))


def por_amortizar_inicial(contrato: ContratoConContratista) -> Decimal:
    """El saldo por amortizar antes de la primera estimación: el saldo del anticipo por amortizar
    a la fecha de alta (cero en un contrato nuevo) más los anticipos que cuentan
    (`ANTICIPOS_QUE_CUENTAN`): todos en un contrato nuevo; en uno que ya iba antes de la app, los
    de fecha posterior al día de su alta."""
    anticipos = AnticipoDelContrato.objects.filter(contrato=contrato).filter(ANTICIPOS_QUE_CUENTAN)
    return contrato.anticipo_por_amortizar + sum((a.monto for a in anticipos), CERO)


def por_amortizar_del_alta(contrato: ContratoConContratista) -> Decimal:
    """Lo que queda del saldo del anticipo por amortizar a la fecha de alta tras lo amortizado
    (calculado o sobrescrito) en las estimaciones autorizadas: nunca más que lo que le queda por
    amortizar al contrato, ni menos de cero."""
    if not contrato.anticipo_por_amortizar:
        return CERO
    amortizado = EstimacionDeSubcontrato.objects.filter(
        contrato=contrato, estado=EstadoDeEstimacion.AUTORIZADA
    ).aggregate(suma=Sum(Coalesce("amortizacion_sobrescrita", "amortizacion_calculada")))["suma"]
    queda = por_amortizar_inicial(contrato) - (amortizado or CERO)
    return max(min(contrato.anticipo_por_amortizar, queda), CERO)


def de(estimacion: EstimacionDeSubcontrato, renglones=()) -> Caratula:
    """La carátula hasta `estimacion`: las autorizadas anteriores y ella. Si es el borrador, su
    fila se calcula con `renglones` (los de `estimaciones`) y el contrato de hoy; las enviadas
    usan lo que congelaron."""
    contrato = estimacion.contrato
    anteriores = list(
        EstimacionDeSubcontrato.objects.filter(
            contrato=contrato, estado=EstadoDeEstimacion.AUTORIZADA
        )
        .filter(numero__lt=estimacion.numero)
        .order_by("numero")
    )
    todas = [*anteriores, estimacion]
    deducciones = {e.pk: [] for e in todas}
    devoluciones = {e.pk: [] for e in todas}
    retenciones = {e.pk: [] for e in todas}  # las guardadas: congeladas o sobrescritas
    guardadas = [e.pk for e in todas if e.pk is not None]
    for deduccion in DeduccionDeLaEstimacion.objects.filter(estimacion__in=guardadas):
        deducciones[deduccion.estimacion_id].append(deduccion)
    for devolucion in DevolucionDeRetencion.objects.filter(estimacion__in=guardadas).select_related(
        "retencion"
    ):
        devoluciones[devolucion.estimacion_id].append(devolucion)
    for suya in RetencionDeLaEstimacion.objects.filter(estimacion__in=guardadas).select_related(
        "retencion"
    ):
        retenciones[suya.estimacion_id].append(suya)
    del_contrato = list(RetencionDelContrato.objects.filter(contrato=contrato))

    if estimacion.es_borrador:
        monto, inicial = contratos.monto(contrato), por_amortizar_inicial(contrato)
    else:
        monto, inicial = estimacion.monto_del_contrato, estimacion.por_amortizar_inicial
    anticipos = sum((a.monto for a in AnticipoDelContrato.objects.filter(contrato=contrato)), CERO)
    alta = Alta(
        ya_estimado=contrato.ya_estimado,
        por_ejercer=monto - contrato.ya_estimado,
        por_amortizar=inicial,
        retenido=sum((r.retenido_al_alta for r in del_contrato), CERO),
    )

    saldo, filas = inicial, []
    for una in todas:
        if una.es_borrador:
            fila = _calculada(una, renglones, contrato, monto, anticipos, saldo)
            suyas = _retiene(fila.importe, del_contrato, retenciones[una.pk])
        else:
            fila = _congelada(una)
            suyas = _congeladas(retenciones[una.pk])
        fila = replace(
            fila,
            retenciones=suyas,
            lista_de_deducciones=deducciones[una.pk],
            devoluciones=tuple(devoluciones[una.pk]),
        )
        saldo -= fila.amortizacion.aplicada
        filas.append(fila)
    return Caratula(contrato, monto, anticipos, alta, filas, tuple(del_contrato))


def _calculada(estimacion, renglones, contrato, monto, anticipos, saldo) -> Fila:
    importe = sum((r.importe for r in renglones), CERO)
    por_descontar = -sum((r.importe for r in renglones if r.importe < 0), CERO)
    positivo = importe > 0
    return Fila(
        estimacion,
        importe,
        por_descontar,
        Sobrescribible(
            amortizar(importe, anticipos, monto, saldo=saldo) if positivo else CERO,
            estimacion.amortizacion_sobrescrita,
            estimacion.motivo_de_la_amortizacion,
        ),
        contrato.iva,
    )


def _retiene(
    importe: Decimal,
    del_contrato: list[RetencionDelContrato],
    sobrescritas: list[RetencionDeLaEstimacion],
) -> tuple[RetencionDeLaFila, ...]:
    """Las retenciones del borrador: cada una del contrato hoy, su % × el importe (nada sin
    importe positivo), con la sobrescrita y su motivo si el borrador la guarda."""
    suyas = {s.retencion_id: s for s in sobrescritas}
    return tuple(
        RetencionDeLaFila(
            retener(importe, r.porcentaje) if importe > 0 else CERO,
            suya.sobrescrita if (suya := suyas.get(r.pk)) else None,
            suya.motivo if suya else "",
            r,
        )
        for r in del_contrato
    )


def _congelada(estimacion) -> Fila:
    return Fila(
        estimacion,
        estimacion.importe,
        estimacion.por_descontar,
        Sobrescribible(
            estimacion.amortizacion_calculada,
            estimacion.amortizacion_sobrescrita,
            estimacion.motivo_de_la_amortizacion,
        ),
        estimacion.tasa_de_iva,
    )


def _congeladas(retenciones: list[RetencionDeLaEstimacion]) -> tuple[RetencionDeLaFila, ...]:
    """Las retenciones de una enviada, como las congeló al enviarse."""
    return tuple(
        RetencionDeLaFila(r.calculada, r.sobrescrita, r.motivo, r.retencion)
        for r in sorted(retenciones, key=lambda r: r.retencion_id)
    )


def saldos_autorizados(
    contratos, al: datetime.date | None = None
) -> dict[int, list[SaldoDeRetencion]]:
    """Por el pk de cada uno de `contratos`, lo que lleva cada una de sus retenciones con lo de su
    fecha de alta y lo de sus estimaciones autorizadas, sin las por autorizar ni el borrador: el
    `por_retencion` de la carátula de su última autorizada (o, sin ninguna, lo de la fecha de
    alta), con las mismas filas congeladas y en cuatro consultas para todos. Con `al`, solo las
    autorizadas hasta ese día, en la hora de la app."""
    pks = [c.pk for c in contratos]
    autorizadas = EstimacionDeSubcontrato.objects.filter(
        contrato__in=pks, estado=EstadoDeEstimacion.AUTORIZADA
    )
    if al is not None:
        autorizadas = autorizadas.filter(autorizada_en__date__lte=al)
    autorizadas = list(autorizadas.order_by("contrato", "numero"))
    suyas, devoluciones = defaultdict(list), defaultdict(list)
    for suya in RetencionDeLaEstimacion.objects.filter(estimacion__in=autorizadas).select_related(
        "retencion"
    ):
        suyas[suya.estimacion_id].append(suya)
    for devolucion in DevolucionDeRetencion.objects.filter(estimacion__in=autorizadas):
        devoluciones[devolucion.estimacion_id].append(devolucion)
    filas = defaultdict(list)
    for una in autorizadas:
        fila = replace(
            _congelada(una),
            retenciones=_congeladas(suyas[una.pk]),
            devoluciones=tuple(devoluciones[una.pk]),
        )
        filas[una.contrato_id].append(fila)
    retenciones = defaultdict(list)
    for retencion in RetencionDelContrato.objects.filter(contrato__in=pks):
        retenciones[retencion.contrato_id].append(retencion)
    return {pk: _saldos(retenciones[pk], filas[pk]) for pk in pks}


def devuelto_en_cada_estimacion() -> Coalesce:
    """Σ devoluciones de retención de cada estimación de una consulta de
    `EstimacionDeSubcontrato`, en la misma consulta; cero si no lleva ninguna. La aritmética de
    `Fila.devuelto`, para quien lee muchas a la vez."""
    return _suma_en_cada_estimacion(DevolucionDeRetencion, "monto")


def retenido_en_cada_estimacion() -> Coalesce:
    """Σ retenciones aplicadas de cada estimación enviada de una consulta de
    `EstimacionDeSubcontrato`, en la misma consulta; cero si no lleva ninguna. La aritmética de
    `Fila.retenido`, para quien lee muchas a la vez: la regla de `Sobrescribible.aplicada` (la
    sobrescrita si la hay; si no, la calculada que congeló), en la base."""
    return _suma_en_cada_estimacion(RetencionDeLaEstimacion, Coalesce("sobrescrita", "calculada"))


def _suma_en_cada_estimacion(modelo, que) -> Coalesce:
    """Σ `que` de las filas de `modelo` (con su `estimacion`) de cada estimación de la
    consulta, como subconsulta; cero si no lleva ninguna."""
    suma = (
        modelo.objects.filter(estimacion=OuterRef("pk"))
        .values("estimacion")
        .annotate(suma=Sum(que))
        .values("suma")
    )
    return Coalesce(
        Subquery(suma), Value(CERO), output_field=DecimalField(max_digits=16, decimal_places=2)
    )
