"""Lo común de las pantallas con fotos de avance: la captura de la hoja y de la partida
(`avance.views`), con el prefijo de las fotos de la obra (`archivos.pantallas`).

    con_fotos(capturas) -> [(captura, [URL], sin_foto)]   # sin_foto: por qué no, si el bucket
                                                          # no responde
    fotos_subidas(obra, fichas) -> [(ficha, URL)]         # las de un formulario que vuelve con
                                                          # errores; si el almacenamiento no
                                                          # responde, hasta la que no contestó
    subida(request, obra) -> JsonResponse                 # la URL firmada para subir una foto
"""

from django.http import JsonResponse

import archivos.pantallas
from avance import capturas


def con_fotos(capturadas) -> list[tuple]:
    """Cada captura con las URL de sus fotos (o, si el bucket no responde, por qué no)."""
    return [
        (captura, *archivos.pantallas.para_ver([foto.clave for foto in captura.fotos.all()]))
        for captura in capturadas
    ]


def fotos_subidas(obra, fichas) -> list[tuple[str, str]]:
    """Las fotos ya subidas de un formulario que vuelve con errores: (ficha, URL para verla).
    Las que no sirven se quedan fuera: la captura dirá qué falta. Cada una va una vez, a lo más
    las que lleva una captura (`capturas.FOTOS`), y si el almacenamiento no responde, para ahí
    (`archivos.pantallas.ya_subidas`). Tras un rechazo `capturas.SinAlmacenamiento` la vista no
    llama aquí: la captura ya le preguntó."""
    return archivos.pantallas.ya_subidas(
        fichas, capturas.prefijo_de_fotos(obra), maximo=capturas.FOTOS
    )


def subida(request, obra) -> JsonResponse:
    """Para static/js/fotos-de-avance.js: la URL firmada para subir una foto directo al bucket.
    La ficha solo sirve para esta obra. Si el bucket falla, 503 con el mensaje. Quién sube lo
    decide la vista."""
    return archivos.pantallas.subida(request, capturas.prefijo_de_fotos(obra))
