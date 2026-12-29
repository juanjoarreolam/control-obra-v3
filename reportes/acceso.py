"""Quién abre las pantallas de reportes, por familia (`obras.familias`).

REPORTE_DE_COSTO  # sin montos el reporte no es nada: lo abre quien ve los reportes y además
                  # ve costos, en la misma obra; nadie lo edita. Abre también la consulta de la
                  # bolsa de indirectos de esa obra (spec #36)
REPORTE_DE_LA_BOLSA  # lo abre quien ve los montos de la bolsa, aunque no vea los reportes ni los
                     # costos; nadie lo edita
AHORRO_DE_COMPRA  # todo en él son montos: lo abre quien ve costos y además ve los reportes o los
                  # montos de la bolsa, en la misma obra, aunque no vea los pedidos. De serie,
                  # dirección, control de obra, contabilidad y compras; residente no (decisión
                  # del dueño, spec #2). No cambia quién abre la bolsa; nadie lo edita
POR_PAGAR_A_CONTRATISTAS  # todo en él son montos: lo abre, en una obra, quien abre ahí los pagos
                          # de un contrato con contratista (los pagos de la obra o los contratos)
                          # y además ve costos; nadie lo edita. Es de General: el reporte lleva
                          # las obras donde lo abre

ve_la_bolsa(usuario, obra) -> bool  # ¿lee el reporte de costo con la bolsa? Sin ella, la vista de
                                    # la obra y la de por semana van sin sus montos
ve_costos_en(usuario) -> QuerySet[Obra]  # donde ve costos: con ellas la vista de la obra decide
                                    # si enseña el cuadre de un almacén común (si son todas las que
                                    # surte) y de cuáles enseña Material entre obras. Se lee solo si
                                    # la obra comparte almacén
liga_al_reporte_de_la_bolsa(usuario, obra) -> url | None  # a quien lo abre; se registra en
                                                          # `compras.bolsa.OTRAS_LIGAS` al arrancar
a_la_consulta_de_indirectos(obra) -> url  # la de la bolsa de indirectos; se registra en
                                          # `pagos.bolsa_de_indirectos` al arrancar, con
                                          # quién la abre (`REPORTE_DE_COSTO`)
"""

from django.db.models import QuerySet
from django.urls import reverse

from almacen.acceso import VEN_COSTOS
from cuentas.acciones import Accion
from obras.familias import Con, Familia
from obras.models import Obra
from subcontratos.pantallas import PAGOS_DEL_CONTRATO

REPORTE_DE_COSTO = Familia(
    "Reporte de costo",
    abre=Con(Accion.VER_REPORTES) & Con(Accion.VER_COSTOS),
)

REPORTE_DE_LA_BOLSA = Familia("Reporte de la bolsa", abre=Con(Accion.VER_BOLSA))

AHORRO_DE_COMPRA = Familia(
    "Ahorro de compra",
    abre=(Con(Accion.VER_REPORTES) | Con(Accion.VER_BOLSA)) & Con(Accion.VER_COSTOS),
)

POR_PAGAR_A_CONTRATISTAS = Familia(
    "Por pagar a contratistas",
    abre=PAGOS_DEL_CONTRATO.quien_abre & Con(Accion.VER_COSTOS),
)


def ve_la_bolsa(usuario, obra) -> bool:
    return REPORTE_DE_LA_BOLSA.abre(usuario, obra)


def ve_costos_en(usuario) -> QuerySet[Obra]:
    return VEN_COSTOS.obras(usuario)


def liga_al_reporte_de_la_bolsa(usuario, obra) -> str | None:
    if not REPORTE_DE_LA_BOLSA.abre(usuario, obra):
        return None
    return reverse("reportes:bolsa", args=[obra.pk])


def a_la_consulta_de_indirectos(obra) -> str:
    return reverse("reportes:indirectos", args=[obra.pk])
