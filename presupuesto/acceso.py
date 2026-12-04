"""Quién abre y quién edita las pantallas de presupuesto, por familia (`obras.familias`).

    PRESUPUESTOS  # el visor: quien publica los presupuestos (en cualquier obra) o quien los ve
    PARTIDAS      # las partidas de control y la explosión de insumos, la de un renglón y la de
                  # la obra, con sus Excel y sus hojas de impresión: «¿consulta los
                  # presupuestos?»; las partidas las edita quien edita los presupuestos
    LOTES         # la lista de lotes, la ficha del lote y las viviendas del prototipo: quien ve
                  # los presupuestos, edita los lotes o publica; los edita quien edita los lotes
    PUBLICACION   # publicar una versión (subir el archivo y revisarlo): quien publica los
                  # presupuestos, en cualquier obra

Las pantallas de otras apps que dependen de consultar los presupuestos (el avance) le preguntan
a `PARTIDAS.quien_abre`.
"""

from cuentas.acciones import Accion
from obras.familias import Con, Facultad, Familia

PRESUPUESTOS = Familia(
    "Presupuestos",
    abre=Facultad(Accion.PUBLICAR_PRESUPUESTOS) | Con(Accion.VER_PRESUPUESTOS),
)

PARTIDAS = Familia(
    "Partidas de control",
    abre=Con(Accion.VER_PRESUPUESTOS),
    edita=Con(Accion.EDITAR_PRESUPUESTOS),
)

LOTES = Familia(
    "Lotes",
    abre=Con(Accion.VER_PRESUPUESTOS, Accion.EDITAR_LOTES) | Facultad(Accion.PUBLICAR_PRESUPUESTOS),
    edita=Con(Accion.EDITAR_LOTES),
)

PUBLICACION = Familia(
    "Publicación",
    abre=Facultad(Accion.PUBLICAR_PRESUPUESTOS),
    edita=Facultad(Accion.PUBLICAR_PRESUPUESTOS),
)
