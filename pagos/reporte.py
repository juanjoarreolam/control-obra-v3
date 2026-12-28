"""El reporte de pagos (spec #35): de una semana o una quincena, por empresa y obra, lo pagado en el
periodo, lo programado para él y el pasivo al cierre, con los filtros de empresa y de obra y el
acceso de lo por pagar.

    de(usuario, tipo, dia, *, empresa=None, obra=None) -> Reporte
    SEMANA, QUINCENA   # los tipos de periodo (`Tipo`)

El periodo es la semana (de lunes a domingo, la misma para todas las obras, no la que elige cada
obra) o la quincena (del 1 al 15, o del 16 al fin de mes) que contiene `dia` (`cuentas.periodos`);
su cierre es su último día. Por empresa y obra junta:

- **Lo pagado**: los pagos de pedidos, de estimaciones y del anticipo con fecha en el periodo.
  Cada renglón de una transferencia cuenta en la obra y la empresa de su pedido, el que dice
  `compras.cuadre` (una transferencia de dos obras se reparte entre ellas); el que no es de
  ninguno, el de una factura sin liga que sí cuenta, en ninguna.
- **Lo programado**: los documentos de lo por pagar cuya fecha programada vigente (la que puso
  contabilidad o, si no puso ninguna, la de vencimiento) cae en el periodo, con el saldo que
  tenían al cierre; uno sin saldo al cierre no sale.
- **El pasivo al cierre**: todo lo por pagar al cierre (`lo_por_pagar.al_cierre`), dividido en
  **vencido**, lo que venció antes del cierre, y **por vencer**: lo que vence ese mismo día o
  después, y lo por facturar, que no vence. Lo retenido a contratistas por devolver al cierre
  (`lo_retenido`) va aparte.

Se recalcula con lo que la app sabe hoy, no con una foto de cada periodo: cada documento entra por
su fecha (la factura, por la suya, en la hora de la app; lo por facturar, por la emisión de su
pedido; la estimación y su retención, por su autorización; el anticipo, por la autorización de su
contrato o del cambio que lo agregó), y cuentan los pagos con fecha hasta el cierre. Un pago que se
registra hoy con fecha atrasada cambia el reporte de ese periodo.

Entran las obras donde el usuario abre Pagos (`acceso.PAGOS`), con los filtros de lo por pagar
(`empresa`: una `Empresa` o `filtro.SIN_EMPRESA`; sin ella, todas). Un grupo sin nada pagado,
programado, por pagar ni retenido no sale. Los grupos van por obra y, dentro, por empresa, por
nombre, y al final los contratos sin empresa; lo programado de cada uno, por fecha programada. Los
importes van con IVA, como lo por pagar; lo retenido, como se retuvo.
"""

import datetime
import enum
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import QuerySet, Sum
from django.utils.formats import date_format

from compras import pagos as de_compras
from compras.models import Empresa
from cuentas import periodos
from cuentas.fechas import fecha as escrita
from obras.models import Obra
from pagos import filtro, lo_por_pagar, lo_retenido
from pagos.lo_por_pagar import Color, Renglon
from subcontratos.models import PagoDelContrato

CERO = Decimal("0.00")


class Tipo(enum.StrEnum):
    """De qué es el reporte: de una semana o de una quincena."""

    SEMANA = "semana"
    QUINCENA = "quincena"

    @property
    def etiqueta(self) -> str:
        return {Tipo.SEMANA: "Semana", Tipo.QUINCENA: "Quincena"}[self]

    def periodo(self, dia: datetime.date) -> periodos.Periodo:
        """La semana o la quincena que contiene `dia`."""
        return periodos.semana(dia) if self is Tipo.SEMANA else periodos.quincena(dia)


SEMANA, QUINCENA = Tipo.SEMANA, Tipo.QUINCENA


def _suma(renglones: Iterable[Renglon]) -> Decimal:
    return sum((r.saldo for r in renglones), CERO)


@dataclass(frozen=True)
class Grupo:
    """Lo de una empresa en una obra; sin empresa, lo de los contratos con contratista de antes
    de Pagos que aún no la tienen. Cada documento, con su saldo al cierre."""

    obra: Obra
    empresa: Empresa | None
    pagado: Decimal  # en el periodo
    de_lo_programado: list[Renglon]  # programados en el periodo, con saldo al cierre
    de_lo_vencido: list[Renglon]  # vencidos al cierre
    de_lo_por_vencer: list[Renglon]  # lo demás por pagar al cierre
    retenido: Decimal  # por devolver al cierre

    @property
    def programado(self) -> Decimal:
        return _suma(self.de_lo_programado)

    @property
    def vencido(self) -> Decimal:
        return _suma(self.de_lo_vencido)

    @property
    def por_vencer(self) -> Decimal:
        return _suma(self.de_lo_por_vencer)


