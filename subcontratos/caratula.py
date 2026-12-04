"""La carátula de una estimación de subcontrato (#227, ADR 0012): una fila por cada estimación
autorizada del contrato hasta ella y ella, con sus montos, y los saldos del contrato que arrancan
en sus tres saldos a la fecha de alta. La misma aritmética para un subcontrato con IVA y un
destajo con todo en cero (entonces el líquido es el importe).

    de(estimacion, renglones=()) -> Caratula   # renglones: los del borrador (`estimaciones`)
    amortizar(importe, anticipos, monto, *, saldo) / retener(importe, %) / iva(subtotal, %)
    por_amortizar_inicial(contrato) -> Decimal
    ANTICIPOS_QUE_CUENTAN: Q   # sobre AnticipoDelContrato; la leen también los pagos

- **Importe** del periodo: Σ renglones (cada uno, la diferencia de dos acumulados desde el paso
  base, en `estimaciones`). Los negativos (avance
  que bajó) ya van restados: son lo **por descontar**, que la carátula muestra aparte.
- **Amortización**: lo que los anticipos del contrato representan de su monto, aplicado al
  importe, hasta agotar el saldo por amortizar (`cobro.caratula.amortizar`). Un solo saldo para
  todos los anticipos: arranca en `por_amortizar_inicial`.
- **Subtotal** = importe - amortización; **IVA** = % del contrato × subtotal.
- **Retención** = % del contrato × importe (sin IVA). Una **liberación** es una retención
  sobrescrita negativa, con su motivo como nota.
- **Líquido** = subtotal + IVA - retención - deducciones.

Amortización y retención se sobrescriben con motivo; la calculada se conserva. Con importe cero
o negativo (un borrador que no se envía) no hay amortización ni retención.

Una estimación enviada usa solo lo que congeló (`estimaciones.enviar`): ni un anticipo nuevo ni
otro monto del contrato cambian su fila ni sus saldos.
"""

from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.db.models import Q
from django.db.models.functions import TruncDate

from cobro import caratula as del_cliente
from cobro.contratos import centavos
from subcontratos import contratos
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    DeduccionDeLaEstimacion,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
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
class Fila:
    estimacion: EstimacionDeSubcontrato
    importe: Decimal  # neto: ya sin lo por descontar
    por_descontar: Decimal  # lo que bajó (renglones negativos), en positivo
    amortizacion: Sobrescribible
    tasa_de_iva: Decimal
    retencion: Sobrescribible
    lista_de_deducciones: list[DeduccionDeLaEstimacion] = field(default_factory=list)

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
    def liquido(self) -> Decimal:
        return self.subtotal + self.iva - self.retencion.aplicada - self.deducciones


@dataclass(frozen=True)
class Alta:
    """Los saldos del contrato a la fecha de alta, antes de su primera estimación."""

    ya_estimado: Decimal
    por_ejercer: Decimal
    por_amortizar: Decimal
    retenido: Decimal


@dataclass(frozen=True)
class Caratula:
    contrato: ContratoConContratista
    monto: Decimal  # el del contrato (el que tenía al enviarla, si ya se envió)
    anticipos: Decimal  # Σ anticipos: su parte del monto es la que amortiza
    alta: Alta
    filas: list[Fila]  # las autorizadas anteriores y la estimación, por número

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
        return self.alta.retenido + self._suma(lambda f: f.retencion.aplicada)


# Qué anticipos cuentan (spec #805): de un contrato nuevo (sus tres saldos a la fecha de alta en
# cero), todos; de uno que ya iba antes de la app, solo los de fecha posterior al día de su alta en
# la zona horaria de la app (`TruncDate` toma la actual, como `timezone.localdate`): los de hasta
# ese día ya van en su saldo del anticipo por amortizar y se dan por pagados. Es una condición que
# evalúa la base, sobre `AnticipoDelContrato`, porque `subcontratos.pagos` suma con ella en la
# base el anticipo que se paga. El % de la amortización sí sale de todos (`de`).
ANTICIPOS_QUE_CUENTAN = Q(
    contrato__ya_estimado=0, contrato__anticipo_por_amortizar=0, contrato__retencion_acumulada=0
) | Q(fecha__gt=TruncDate("contrato__creado_en"))


def por_amortizar_inicial(contrato: ContratoConContratista) -> Decimal:
    """El saldo por amortizar antes de la primera estimación: el saldo del anticipo por amortizar
    a la fecha de alta (cero en un contrato nuevo) más los anticipos que cuentan
    (`ANTICIPOS_QUE_CUENTAN`): todos en un contrato nuevo; en uno que ya iba antes de la app, los
    de fecha posterior al día de su alta."""
    anticipos = AnticipoDelContrato.objects.filter(contrato=contrato).filter(ANTICIPOS_QUE_CUENTAN)
    return contrato.anticipo_por_amortizar + sum((a.monto for a in anticipos), CERO)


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
    guardadas = [e.pk for e in todas if e.pk is not None]
    for deduccion in DeduccionDeLaEstimacion.objects.filter(estimacion__in=guardadas):
        deducciones[deduccion.estimacion_id].append(deduccion)

    if estimacion.es_borrador:
        monto, inicial = contratos.monto(contrato), por_amortizar_inicial(contrato)
    else:
        monto, inicial = estimacion.monto_del_contrato, estimacion.por_amortizar_inicial
    anticipos = sum((a.monto for a in AnticipoDelContrato.objects.filter(contrato=contrato)), CERO)
    alta = Alta(
        ya_estimado=contrato.ya_estimado,
        por_ejercer=monto - contrato.ya_estimado,
        por_amortizar=inicial,
        retenido=contrato.retencion_acumulada,
    )

    saldo, filas = inicial, []
    for una in todas:
        if una.es_borrador:
            fila = _calculada(una, renglones, contrato, monto, anticipos, saldo)
        else:
            fila = _congelada(una)
        fila = replace(fila, lista_de_deducciones=deducciones[una.pk])
        saldo -= fila.amortizacion.aplicada
        filas.append(fila)
    return Caratula(contrato, monto, anticipos, alta, filas)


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
        Sobrescribible(
            retener(importe, contrato.retencion) if positivo else CERO,
            estimacion.retencion_sobrescrita,
            estimacion.motivo_de_la_retencion,
        ),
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
        Sobrescribible(
            estimacion.retencion_calculada,
            estimacion.retencion_sobrescrita,
            estimacion.motivo_de_la_retencion,
        ),
    )
