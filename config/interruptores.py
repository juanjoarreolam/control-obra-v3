"""El interruptor «Cobro al cliente» (`settings.COBRO_AL_CLIENTE`, #487).

Apagado, las pantallas de los contratos con el cliente (todas las rutas de `cobro`, firmantes
incluidos) y las del programa de entregas (`programa.views_entregas`) responden 404, también a
quien tiene sus permisos, y la navegación no las ofrece. Lo ya capturado se queda guardado y
sigue protegiendo sus lotes y partidas: el interruptor solo cierra pantallas. Encendido, todo
queda como siempre.

Las demás apps lo leen directo de `settings.COBRO_AL_CLIENTE`. El editor de roles, apagado, no
ofrece los permisos que no abren nada (`cuentas.acciones.SIN_EL_COBRO_NO_SE_OFRECEN`: los del
cobro, `DEL_COBRO_AL_CLIENTE`, y «Ver precio de venta», #720) y los roles conservan los que ya
tenían (#488).
"""

from django.conf import settings
from django.http import Http404

# Las rutas del programa de entregas: cuelgan del contrato con el cliente.
DEL_PROGRAMA_DE_ENTREGAS = frozenset(
    {
        "programa:entregas_de_la_obra",
        "programa:entregas",
        "programa:entrega_del_lote",
        "programa:leyenda",
    }
)


def apagada(ruta: str) -> bool:
    """¿Apaga el interruptor la pantalla de esta ruta («cobro:contrato»)?"""
    if settings.COBRO_AL_CLIENTE:
        return False
    return ruta.partition(":")[0] == "cobro" or ruta in DEL_PROGRAMA_DE_ENTREGAS


class CobroAlCliente:
    """Middleware: la ruta apagada responde 404 antes de llegar a su vista."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        if apagada(request.resolver_match.view_name):
            raise Http404("El cobro al cliente está apagado.")
        return None
