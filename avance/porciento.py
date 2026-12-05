"""El % de avance de una captura, como se pinta en todas partes: «40 %». Un solo formato para
cualquier entero de 0 a 100, no solo los pasos: la captura, el paso del saldo inicial, la hoja, la
partida y su historial, la partida en todos los lotes, la foto de una estimación en cobro y los
reportes. En las plantillas, el filtro `porciento` (`{% load del_avance %}`).

    porciento(paso) -> str     # 40 → «40 %»; sin paso, vacío

La actividad programada del programa sigue en pasos, con su etiqueta (`avance.models.Paso`).
"""


def porciento(paso) -> str:
    if paso is None or paso == "":
        return ""
    return f"{paso} %"
