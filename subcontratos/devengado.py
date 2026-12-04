"""Devengado de contratista (ADR 0016): lo que un contratista ya ganó por su avance capturado,
estimado o no. Es el costo real de los subcontratos y destajos en el reporte de costo.

    de_la_obra(obra, al) -> [DelContrato]   # los autorizados a más tardar `al`, por número
    por_dia(obra, al) -> {fecha: importe}   # lo que cambió el devengado de la obra cada día

    del_contrato.por_partida -> {(pk de la partida, pk del lote): importe}   # sin IVA
    del_contrato.alcance -> {(pk de la partida, pk del lote)}   # el de ese día
    del_contrato.devengado / .ya_estimado / .estimado / .pagado

Por cada partida × lote del alcance (vigente, o quitada por un cambio) que entró al contrato a
más tardar el día `al`: precio × (paso de ese día - paso base) / 100, a centavos por renglón.
El paso de ese día es el de `avance.capturas.pasos(al=)` (por fecha de captura) o, si se quitó a
más tardar ese día, el paso con que salió. Es la regla del borrador de la estimación
(`estimaciones`) con el paso base como anterior: lo que bajó resta, y sin estimaciones
autorizadas el devengado de cada partida × lote es el renglón que propondría el borrador con fin
en `al`. El precio es el de hoy del renglón del alcance (un cambio de precio lo reescribe). El
`alcance` del contrato ese día son las partidas × lote que ya entraron y no se han quitado.

Un contrato cuenta desde el día en que se autorizó: antes de ese día no está, ni lo que ya traía
estimado. Al lado: `ya_estimado`, el importe ya estimado a la fecha de alta (lo de antes de la
app); el `estimado`, la suma de las estimaciones autorizadas a más tardar `al` (sin IVA: el
importe del periodo); y lo `pagado` con fecha a más tardar `al` (con IVA, estimaciones y
anticipo). Todo se calcula al consultar; quién lo ve lo decide la pantalla.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from django.db.models import Sum

from avance import capturas
from subcontratos import contratos, estimaciones
from subcontratos.models import (
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    PagoDelContrato,
    PartidaDelAlcance,
)

CERO = Decimal(0)


@dataclass(frozen=True)
class DelContrato:
    contrato: ContratoConContratista
    por_partida: dict[tuple[int, int | None], Decimal]
    alcance: set[tuple[int, int | None]]
    estimado: Decimal
    pagado: Decimal

    @property
    def devengado(self) -> Decimal:
        return sum(self.por_partida.values(), CERO)

    @property
    def ya_estimado(self) -> Decimal:
        return self.contrato.ya_estimado


def de_la_obra(obra, al: datetime.date) -> list[DelContrato]:
    """Los contratos autorizados de la obra a más tardar el día `al`, con lo devengado, estimado y
    pagado a esa fecha. Cinco consultas, sin importar cuántos contratos ni partidas."""
    autorizados = _autorizados(obra, al)
    filas = _del_alcance(autorizados, al)
    validados = capturas.pasos([f.par for f in filas], al=al)
    por_contrato: dict[int, dict] = {c.pk: {} for c in autorizados}
    alcance: dict[int, set] = {c.pk: set() for c in autorizados}
    for fila in filas:
        if fila.quitada_el is None or fila.quitada_el > al:
            alcance[fila.contrato].add(fila.par)
        paso = estimaciones.paso_al(fila, validados[fila.par], al)
        if paso != fila.paso_base:
            de_este = por_contrato[fila.contrato]
            importe = contratos.importe(fila.precio, fila.paso_base, paso)
            de_este[fila.par] = de_este.get(fila.par, CERO) + importe
    estimado = _por_contrato(
        EstimacionDeSubcontrato.objects.filter(
            contrato__in=autorizados,
            estado=EstadoDeEstimacion.AUTORIZADA,
            autorizada_en__date__lte=al,
        ),
        "importe",
    )
    pagado = _por_contrato(
        PagoDelContrato.objects.filter(contrato__in=autorizados, fecha__lte=al), "monto"
    )
    return [
        DelContrato(
            contrato=c,
            por_partida={par: importe for par, importe in por_contrato[c.pk].items() if importe},
            alcance=alcance[c.pk],
            estimado=estimado.get(c.pk, CERO),
            pagado=pagado.get(c.pk, CERO),
        )
        for c in autorizados
    ]


def por_dia(obra, al: datetime.date) -> dict[datetime.date, Decimal]:
    """Lo que cambió el devengado de los contratos autorizados de la obra cada día hasta `al`
    (por fecha de captura del paso, o el día en que se quitó la partida), solo los días con
    cambio: lo de los días hasta F suma el devengado de `de_la_obra(obra, F)`, centavo a centavo.
    Tres consultas."""
    filas = _del_alcance(_autorizados(obra, al), al)
    cambios = capturas.cambios_de_paso([f.par for f in filas], al=al)
    cambio_por_dia: dict[datetime.date, Decimal] = {}
    for fila in filas:
        de_la_pareja = cambios.get(fila.par, [])
        entro_el, quitada = fila.entro_el, fila.quitada_el
        dias = {entro_el, *(c.fecha for c in de_la_pareja if c.fecha > entro_el)}
        if quitada is not None and quitada <= al:
            dias = {d for d in dias if d < quitada} | {quitada}
        anterior = CERO
        for dia in sorted(dias):
            validado = next((c.paso for c in reversed(de_la_pareja) if c.fecha <= dia), 0)
            paso = estimaciones.paso_al(fila, validado, dia)
            importe = contratos.importe(fila.precio, fila.paso_base, paso)
            if importe != anterior:
                cambio_por_dia[dia] = cambio_por_dia.get(dia, CERO) + importe - anterior
                anterior = importe
    return {dia: importe for dia, importe in sorted(cambio_por_dia.items()) if importe}


def _autorizados(obra, al) -> list[ContratoConContratista]:
    """Los autorizados a más tardar `al`: uno posterior no cuenta, ni lo que ya traía estimado."""
    return list(
        ContratoConContratista.objects.filter(
            obra=obra, estado=EstadoDeContrato.AUTORIZADO, autorizado_en__date__lte=al
        )
        .select_related("contratista")
        .order_by("numero")
    )


class _DelAlcance(NamedTuple):
    """Una partida × lote del alcance, con lo que la regla del devengado lee de ella."""

    contrato: int  # su pk
    partida: int
    lote: int | None
    precio: Decimal
    paso_base: int
    entro_el: datetime.date
    quitada_el: datetime.date | None
    paso_al_quitar: int | None

    @property
    def par(self) -> tuple[int, int | None]:
        return (self.partida, self.lote)


def _del_alcance(contratos, al) -> list[_DelAlcance]:
    """Las partidas × lote del alcance de los contratos que entraron a más tardar `al`."""
    return [
        _DelAlcance(*fila)
        for fila in PartidaDelAlcance.objects.filter(
            renglon__contrato__in=contratos, paso_base__isnull=False, entro_el__lte=al
        ).values_list(
            "renglon__contrato",
            "partida",
            "lote",
            "renglon__precio",
            "paso_base",
            "entro_el",
            "quitada_el",
            "paso_al_quitar",
        )
    ]


def _por_contrato(filas, campo: str) -> dict[int, Decimal]:
    return dict(
        filas.order_by()
        .values("contrato")
        .annotate(total=Sum(campo))
        .values_list("contrato", "total")
    )
