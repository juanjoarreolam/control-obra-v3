"""Lo retenido a los contratistas de una obra (spec #3): por contrato con contratista y por
retención, lo retenido, lo devuelto y lo por devolver, con el total por contratista y el de la
obra. Cuentan lo retenido a la fecha de alta y las estimaciones autorizadas, no las por autorizar
ni el borrador; la aritmética es la de la carátula (`caratula.saldos_autorizados`).

    de_la_obra(obra) -> LoRetenido

Entran los contratos autorizados de la obra que llevan retenciones: el alta de uno en borrador o
por autorizar aún puede cambiar, y sin autorizar no se estima. Los contratistas van por nombre y
sus contratos, por número.
"""

from dataclasses import dataclass
from decimal import Decimal

from cuentas.models import Contratista
from subcontratos import caratula
from subcontratos.caratula import SaldoDeRetencion
from subcontratos.models import ContratoConContratista, EstadoDeContrato

CERO = Decimal("0.00")


@dataclass(frozen=True)
class Totales:
    retenido: Decimal
    devuelto: Decimal

    @property
    def por_devolver(self) -> Decimal:
        return self.retenido - self.devuelto


def _suma(saldos) -> Totales:
    saldos = list(saldos)
    return Totales(sum((s.retenido for s in saldos), CERO), sum((s.devuelto for s in saldos), CERO))


@dataclass(frozen=True)
class DelContrato:
    contrato: ContratoConContratista
    saldos: list[SaldoDeRetencion]  # uno por retención, en el orden de las del contrato


@dataclass(frozen=True)
class DelContratista:
    contratista: Contratista
    contratos: list[DelContrato]

    @property
    def saldos(self) -> list[SaldoDeRetencion]:
        return [s for c in self.contratos for s in c.saldos]

    @property
    def total(self) -> Totales:
        return _suma(self.saldos)


@dataclass(frozen=True)
class LoRetenido:
    contratistas: list[DelContratista]

    @property
    def total(self) -> Totales:
        return _suma(s for c in self.contratistas for s in c.saldos)


def de_la_obra(obra) -> LoRetenido:
    contratos = list(
        ContratoConContratista.objects.filter(obra=obra, estado=EstadoDeContrato.AUTORIZADO)
        .select_related("contratista")
        .order_by("contratista__nombre", "numero")
    )
    saldos = caratula.saldos_autorizados(contratos)
    por_contratista: dict[int, DelContratista] = {}
    for contrato in contratos:
        if not saldos[contrato.pk]:
            continue
        del_contratista = por_contratista.setdefault(
            contrato.contratista_id, DelContratista(contrato.contratista, [])
        )
        del_contratista.contratos.append(DelContrato(contrato, saldos[contrato.pk]))
    return LoRetenido(list(por_contratista.values()))
