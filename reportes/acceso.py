"""Quién abre las pantallas de reportes, por familia (`obras.familias`).

REPORTE_DE_COSTO  # sin montos el reporte no es nada: lo abre quien ve los reportes y además
                  # ve costos, en la misma obra; nadie lo edita
REPORTE_DE_LA_BOLSA  # lo abre quien ve los montos de la bolsa, aunque no vea los reportes ni los
                     # costos; nadie lo edita
AHORRO_DE_COMPRA  # todo en él son montos de los pedidos: lo abre quien abre los pedidos de la obra
                  # y además ve costos, la misma regla con que el pedido muestra su ahorro de
                  # compra; nadie lo edita
POR_PAGAR_A_CONTRATISTAS  # todo en él son montos: lo abre, en una obra, quien abre ahí los pagos
                          # de un contrato con contratista (los pagos de la obra o los contratos)
                          # y además ve costos; nadie lo edita. Es de General: el reporte lleva
                          # las obras donde lo abre

ve_la_bolsa(usuario, obra) -> bool  # ¿lee el reporte de costo con la bolsa? Sin ella, la vista de
                                    # la obra y la de por semana van sin sus montos
liga_al_reporte_de_la_bolsa(usuario, obra) -> url | None  # a quien lo abre; se registra en
                                                          # `compras.bolsa.OTRAS_LIGAS` al arrancar
"""

from django.urls import reverse

from compras.acceso import PEDIDOS
from cuentas.acciones import Accion
from obras.familias import Con, Familia
from subcontratos.pantallas import PAGOS_DEL_CONTRATO

REPORTE_DE_COSTO = Familia(
    "Reporte de costo",
    abre=Con(Accion.VER_REPORTES) & Con(Accion.VER_COSTOS),
)

REPORTE_DE_LA_BOLSA = Familia("Reporte de la bolsa", abre=Con(Accion.VER_BOLSA))

AHORRO_DE_COMPRA = Familia("Ahorro de compra", abre=PEDIDOS.quien_abre & Con(Accion.VER_COSTOS))

POR_PAGAR_A_CONTRATISTAS = Familia(
    "Por pagar a contratistas",
    abre=PAGOS_DEL_CONTRATO.quien_abre & Con(Accion.VER_COSTOS),
)


def ve_la_bolsa(usuario, obra) -> bool:
    return REPORTE_DE_LA_BOLSA.abre(usuario, obra)


def liga_al_reporte_de_la_bolsa(usuario, obra) -> str | None:
    if not REPORTE_DE_LA_BOLSA.abre(usuario, obra):
        return None
    return reverse("reportes:bolsa", args=[obra.pk])
