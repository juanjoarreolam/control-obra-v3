"""Las pantallas de Pagos, de General. Las abre quien abre Pagos en alguna obra
(`acceso.PAGOS`); 403 si en ninguna, o si envía algo. Las dos llevan los filtros
`?empresa=<pk>&obra=<pk>`: vacío es todas, `empresa=sin` es «Sin empresa» (`filtro.SIN_EMPRESA`);
uno que no existe da 404, y una obra que no ve no trae nada.

    lo_por_pagar -> lo por pagar de sus obras (`pagos.lo_por_pagar`); cada renglón liga a
                    registrar su pago (`Renglon.para_registrar`) en las obras donde el usuario
                    registra pagos (`acceso.REGISTRA`)
    lo_retenido  -> lo retenido a los contratistas de sus obras (`pagos.lo_retenido`); el folio
                    de cada contrato liga a él donde el usuario ve los contratos
"""

from django.http import Http404
from django.shortcuts import get_object_or_404, render

from compras.models import Empresa
from obras.models import Obra
from pagos import acceso, filtro
from pagos import lo_por_pagar as consulta
from pagos import lo_retenido as de_lo_retenido
from subcontratos import pantallas as de_subcontratos


def lo_por_pagar(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    return render(
        request,
        "pagos/lo_por_pagar.html",
        {
            "lectura": consulta.de(request.user, empresa=empresa, obra=obra),
            "registra_en": set(acceso.REGISTRA.obras(request.user).values_list("pk", flat=True)),
            **_opciones(request, empresa, obra),
        },
    )


def lo_retenido(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    ven_contratos = de_subcontratos.CONTRATOS.obras_donde_abre(request.user)
    return render(
        request,
        "pagos/lo_retenido.html",
        {
            "retenido": de_lo_retenido.de(request.user, empresa=empresa, obra=obra),
            "con_contratos": set(ven_contratos.values_list("pk", flat=True)),
            **_opciones(request, empresa, obra),
        },
    )


def _filtros(request) -> tuple:
    """La empresa (o «Sin empresa») y la obra que pide la dirección; None las que no pide."""
    if request.GET.get("empresa") == filtro.SIN_EMPRESA.pk:
        empresa = filtro.SIN_EMPRESA
    else:
        empresa = _elegido(request, "empresa", Empresa)
    return empresa, _elegido(request, "obra", Obra)


def _opciones(request, empresa, obra) -> dict:
    """Lo que pintan los filtros: lo que ofrecen y lo elegido."""
    return {
        "empresas": consulta.empresas(request.user),
        "obras": consulta.obras(request.user),
        "empresa_elegida": empresa,
        "obra_elegida": obra,
    }


def _elegido(request, nombre: str, modelo):
    """El registro de `modelo` que pide `?<nombre>=<pk>`; None si no pide ninguno."""
    pk = request.GET.get(nombre, "")
    if not pk:
        return None
    if not pk.isdigit():
        raise Http404
    return get_object_or_404(modelo, pk=pk)
