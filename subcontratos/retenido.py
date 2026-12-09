"""Lo retenido a los contratistas (spec #3; varias obras desde la spec #35): por obra, por
contrato con contratista y por retención, lo retenido, lo devuelto y lo por devolver, con el total
por contratista dentro de cada obra, el de cada obra y el de todas. Cuentan lo retenido a la fecha
de alta y las estimaciones autorizadas, no las por autorizar ni el borrador; la aritmética es la
de la carátula (`caratula.saldos_autorizados`). La pantalla está en Pagos, que elige los contratos
(las obras que ve el usuario y sus filtros).

    de_los_contratos(contratos, al=None) -> LoRetenido   # de una consulta de contratos con
                                                         # contratista; con `al`, al cierre de
                                                         # ese día
    que_entran(contratos, al=None) -> QuerySet           # los de esa consulta que entran
    con_algo_retenido(contratos) -> QuerySet             # los que entran y ya retuvieron algo:
                                                         # a su fecha de alta o en una
                                                         # estimación autorizada
    lo_retenido.contratos -> [DelContrato]               # los de todas sus obras, cada uno con
                                                         # su total (`total`)

Entran solo los contratos autorizados que llevan retenciones: el alta de uno en borrador o por
autorizar aún puede cambiar, y sin autorizar no se estima. Las obras van por nombre; dentro de
cada una, los contratistas por nombre y sus contratos, por número. Un contratista con contratos en
dos obras sale en cada una, con su propio total.

Al cierre de un día (`al`, el pasivo del reporte de pagos), con lo que la app sabe hoy: entran los
contratos autorizados hasta ese día, con lo retenido a su fecha de alta, y de sus estimaciones, las
autorizadas hasta ese día, cada día en la hora de la app.

Lo por devolver de una retención no baja de cero: si se le devolvió más de lo retenido (una
liberación que la migración `0012` pasó a devolución, de un contrato al que no se le capturó lo
retenido a la fecha de alta), aquí es cero, no resta del total del contratista, ni del de la obra
ni del general, y su renglón avisa que falta capturar lo retenido a la fecha de alta.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Exists, OuterRef, QuerySet

from cuentas.models import Contratista
from obras.models import Obra
from subcontratos import caratula
from subcontratos.caratula import SaldoDeRetencion
from subcontratos.models import (
    ContratoConContratista,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    RetencionDelContrato,
)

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

    @property
    def total(self) -> Totales:
        return _suma(self.renglones)


@dataclass(frozen=True)
class DelContratista:
    """Los contratos de un contratista en una obra."""

    contratista: Contratista
    contratos: list[DelContrato]

    @property
    def renglones(self) -> list[Renglon]:
        return [r for c in self.contratos for r in c.renglones]

    @property
    def total(self) -> Totales:
        return _suma(self.renglones)


@dataclass(frozen=True)
class DeLaObra:
    obra: Obra
    contratistas: list[DelContratista]

    @property
    def renglones(self) -> list[Renglon]:
        return [r for c in self.contratistas for r in c.renglones]

    @property
    def total(self) -> Totales:
        return _suma(self.renglones)


@dataclass(frozen=True)
class LoRetenido:
    obras: list[DeLaObra]

    @property
    def contratos(self) -> list[DelContrato]:
        """Los de todas sus obras, en su orden: por obra y por contratista."""
        return [c for o in self.obras for d in o.contratistas for c in d.contratos]

    @property
    def total(self) -> Totales:
        return _suma(r for o in self.obras for r in o.renglones)


def que_entran(
    contratos: QuerySet[ContratoConContratista], al: datetime.date | None = None
) -> QuerySet[ContratoConContratista]:
    """Los de `contratos` que entran a lo retenido: autorizados (con `al`, hasta ese día) y con
    alguna retención."""
    con_retenciones = Exists(RetencionDelContrato.objects.filter(contrato=OuterRef("pk")))
    entran = contratos.filter(con_retenciones, estado=EstadoDeContrato.AUTORIZADO)
    return entran if al is None else entran.filter(autorizado_en__date__lte=al)


def con_algo_retenido(
    contratos: QuerySet[ContratoConContratista],
) -> QuerySet[ContratoConContratista]:
    """Los de `contratos` que entran a lo retenido y ya retuvieron algo: a su fecha de alta o en
    una estimación autorizada, con la aritmética de la carátula. Uno con sus retenciones en cero
    entra a lo retenido, pero no retuvo nada."""
    al_alta = RetencionDelContrato.objects.filter(contrato=OuterRef("pk"), retenido_al_alta__gt=0)
    en_una_estimacion = (
        EstimacionDeSubcontrato.objects.filter(
            contrato=OuterRef("pk"), estado=EstadoDeEstimacion.AUTORIZADA
        )
        .annotate(retenido=caratula.retenido_en_cada_estimacion())
        .filter(retenido__gt=0)
    )
    return que_entran(contratos).filter(Exists(al_alta) | Exists(en_una_estimacion))


def de_los_contratos(
    contratos: QuerySet[ContratoConContratista], al: datetime.date | None = None
) -> LoRetenido:
    elegidos = list(
        que_entran(contratos, al)
        .select_related("obra", "contratista", "empresa")
        .order_by("obra__nombre", "obra_id", "contratista__nombre", "numero")
    )
    saldos = caratula.saldos_autorizados(elegidos, al)
    por_obra: dict[int, DeLaObra] = {}
    por_contratista: dict[tuple[int, int], DelContratista] = {}
    for contrato in elegidos:
        de_la_obra = por_obra.setdefault(contrato.obra_id, DeLaObra(contrato.obra, []))
        clave = (contrato.obra_id, contrato.contratista_id)
        if clave not in por_contratista:
            por_contratista[clave] = DelContratista(contrato.contratista, [])
            de_la_obra.contratistas.append(por_contratista[clave])
        por_contratista[clave].contratos.append(DelContrato(contrato, saldos[contrato.pk]))
    return LoRetenido(list(por_obra.values()))
