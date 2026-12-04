"""El tope de campos por envío (spec #765): Django rechaza con un 400, en el middleware de CSRF y
antes de la vista, el envío que pasa de `DATA_UPLOAD_MAX_NUMBER_FIELDS` (`config/settings.py`).
Las capturas que pueden pasar de él lo avisan contando lo que manda su pantalla: «Agregar por
insumo» sin JavaScript (`compras.captura_por_insumo.Captura`) y el pedido nuevo
(`compras.forms_pedidos.FormularioDePedido`).

    tope() -> int | None            # el de settings, leído al preguntar; None, sin tope
    con_el_csrf(campos) -> int      # lo que viaja: los campos del formulario y el del CSRF
    pasa_del_tope(campos) -> bool   # ¿Django rechazaría un envío de `campos`?
"""

from django.conf import settings


def tope() -> int | None:
    return settings.DATA_UPLOAD_MAX_NUMBER_FIELDS


def con_el_csrf(campos: int) -> int:
    return campos + 1


def pasa_del_tope(campos: int) -> bool:
    tope_de_hoy = tope()
    return tope_de_hoy is not None and campos > tope_de_hoy
