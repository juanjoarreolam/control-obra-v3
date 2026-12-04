"""Lo común de las pantallas de cobro (`views`, `views_catalogo`, `views_estimaciones` y
`views_firmantes`).

    CONTRATOS                            # familia (`obras.familias`): la abre quien ve las
                                         # estimaciones al cliente; la edita quien además prepara
    contrato(pk) -> Contrato             # el de la ruta, con su obra y su empresa (404 si no)
    ve_los_contratos(usuario, obra)      # ¿abre los contratos? (el programa de entregas, su liga)
    los_prepara(usuario, obra)           # ¿los edita? (los controles de captura)
    exigir_que_lo_vea(usuario, obra)     # «ver estimaciones al cliente» (403 si no)
    exigir_que_lo_prepare(usuario, obra) # además «preparar y emitir estimaciones»
    ver(clave) -> str                    # la URL para ver un archivo, o vacía si el bucket no
                                         # responde (la pantalla lo dice)

Preparar exige también ver: capturar es ver los montos (ADR 0004). El programa de entregas le
pregunta a `CONTRATOS.quien_abre` si abre sus pantallas y a `ve_los_contratos` si liga al contrato.
"""

from django.shortcuts import get_object_or_404

import archivos
from cobro.models import Contrato
from cuentas.acciones import Accion
from obras.familias import Con, Familia

CONTRATOS = Familia(
    "Contratos con el cliente",
    abre=Con(Accion.VER_ESTIMACIONES_AL_CLIENTE),
    edita=Con(Accion.VER_ESTIMACIONES_AL_CLIENTE) & Con(Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE),
)


def contrato(pk) -> Contrato:
    return get_object_or_404(Contrato.objects.select_related("obra", "empresa"), pk=pk)


def ve_los_contratos(usuario, obra) -> bool:
    return CONTRATOS.abre(usuario, obra)


def los_prepara(usuario, obra) -> bool:
    return CONTRATOS.edita(usuario, obra)


def exigir_que_lo_vea(usuario, obra) -> None:
    CONTRATOS.exigir(usuario, obra)


def exigir_que_lo_prepare(usuario, obra) -> None:
    CONTRATOS.exigir(usuario, obra, envia=True)


def ver(clave: str) -> str:
    try:
        return archivos.url(clave)
    except archivos.ArchivoRechazado:
        return ""
