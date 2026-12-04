"""El RFC: la clave con que el SAT reconoce al emisor y al receptor de una factura.

    limpio(texto) -> str              # en mayúsculas y sin espacios; "" si no trae
    tiene_la_forma(rfc) -> bool       # 12 caracteres (persona moral) o 13 (persona física)
    SIN_LA_FORMA                      # el mensaje para quien escribió uno sin la forma

Solo revisa la forma, no que el SAT lo tenga registrado.
"""

import re

# 3 letras (moral) o 4 (física), la fecha en 6 dígitos y la homoclave en 3 caracteres.
_FORMA = re.compile(r"[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}")

SIN_LA_FORMA = (
    "El RFC «{}» no tiene la forma del SAT: 3 o 4 letras, los 6 dígitos de la fecha y la "
    "homoclave, como CEM880726UE5."
)


def limpio(texto: str) -> str:
    return "".join((texto or "").split()).upper()


def tiene_la_forma(rfc: str) -> bool:
    return _FORMA.fullmatch(rfc) is not None
