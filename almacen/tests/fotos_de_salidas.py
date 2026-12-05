"""Fotos de salida para las pruebas del almacén: la foto se sube como lo haría el navegador (URL
firmada con el prefijo de fotos de salidas de la obra) al bucket en memoria, el fixture
`archivos_en_memoria` del `conftest.py` de la raíz (`tests.fotos`).

    foto_de_salida(archivos_en_memoria, obra) -> ficha   # cada llamada, una foto distinta
"""

from almacen import salidas
from tests.fotos import foto_subida


def foto_de_salida(archivos_en_memoria, obra, contenido: bytes = b"\xff\xd8\xff salida") -> str:
    """Lo que hace el navegador: pide la subida de una foto de salida de la obra, la sube al
    bucket y se queda con la ficha."""
    return foto_subida(archivos_en_memoria, salidas.prefijo_de_fotos(obra), contenido)
