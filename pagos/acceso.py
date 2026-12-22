"""Quién abre Pagos, por familia (`obras.familias`).

    PAGOS     # lo por pagar de todas las obras (General): una obra entra si el usuario tiene
              # ahí «Ver pagos» o «Registrar pagos» (la familia de los pagos de compras) y además
              # ve costos, porque todo ahí son montos
    REGISTRA  # en qué obras registra pagos el usuario: la liga de cada renglón a registrar su
              # pago y a mover sus fechas
    REGISTRAR_PAGO  # «Registrar pago» (`pagos.registrar_pago`): la abre quien registra pagos en
                    # alguna obra, vea costos o no, y lista lo de las obras donde los registra
    FECHAS    # las fechas de un documento de lo por pagar: la abre quien abre Pagos en su obra,
              # y las mueve quien registra pagos ahí
    GASTOS_INDIRECTOS  # los gastos indirectos (`pagos.gastos_indirectos`): los ve quien abre
                       # Pagos en su obra, y los captura, corrige y quita quien además registra
                       # pagos ahí

Cada escritura (registrar un pago, mover una fecha, capturar, corregir o quitar un gasto
indirecto) vuelve a preguntar «Registrar pagos» en la obra del documento o del gasto, en el
dominio.

    de_la_obra(obra) -> url              # Pagos con esa obra elegida en el filtro
    liga(usuario, obra) -> url | None    # la misma, a quien abre Pagos en la obra
"""

from django.urls import reverse

from compras import acceso as de_compras
from cuentas.acciones import Accion
from obras.familias import Con, Familia

PAGOS = Familia("Pagos", abre=de_compras.PAGOS.quien_abre & Con(Accion.VER_COSTOS))
REGISTRA = de_compras.PAGOS.quien_edita
REGISTRAR_PAGO = Familia("Registrar pago", abre=REGISTRA, edita=REGISTRA)
FECHAS = Familia("Fechas de lo por pagar", abre=PAGOS.quien_abre, edita=REGISTRA)
GASTOS_INDIRECTOS = Familia(
    "Gastos indirectos", abre=PAGOS.quien_abre, edita=PAGOS.quien_abre & REGISTRA
)


def de_la_obra(obra) -> str:
    """Pagos con `obra` elegida en su filtro: a donde lleva el pendiente «Lo por pagar»."""
    return f"{reverse('pagos:lo_por_pagar')}?obra={obra.pk}"


def liga(usuario, obra) -> str | None:
    """Pagos con `obra` elegida, a quien lo abre en ella; None a quien no. Es la liga de regreso
    de las páginas para registrar un pago, que están en las apps de abajo: se registra en
    `compras.pagos.LIGA_A_PAGOS` al arrancar."""
    return de_la_obra(obra) if PAGOS.abre(usuario, obra) else None
