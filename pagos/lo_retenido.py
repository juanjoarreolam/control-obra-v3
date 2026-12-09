"""Lo retenido a los contratistas de todas las obras del usuario (spec #35): por obra, por
contratista, por contrato y por retención, lo retenido, lo devuelto y lo por devolver, con los
filtros de empresa y de obra. La aritmética es la de Subcontratos (`subcontratos.retenido`).

    de(usuario, *, empresa=None, obra=None, al=None) -> retenido.LoRetenido
                                             # con `al`, al cierre de ese día (`retenido`):
                                             # lo retenido del pasivo del reporte de pagos
    empresas(usuario) -> QuerySet[Empresa]   # las de los contratos con algo retenido

Entran las obras donde el usuario abre Pagos (`acceso.PAGOS`: «Ver pagos» o «Registrar pagos», y
además ver costos). `empresa` es una `Empresa` o `filtro.SIN_EMPRESA`; sin ella, todas.
"""

import datetime

from compras.models import Empresa
from obras.models import Obra
from pagos import acceso, filtro
from subcontratos import retenido
from subcontratos.models import ContratoConContratista


def de(
    usuario,
    *,
    empresa: Empresa | filtro.SinEmpresa | None = None,
    obra: Obra | None = None,
    al: datetime.date | None = None,
) -> retenido.LoRetenido:
    contratos = filtro.de_la_empresa(_de_sus_obras(usuario), empresa)
    if obra is not None:
        contratos = contratos.filter(obra=obra)
    return retenido.de_los_contratos(contratos, al)


def empresas(usuario):
    con_algo = retenido.con_algo_retenido(_de_sus_obras(usuario))
    return Empresa.objects.filter(pk__in=con_algo.values("empresa"))


def _de_sus_obras(usuario):
    return ContratoConContratista.objects.filter(obra__in=acceso.PAGOS.obras_donde_abre(usuario))

