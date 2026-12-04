"""Lo que el script guarda en su carpeta y en la del aviso: cada archivo queda entero o se queda
como estaba, aunque la corrida se corte a media escritura.

    escribir(ruta, contenido)   # primero en `<nombre>.parcial`, y luego le pone su nombre
    leer_json(ruta) -> dict     # {} si aún no existe; ValueError, con su nombre, si no se lee
"""

import json
from pathlib import Path


def escribir(ruta: Path, contenido: bytes) -> None:
    """Deja `contenido` en `ruta`, creando su carpeta si hace falta. Se escribe aparte y luego se
    renombra: quien lo lea nunca encuentra uno a medias."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".parcial")
    temporal.write_bytes(contenido)
    temporal.replace(ruta)


def leer_json(ruta: Path) -> dict:
    if not ruta.exists():
        return {}
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except ValueError as error:  # JSON o UTF-8 inválidos
        raise ValueError(f"{ruta.name} no se lee: {error}") from error
