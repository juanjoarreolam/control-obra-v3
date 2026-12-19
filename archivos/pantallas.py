"""Lo común de las pantallas que suben archivos directo al bucket (static/js/subir-foto.js) y los
vuelven a mostrar. Cada app pone el prefijo y decide quién puede.

    subida(request, prefijo, *, formato=FOTOS, con_vista=True) -> JsonResponse
        # la URL firmada para subir un archivo; si no se admite, 400; si el bucket falla, 503
    ya_subidas(fichas, prefijo, *, maximo) -> [(ficha, URL)]
        # las de un formulario que vuelve con errores; a lo más `maximo`, sin repetidas
    para_ver(claves) -> ([URL], sin_foto)          # sin_foto: por qué no, si el bucket no responde
    url_para_ver(clave) -> URL                     # vacía si no hay clave o el bucket no responde
"""

from django.http import JsonResponse

import archivos


def subida(
    request, prefijo: str, *, formato: archivos.Formato = archivos.FOTOS, con_vista: bool = True
) -> JsonResponse:
    """La URL firmada para subir bajo `prefijo` el archivo del tipo y el tamaño que manda el
    navegador (`tipo` y `tamano` en el POST), en JSON: `url`, `cabeceras`, `ficha` y `ver`, la
    URL para verlo en cuanto suba (vacía sin `con_vista`). Si el archivo no se admite, 400 con el
    mensaje; si el bucket falla, 503: vale la pena intentar de nuevo."""
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
    try:
        hecha = archivos.subida(prefijo, request.POST.get("tipo", ""), tamano, formato=formato)
        ver = archivos.url(hecha.clave) if con_vista else ""
    except archivos.ArchivoRechazado as error:
        estado = 503 if isinstance(error, archivos.AlmacenamientoNoDisponible) else 400
        return JsonResponse({"error": str(error)}, status=estado)
    return JsonResponse(
        {"url": hecha.url, "cabeceras": hecha.cabeceras, "ficha": hecha.ficha, "ver": ver}
    )


def ya_subidas(fichas, prefijo: str, *, maximo: int) -> list[tuple[str, str]]:
    """Las fotos ya subidas de un formulario que vuelve con errores: (ficha, URL para verla). Las
    que no sirven (también un campo vacío) se quedan fuera: el registro dirá qué falta.

    Cada ficha es una consulta al almacenamiento: la repetida se consulta y vuelve una vez, y de
    las distintas solo se consultan las primeras `maximo`, las fotos que lleva el formulario. Si
    no responde, para ahí y las que siguen no se consultan (con él colgado, cada consulta son
    unos 30 s): se quedan fuera también."""
    distintas = list(dict.fromkeys(ficha for ficha in fichas if ficha))
    subidas = []
    for ficha in distintas[:maximo]:
        try:
            clave = archivos.confirmar(ficha, prefijo)
            subidas.append((ficha, archivos.url(clave)))
        except archivos.AlmacenamientoNoDisponible:
            break
        except archivos.ArchivoRechazado:
            continue
    return subidas


def url_para_ver(clave: str) -> str:
    """La URL para ver un archivo; vacía si no hay clave o si el bucket no responde (la pantalla
    dice que no se puede mostrar)."""
    if not clave:
        return ""
    try:
        return archivos.url(clave)
    except archivos.ArchivoRechazado:
        return ""


def para_ver(claves) -> tuple[list[str], str]:
    """La URL para ver cada archivo, en orden, y "". Si el bucket no responde, ninguna y por qué
    no, para decirlo en la pantalla en vez de un error 500."""
    try:
        return [archivos.url(clave) for clave in claves], ""
    except archivos.ArchivoRechazado as error:
        return [], str(error)
