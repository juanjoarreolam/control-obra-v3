"""Cómo se escriben las cantidades en pantallas y mensajes, y cómo se leen de vuelta. Vive en
`almacen` para que lo usen también `compras` (arriba) y sus plantillas (`{% load del_almacen %}` o
`cantidades`).

    cifra(valor, *, decimales=4, miles=True) -> str   # 1234.50000 → «1,234.5»
    exacta(valor) -> str                                # sin redondear ni separar miles
    equivale(unidad, factor, otra) -> str               # «1 kilo = 0.02 bulto»
    con_sus_decimales(valor) -> str                     # 12.345678 → «12.345678»; con miles
    sin_coma_de_miles(texto) -> str                     # «1,234.5 » → «1234.5»; «1,5» se queda

Sin ceros de relleno. `exacta` es para lo que se vuelve a capturar o se compara (un campo de un
formulario, un mensaje con la existencia justa). Lo escrito se lee con una sola regla,
`sin_coma_de_miles`, la de la requisición: solo se quita la coma que va en grupos de tres en toda
la cifra. Así leen «Contado» en el conteo, las celdas de «Agregar por insumo» y «Editar
cantidades», la conversión de una o de varias cantidades al cambiar de unidad, los textos del Excel
de compras previas y el volumen a mano de la estimación al cliente.
"""

import re
from decimal import Decimal

# Los decimales con que las pantallas, los avisos y el PDF dicen una cantidad.
DECIMALES_EN_PANTALLA = 4


def cifra(valor, *, decimales: int | None = DECIMALES_EN_PANTALLA, miles: bool = True) -> str:
    """Hasta `decimales` (None: todos los que tenga) y, con `miles`, con separador de miles.
    Vacío si no hay valor."""
    if valor is None or valor == "":
        return ""
    valor = Decimal(valor)
    if decimales is not None:
        valor = valor.quantize(Decimal(1).scaleb(-decimales))
    valor = valor.normalize()
    if valor == valor.to_integral():
        valor = valor.quantize(Decimal(1))
    return f"{valor:,f}" if miles else f"{valor:f}"


def exacta(valor) -> str:
    return cifra(valor, decimales=None, miles=False)


def equivale(unidad: str, factor, otra: str) -> str:
    """Cuántas de `otra` es una de `unidad`, con el factor exacto: «1 kilo = 0.02 bulto»."""
    return f"1 {unidad} = {exacta(factor)} {otra}"


def con_sus_decimales(valor) -> str:
    """Con todos los decimales que trae y con separador de miles: lo que se lee junto a un campo
    para escribirlo tal cual (`sin_coma_de_miles` lo lee de vuelta), como el total de la medida
    del avance («de 1,234.5 M2», «de 12.345678 M3»)."""
    return cifra(valor, decimales=None)


def sin_coma_de_miles(texto: str) -> str:
    """Una cantidad escrita en un campo, lista para leerse: sin
    espacios y, si la coma de miles va en toda la cifra en grupos de tres, como la escribe `cifra`
    («1,500», «1,000.5»), sin ella. Si no («1,5», «1,20», «1.000,5», «1234,567»), la coma se queda
    y no se lee como cifra."""
    texto = (texto or "").strip()
    if _CON_COMA_DE_MILES.fullmatch(texto):
        return texto.replace(",", "")
    return texto


_CON_COMA_DE_MILES = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d*)?")
