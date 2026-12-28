"""A dónde se puede llevar a un usuario con un destino que llega de fuera (el `?siguiente=` de
«Volver», el enlace de un aviso, la página de la que salió una petición): solo a una página de la
propia app.

    interno(destino) -> str      # el destino si es una ruta de la app; vacío si no
    siguiente(request) -> str    # el `?siguiente=` de la petición, ya validado
    con(destino, **campos) -> str   # el destino con esos campos en su consulta: el que ya traía
                                    # cambia de valor
    de_la_app(request, direccion) -> str   # la ruta y la consulta de una dirección completa
                                    # (`Referer`), si es de este sitio; vacío si no

Es la validación de Django (`url_has_allowed_host_and_scheme` sin hosts permitidos): rechaza
otro sitio (`https://…`, `//…`), `javascript:` y lo que el navegador lee como otro sitio
(`/\\otro.sitio`, un tabulador entre las diagonales). Y la ruta empieza con su diagonal: a un texto
suelto `redirect` lo busca como el nombre de una vista. Con vacío, cada pantalla usa su destino por
omisión.
"""

from urllib.parse import parse_qsl, urlencode, urlsplit

from django.utils.http import url_has_allowed_host_and_scheme


def interno(destino: str) -> str:
    if destino.startswith("/") and url_has_allowed_host_and_scheme(destino, allowed_hosts=None):
        return destino
    return ""


def siguiente(request) -> str:
    return interno(request.GET.get("siguiente", ""))


def de_la_app(request, direccion: str) -> str:
    if not url_has_allowed_host_and_scheme(
        direccion, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ""
    partes = urlsplit(direccion)
    return interno(partes._replace(scheme="", netloc="", fragment="").geturl())


def con(destino: str, **campos) -> str:
    partes = urlsplit(destino)
    otros = [(n, v) for n, v in parse_qsl(partes.query, keep_blank_values=True) if n not in campos]
    return partes._replace(query=urlencode([*otros, *campos.items()])).geturl()
