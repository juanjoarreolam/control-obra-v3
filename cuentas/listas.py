"""Cómo se escribe una lista de nombres en los mensajes y en las pantallas: «A», «A y B», «A, B y
C». Vive en `cuentas` (la capa de abajo) para que lo usen todas las apps.

    en_lista(nombres) -> str   # ["A1", "A3", "A4"] → «A1, A3 y A4»; sin nombres, vacío
"""

from collections.abc import Sequence


def en_lista(nombres: Sequence[str]) -> str:
    return " y ".join(filter(None, [", ".join(nombres[:-1]), *nombres[-1:]]))
