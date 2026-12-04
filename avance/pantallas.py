"""Lo común de las pantallas con fotos de avance: la captura de la hoja y de la partida
(`avance.views`).

    con_fotos(capturas) -> [(captura, [URL], sin_foto)]   # sin_foto: por qué no, si el bucket
                                                          # no responde
    fotos_subidas(obra, fichas) -> [(ficha, URL)]         # las de un formulario que vuelve con
                                                          # errores; si el almacenamiento no
                                                          # responde, hasta la que no contestó
    subida(request, obra) -> JsonResponse                 # la URL firmada para subir una foto
"""

from django.http import JsonResponse

import archivos
from avance import capturas


def con_fotos(capturadas) -> list[tuple]:
    """Cada captura con las URL de sus fotos (o, si el bucket no responde, por qué no)."""
    resultado = []
    for captura in capturadas:
        urls, sin_foto = [], ""
        try:
            urls = [archivos.url(foto.clave) for foto in captura.fotos.all()]
        except archivos.ArchivoRechazado as error:
            sin_foto = str(error)
        resultado.append((captura, urls, sin_foto))
    return resultado


def fotos_subidas(obra, fichas) -> list[tuple[str, str]]:
    """Las fotos ya subidas de un formulario que vuelve con errores: (ficha, URL para verla).
    Las que no sirven se quedan fuera: la captura dirá qué falta.

    Cada ficha es una consulta al almacenamiento. Si no responde, para ahí y las que siguen no se
    consultan (con él colgado, cada consulta son unos 30 s): se quedan fuera también. Tras un
    rechazo `capturas.SinAlmacenamiento` la vista no llama aquí: la captura ya le preguntó."""
    subidas = []
    for ficha in fichas:
        try:
            clave = archivos.confirmar(ficha, capturas.prefijo_de_fotos(obra))
            subidas.append((ficha, archivos.url(clave)))
        except archivos.AlmacenamientoNoDisponible:
            break
        except archivos.ArchivoRechazado:
            continue
    return subidas


def subida(request, obra) -> JsonResponse:
    """Para static/js/fotos-de-avance.js: la URL firmada para subir una foto directo al bucket.
    La ficha solo sirve para esta obra. Si el bucket falla, 503 con el mensaje. Quién sube lo
    decide la vista."""
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
    try:
        hecha = archivos.subida(
            capturas.prefijo_de_fotos(obra), request.POST.get("tipo", ""), tamano
        )
        ver = archivos.url(hecha.clave)
    except archivos.ArchivoRechazado as error:
        estado = 503 if isinstance(error, archivos.AlmacenamientoNoDisponible) else 400
        return JsonResponse({"error": str(error)}, status=estado)
    return JsonResponse(
        {"url": hecha.url, "cabeceras": hecha.cabeceras, "ficha": hecha.ficha, "ver": ver}
    )
