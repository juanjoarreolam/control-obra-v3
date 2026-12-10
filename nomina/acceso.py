"""Quién abre y quién edita las pantallas de la nómina, por familia (`obras.familias`).

NOMINA       # la nómina semanal, la previa y las cuotas de mano de obra: la abre quien la ve o
             # la captura; la edita quien la captura (sin pedir «ver costos»: los montos
             # pagados son la nómina)
COMPARACION  # pagado contra ganado: quien ve la nómina; nadie la edita
MAISTROS     # los maistros mayores (en General): quien los mantiene, en alguna obra
"""

from cuentas.acciones import Accion
from obras.familias import Con, Familia

NOMINA = Familia(
    "Nómina semanal",
    abre=Con(Accion.VER_NOMINA, Accion.CAPTURAR_NOMINA),
    edita=Con(Accion.CAPTURAR_NOMINA),
)

COMPARACION = Familia("Pagado contra ganado", abre=Con(Accion.VER_NOMINA))

MAISTROS = Familia(
    "Maistros mayores",
    abre=Con(Accion.MANTENER_MAISTROS),
    edita=Con(Accion.MANTENER_MAISTROS),
)
