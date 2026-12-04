"""Cómo se comparan dos unidades de Opus: sin mayúsculas, acentos, espacios ni puntos («jor»,
«Jor.» y «JOR» son la misma). Así compara también sus nombres el catálogo de unidades del almacén
(`almacen.unidades.normalizado`), y una unidad de compra aplica al insumo cuya unidad de Opus,
así comparada, es la suya. Vive aquí, abajo del almacén, porque también la preguntan la
publicación (¿cambia la unidad de Opus de un insumo con historia?) y el traspaso (¿el destino
tiene la clave en la misma unidad?).

    normalizada(nombre) -> str   # «JOR»
    misma(una, otra) -> bool
"""

import unicodedata


def normalizada(nombre: str) -> str:
    """El nombre sin mayúsculas, acentos, espacios ni puntos: «pza.», «PZA» y «Pza» son «PZA»."""
    descompuesto = unicodedata.normalize("NFKD", nombre or "")
    sin_acentos = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return "".join(c for c in sin_acentos.upper() if not c.isspace() and c != ".")


def misma(una: str, otra: str) -> bool:
    return normalizada(una) == normalizada(otra)
