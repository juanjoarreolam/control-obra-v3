"""Lo común de las pantallas del programa: la captura (`views`) y las que la leen.

    PROGRAMA                                # familia (`obras.familias`) del programa semanal,
                                            # su cumplimiento y los suministros: la abre quien ve
                                            # el programa; la edita quien además lo captura
    ENTREGAS                                # el programa de entregas: lo abre quien ve el
                                            # programa, quien ve los contratos con el cliente (le
                                            # pregunta a cobro) o quien edita las entregas; lo
                                            # edita quien edita las entregas
    lo_captura(usuario, obra) -> bool       # exige «ver el programa» (403) y dice si lo captura
    exigir_que_lo_capture(usuario, obra)    # además, «capturar el programa» (403 si no)
    presupuesto(pk) -> Presupuesto          # el de la ruta, con versión vigente (404 si no)
    lote_del_presupuesto(presupuesto, pk)   # un lote suyo, vigente o retirado (404 si no)

Capturar exige también ver: quien no tiene «ver el programa» no entra a ninguna pantalla del
programa. Ninguna muestra importes, tenga o no «ver costos» (ADR 0004).
"""

from django.http import Http404
from django.shortcuts import get_object_or_404

from cobro import pantallas as de_cobro
from cuentas.acciones import Accion
from obras.familias import Con, Familia
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Lote, Presupuesto

PROGRAMA = Familia(
    "Programa semanal",
    abre=Con(Accion.VER_PROGRAMA),
    edita=Con(Accion.VER_PROGRAMA) & Con(Accion.CAPTURAR_PROGRAMA),
)

ENTREGAS = Familia(
    "Programa de entregas",
    abre=Con(Accion.VER_PROGRAMA) | de_cobro.CONTRATOS.quien_abre | Con(Accion.EDITAR_ENTREGAS),
    edita=Con(Accion.EDITAR_ENTREGAS),
)


def lo_captura(usuario, obra: Obra) -> bool:
    return PROGRAMA.exigir(usuario, obra)


def exigir_que_lo_capture(usuario, obra: Obra) -> None:
    PROGRAMA.exigir(usuario, obra, envia=True)


def presupuesto(pk) -> Presupuesto:
    return get_object_or_404(
        Presupuesto.objects.filter(vigente__isnull=False).select_related("obra"), pk=pk
    )


def lote_del_presupuesto(presupuesto: Presupuesto, pk: int) -> Lote:
    for lote in [*vigente.lotes(presupuesto), *vigente.lotes_retirados(presupuesto)]:
        if lote.pk == pk:
            return lote
    raise Http404
