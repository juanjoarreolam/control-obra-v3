"""Cómo se escribe un monto en pesos en todas las apps: en los mensajes, las notas, los PDF y, con
los filtros `pesos` y `precio` (`{% load de_la_pantalla %}{{ x|pesos }}`), en las pantallas. Vive en
`cuentas` (la capa de abajo) para que lo usen todas las apps.

    pesos(monto, sin_monto="") -> str  # 1234.567 → «$1,234.57»; -250, con el menos antes del «$»
    pesos_con_sus_decimales(monto, sin_monto="") -> str  # 195.1234 → «$195.1234»; 210.5 →
                                       # «$210.50»: al menos dos decimales y todos los que tenga
    precio(monto, sin_monto="") -> str # 0.1249 → «$0.1249»; 195 → «$195.00»: un precio
                                       # unitario, con dos decimales o hasta cuatro si los tiene
    CENTAVO                            # Decimal("0.01"): para redondear o exigir un monto a
                                       # centavos

A centavos, con la mitad hacia arriba (0.125 → «$0.13»), con coma de miles y, si es negativo, el
signo menos tipográfico (U+2212) antes del peso, nunca después («$-250.00»), como lo fija el ADR
0021. Lo que redondea a cero va sin signo (-0.004 → «$0.00»). Sin monto (None, o el vacío en que
una plantilla convierte una variable que no existe) escribe `sin_monto`: vacío, o la raya que
pida quien lo llama. Presupuesto escribe aparte los decimales de Opus (`presupuesto.notas.pesos`).

`pesos_con_sus_decimales` no redondea: es para las cifras de un cambio en el historial, donde un
precio guarda cuatro decimales y a centavos un cambio de 195.1234 a 195.1249 se leería «$195.12 →
$195.12». Lleva la misma coma de miles y el mismo signo menos.

`precio` es para un precio unitario en una pantalla o un PDF: se guarda a cuatro decimales, y a
centavos dos ofertas de 0.1210 y 0.1249 se leerían iguales y el precio por la cantidad no daría el
importe de al lado. Lo que trae más de cuatro (el precio llevado a otra unidad) se redondea ahí.
"""

from decimal import ROUND_HALF_UP, Decimal

CENTAVO = Decimal("0.01")
_DECIMALES_DE_UN_PRECIO = Decimal("0.0001")
_MENOS = "\N{MINUS SIGN}"


def pesos(monto, sin_monto: str = "") -> str:
    if monto is None or monto == "":
        return sin_monto
    # Un flotante se lee como se escribe (0.125), no por su binario.
    redondeado = Decimal(str(monto) if isinstance(monto, float) else monto).quantize(
        CENTAVO, rounding=ROUND_HALF_UP
    )
    signo = _MENOS if redondeado < 0 else ""
    return f"{signo}${abs(redondeado):,.2f}"


def pesos_con_sus_decimales(monto, sin_monto: str = "") -> str:
    if monto is None or monto == "":
        return sin_monto
    cifra = Decimal(str(monto) if isinstance(monto, float) else monto)
    decimales = max(2, -cifra.normalize().as_tuple().exponent)
    signo = _MENOS if cifra < 0 else ""
    return f"{signo}${abs(cifra):,.{decimales}f}"


def precio(monto, sin_monto: str = "") -> str:
    if monto is None or monto == "":
        return sin_monto
    return pesos_con_sus_decimales(
        Decimal(monto).quantize(_DECIMALES_DE_UN_PRECIO, rounding=ROUND_HALF_UP)
    )