@dataclass(frozen=True)
class Reporte:
    tipo: Tipo
    periodo: periodos.Periodo
    grupos: list[Grupo]

    @property
    def cierre(self) -> datetime.date:
        return self.periodo.fin

    @property
    def al_cierre(self) -> str:
        """«al 8 Nov»: contra qué día se dividió el pasivo en vencido y por vencer, para sus
        encabezados."""
        return f"al {date_format(self.cierre, 'j M')}"

    @property
    def titulo(self) -> str:
        """«Semana del 02/11/2026 al 08/11/2026»."""
        return f"{self.tipo.etiqueta} del {escrita(self.periodo.inicio)} al {escrita(self.cierre)}"

    @property
    def de_lo_programado(self) -> list[Renglon]:
        """Lo programado de todos los grupos, en su orden."""
        return [r for g in self.grupos for r in g.de_lo_programado]

    @property
    def pagado(self) -> Decimal:
        return sum((g.pagado for g in self.grupos), CERO)

    @property
    def programado(self) -> Decimal:
        return sum((g.programado for g in self.grupos), CERO)

    @property
    def vencido(self) -> Decimal:
        return sum((g.vencido for g in self.grupos), CERO)

    @property
    def por_vencer(self) -> Decimal:
        return sum((g.por_vencer for g in self.grupos), CERO)

    @property
    def retenido(self) -> Decimal:
        return sum((g.retenido for g in self.grupos), CERO)


def de(
    usuario,
    tipo: Tipo,
    dia: datetime.date,
    *,
    empresa: Empresa | filtro.SinEmpresa | None = None,
    obra: Obra | None = None,
) -> Reporte:
    periodo = tipo.periodo(dia)
    cierre = periodo.fin
    grupos: dict[tuple[int, int | None], _Armado] = {}

    def del_grupo(la_obra: Obra, la_empresa: Empresa | None) -> _Armado:
        clave = (la_obra.pk, la_empresa.pk if la_empresa else None)
        return grupos.setdefault(clave, _Armado(la_obra, la_empresa))

    for renglon in lo_por_pagar.al_cierre(usuario, cierre, empresa=empresa, obra=obra).renglones:
        suyo = del_grupo(renglon.obra, renglon.empresa)
        if renglon.color is Color.VENCIDO:
            suyo.de_lo_vencido.append(renglon)
        else:
            suyo.de_lo_por_vencer.append(renglon)
        if renglon.programada is not None and renglon.programada in periodo:
            suyo.de_lo_programado.append(renglon)
    for del_contrato in lo_retenido.de(usuario, empresa=empresa, obra=obra, al=cierre).contratos:
        contrato = del_contrato.contrato
        del_grupo(contrato.obra, contrato.empresa).retenido += del_contrato.total.por_devolver
    pagado = _pagado(lo_por_pagar.obras(usuario, obra), periodo, empresa)
    obras = Obra.objects.in_bulk({o for o, _ in pagado})
    empresas = Empresa.objects.in_bulk({e for _, e in pagado if e is not None})
    for (obra_pk, empresa_pk), monto in pagado.items():
        del_grupo(obras[obra_pk], empresas.get(empresa_pk)).pagado += monto
    con_algo = [g.grupo() for g in grupos.values() if g.lleva_algo]
    con_algo.sort(
        key=lambda g: (
            g.obra.nombre,
            g.obra.pk,
            g.empresa is None,
            g.empresa.nombre if g.empresa else "",
        )
    )
    return Reporte(tipo, periodo, con_algo)


class _Armado:
    """Un grupo mientras se junta lo suyo."""

    def __init__(self, obra: Obra, empresa: Empresa | None):
        self.obra, self.empresa = obra, empresa
        self.pagado = self.retenido = CERO
        self.de_lo_programado: list[Renglon] = []
        self.de_lo_vencido: list[Renglon] = []
        self.de_lo_por_vencer: list[Renglon] = []

    @property
    def lleva_algo(self) -> bool:
        return bool(self.pagado or self.retenido or self.de_lo_vencido or self.de_lo_por_vencer)

    def grupo(self) -> Grupo:
        return Grupo(**vars(self))


def _pagado(
    sus_obras: QuerySet[Obra], periodo: periodos.Periodo, empresa
) -> dict[tuple[int, int | None], Decimal]:
    """Lo pagado con fecha en el periodo, por obra y empresa (sus pk): de los pedidos (cada
    renglón de una transferencia, por su fecha, en la obra y la empresa de su pedido:
    `compras.pagos.en_la_obra_de_su_pedido`) y de los contratos con contratista de esas obras, de
    la empresa del filtro. Dos consultas."""
    de_los_pedidos = filtro.de_la_empresa(
        de_compras.en_la_obra_de_su_pedido().filter(
            obra_de_su_pedido__in=sus_obras,
            transferencia__fecha__gte=periodo.inicio,
            transferencia__fecha__lte=periodo.fin,
        ),
        empresa,
        "empresa_de_su_pedido",
    )
    de_los_contratos = filtro.de_la_empresa(
        PagoDelContrato.objects.filter(
            contrato__obra__in=sus_obras, fecha__gte=periodo.inicio, fecha__lte=periodo.fin
        ),
        empresa,
        "contrato__empresa",
    )
    pagado: dict[tuple[int, int | None], Decimal] = {}
    for pagos, obra, empresa_de in (
        (de_los_pedidos, "obra_de_su_pedido", "empresa_de_su_pedido"),
        (de_los_contratos, "contrato__obra", "contrato__empresa"),
    ):
        for obra_pk, empresa_pk, suma in (
            pagos.values(obra, empresa_de)
            .annotate(suma=Sum("monto"))
            .order_by()
            .values_list(obra, empresa_de, "suma")
        ):
            pagado[(obra_pk, empresa_pk)] = pagado.get((obra_pk, empresa_pk), CERO) + suma
    return pagado
