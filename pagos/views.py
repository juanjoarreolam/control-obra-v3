"""Las pantallas de Pagos, de General. Las abre quien abre Pagos en alguna obra
(`acceso.PAGOS`); 403 si en ninguna, o si envía algo.

    lo_por_pagar -> lo por pagar de sus obras (`pagos.lo_por_pagar`), con los filtros
                    `?empresa=<pk>&obra=<pk>`: vacío es todas; `empresa=sin-empresa`, los
                    contratos que aún no la tienen; uno que no existe da 404, y una obra que no
                    ve no trae nada
"""

from django.http import Http404
from django.shortcuts import get_object_or_404, render

from compras.models import Empresa
from obras.models import Obra
from pagos import acceso
from pagos import lo_por_pagar as consulta


def lo_por_pagar(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa = (
        consulta.SIN_EMPRESA
        if request.GET.get("empresa") == consulta.SIN_EMPRESA.pk
        else _elegido(request, "empresa", Empresa)
    )
    obra = _elegido(request, "obra", Obra)
    return render(
        request,
        "pagos/lo_por_pagar.html",
        {
            "lectura": consulta.de(request.user, empresa=empresa, obra=obra),
            "empresas": consulta.empresas(request.user),
            "obras": consulta.obras(request.user),
            "empresa_elegida": empresa,
            "obra_elegida": obra,
        },
    )


def _elegido(request, nombre: str, modelo):
    """El registro de `modelo` que pide `?<nombre>=<pk>`; None si no pide ninguno."""
    pk = request.GET.get(nombre, "")
    if not pk:
        return None
    if not pk.isdigit():
        raise Http404
    return get_object_or_404(modelo, pk=pk)
