"""Lo retenido a los contratistas de una obra (spec #3): por contrato con contratista y por
retención, lo retenido, lo devuelto y lo por devolver, con el total por contratista y el de la
obra. Cuentan lo retenido a la fecha de alta y las estimaciones autorizadas, no las por autorizar
ni el borrador; la aritmética es la de la carátula (`caratula.saldos_autorizados`).

    de_la_obra(obra) -> LoRetenido

Entran solo los contratos autorizados de la obra que llevan retenciones: el alta de uno en
borrador o por autorizar aún puede cambiar, y sin autorizar no se estima. Los contratistas van por
nombre y sus contratos, por número.

Lo por devolver de una retención no baja de cero: si se le devolvió más de lo retenido (una
liberación que la migración `0012` pasó a devolución, de un contrato al que no se le capturó lo
retenido a la fecha de alta), aquí es cero, no resta del total del contratista ni del de la obra,
y su renglón avisa que falta capturar lo retenido a la fecha de alta.
"""

from dataclasses import dataclass
from decimal import Decimal

from cuentas.models import Contratista
from subcontratos import caratula
from subcontratos.caratula import SaldoDeRetencion
from subcontratos.models import ContratoConContratista, EstadoDeContrato

CERO = Decimal("0.00")


@dataclass(frozen=True)
class Renglon:
    """Una retención de un contrato: su saldo (el de la carátula) y lo que tiene por devolver,
    que aquí no baja de cero."""

    saldo: SaldoDeRetencion

    @property
    def por_devolver(self) -> Decimal:
        return max(self.saldo.por_devolver, CERO)

    @property
    def falta_lo_retenido_al_alta(self) -> bool:
        """Se le devolvió más de lo retenido: le falta lo retenido a la fecha de alta."""
        return self.saldo.por_devolver < 0


@dataclass(frozen=True)
class Totales:
    """Lo de unos renglones: la suma de lo retenido, de lo devuelto y de lo por devolver de cada
    uno (el devuelto de más suma cero)."""

    retenido: Decimal
    devuelto: Decimal
    por_devolver: Decimal


def _suma(renglones) -> Totales:
    renglones = list(renglones)
    return Totales(
        sum((r.saldo.retenido for r in renglones), CERO),
        sum((r.saldo.devuelto for r in renglones), CERO),
        sum((r.por_devolver for r in renglones), CERO),
    )


@dataclass(frozen=True)
class DelContrato:
    contrato: ContratoConContratista
    saldos: list[SaldoDeRetencion]  # uno por retención, en el orden de las del contrato

    @property
    def renglones(self) -> list[Renglon]:
        return [Renglon(s) for s in self.saldos]


@dataclass(frozen=True)
class DelContratista:
    contratista: Contratista
    contratos: list[DelContrato]

    @property
    def renglones(self) -> list[Renglon]:
        return [r for c in self.contratos for r in c.renglones]

    @property
    def total(self) -> Totales:
        return _suma(self.renglones)


@dataclass(frozen=True)
class LoRetenido:
    contratistas: list[DelContratista]

    @property
    def total(self) -> Totales:
        return _suma(r for c in self.contratistas for r in c.renglones)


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
