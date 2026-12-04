"""Quién abre y quién edita las pantallas del avance, por familia (`obras.familias`).
(`avance.pantallas` es de las fotos, no del acceso.)

    AVANCE        # lo abre quien consulta los presupuestos (le pregunta a presupuesto) o captura
                  # avance; lo edita quien captura avance
    SALDO_INICIAL # como el avance, o quien edita los lotes; lo edita quien edita los lotes
"""

from cuentas.acciones import Accion
from obras.familias import Con, Familia
from presupuesto import acceso as de_presupuesto

AVANCE = Familia(
    "Avance",
    abre=de_presupuesto.PARTIDAS.quien_abre | Con(Accion.CAPTURAR_AVANCE),
    edita=Con(Accion.CAPTURAR_AVANCE),
)

SALDO_INICIAL = Familia(
    "Saldo inicial de avance",
    abre=AVANCE.quien_abre | Con(Accion.EDITAR_LOTES),
    edita=Con(Accion.EDITAR_LOTES),
)
