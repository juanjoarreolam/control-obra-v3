"""Capturas de avance con foto para las pruebas de cualquier app: la foto se sube como lo haría
el navegador (URL firmada con el prefijo de fotos de la obra) al bucket en memoria, el fixture
`archivos_en_memoria` del `conftest.py` de la raíz.

    foto_de_avance(archivos_en_memoria, obra) -> ficha
    capturar_con_foto(archivos_en_memoria, quien, obra, cargos, paso, *, cuantas_fotos=1,
                      **opciones)
        -> [CapturaDeAvance]   # `avance.capturas.capturar` con `cuantas_fotos` fotos nuevas
"""

import archivos
from avance import capturas


def foto_de_avance(archivos_en_memoria, obra, contenido: bytes = b"\xff\xd8\xff avance") -> str:
    """Lo que hace el navegador: pide la subida de una foto de avance de la obra, la sube al
    bucket y se queda con la ficha. Cada llamada es una foto distinta."""
    subida = archivos.subida(capturas.prefijo_de_fotos(obra), "image/jpeg", len(contenido))
    archivos_en_memoria.subir(subida.url, contenido, subida.cabeceras)
    return subida.ficha


def capturar_con_foto(
    archivos_en_memoria, quien, obra, cargos, paso: int, *, cuantas_fotos=1, **opciones
):
    """`avance.capturas.capturar(quien, obra, cargos, paso, **opciones)` con `cuantas_fotos`
    fotos nuevas de la obra, que quedan en cada captura que crea."""
    fichas = [foto_de_avance(archivos_en_memoria, obra) for _ in range(cuantas_fotos)]
    return capturas.capturar(quien, obra, cargos, paso, fotos=fichas, **opciones)
