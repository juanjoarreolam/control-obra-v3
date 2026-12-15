"""El token del script de descarga (ADR 0025): con él, el script sube facturas sin la sesión de
nadie, a nombre de quien lo generó. No sirve para nada más. Hay uno activo a la vez.

    generar(quien) -> str                       # el token, para mostrarlo una sola vez; el
                                                # anterior deja de servir
    revocar(quien)                              # el script se queda sin token
    vigente() -> TokenDelScript | None          # cuándo se generó y cuándo se usó por última vez
    ultima_corrida() -> datetime | None         # la última vez que el script usó el vigente
    sirve(vigente) -> bool                      # ¿quien lo generó aún sube facturas?
    autenticar(token) -> TokenDelScript | None  # el vigente, si `token` es el suyo; anota el uso

Del token se guarda solo su huella (SHA-256). Es un valor al azar de 256 bits: no hace falta una
huella lenta, como la de una contraseña, para que no se pueda adivinar. Generar, regenerar y
revocar quedan en el historial de cambios. Quién los maneja lo decide la vista
(`Accion.SUBIR_FACTURAS`, del administrador); el token deja de servir mientras quien lo generó ya
no esté activo o ya no tenga esa facultad.
"""

import hashlib
import secrets
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from compras import acceso
from compras.models import TokenDelScript
from cuentas import historial


@transaction.atomic
def generar(quien) -> str:
    """Un token nuevo a nombre de `quien`, que reemplaza al anterior. Se devuelve para mostrarlo
    una sola vez: no se guarda."""
    token = secrets.token_urlsafe(32)
    habia, _ = TokenDelScript.objects.all().delete()
    TokenDelScript.objects.create(huella=_huella(token), generado_por=quien)
    historial.registrar(
        quien,
        "Regeneró el token del script de descarga: el anterior ya no sirve."
        if habia
        else "Generó el token del script de descarga.",
    )
    return token


@transaction.atomic
def revocar(quien) -> None:
    """Deja al script sin token: el vigente deja de servir."""
    if TokenDelScript.objects.all().delete()[0]:
        historial.registrar(
            quien, "Revocó el token del script de descarga: el script ya no puede subir facturas."
        )


def vigente() -> TokenDelScript | None:
    return TokenDelScript.objects.select_related("generado_por").first()


def ultima_corrida() -> datetime | None:
    """La última vez que el script usó el token vigente (`autenticar`), suba algo o no: la última
    corrida del script, la misma para todos. None sin token vigente o si aún no se usa. Es el
    `usado_en` de `vigente()` sin leer a quien lo generó: hay a lo más un token
    (`un_solo_token_del_script`), y regenerarlo borra el anterior con su uso (`generar`)."""
    return TokenDelScript.objects.values_list("usado_en", flat=True).first()


def sirve(token: TokenDelScript) -> bool:
    """¿Sirve el token? Mientras quien lo generó suba facturas (activo y con
    `Accion.SUBIR_FACTURAS`)."""
    return acceso.SUBEN_FACTURAS.en_alguna(token.generado_por)


def autenticar(token: str) -> TokenDelScript | None:
    """El token vigente si `token` es el suyo y quien lo generó aún sube facturas (activo y con
    `Accion.SUBIR_FACTURAS`), con su uso anotado; si no, None."""
    if not token:
        return None
    el_suyo = TokenDelScript.objects.filter(huella=_huella(token))
    encontrado = el_suyo.select_related("generado_por").first()
    if encontrado is None or not sirve(encontrado):
        return None
    # Se anota y se comprueba de una vez: si lo revocaron en medio, no se usa.
    ahora = timezone.now()
    if not el_suyo.update(usado_en=ahora):
        return None
    encontrado.usado_en = ahora
    return encontrado


def _huella(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
