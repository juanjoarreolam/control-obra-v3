"""Quién abre Pagos, por familia (`obras.familias`).

    PAGOS   # lo por pagar de todas las obras (General): una obra entra si el usuario tiene ahí
            # «Ver pagos» o «Registrar pagos» (la familia de los pagos de compras) y además ve
            # costos, porque todo ahí son montos
    FECHAS  # las fechas de un documento de lo por pagar: la abre quien abre Pagos en su obra, y
            # las mueve quien tiene ahí «Registrar pagos»

Cada escritura (registrar un pago, mover una fecha) vuelve a preguntar «Registrar pagos» en la
obra del documento, en el dominio.
"""

from compras import acceso as de_compras
from cuentas.acciones import Accion
from obras.familias import Con, Familia

PAGOS = Familia("Pagos", abre=de_compras.PAGOS.quien_abre & Con(Accion.VER_COSTOS))
FECHAS = Familia("Fechas de lo por pagar", abre=PAGOS.quien_abre, edita=Con(Accion.REGISTRAR_PAGOS))
