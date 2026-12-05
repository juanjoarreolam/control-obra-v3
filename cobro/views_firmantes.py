"""Pantallas de los firmantes: solo del administrador (`Accion.ADMINISTRAR_FIRMANTES`).

El administrador no tiene la obra por serlo: estas pantallas muestran de cada contrato su
número, su obra y su empresa, nunca sus montos (ADR 0004). Son las únicas que piden la URL de
una imagen de firma (ADR 0007).

    todos_los_firmantes -> los contratos de todas las obras con sus firmantes
    del_contrato        -> los dos firmantes de un contrato, con su firma; alta y cambio
    subida_de_firma     -> la URL firmada para subir la imagen de firma (PNG o JPEG)
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos.pantallas
from cobro import firmantes, pantallas
from cobro.forms import FormularioDeFirmante
from cobro.models import Contrato
from cuentas.acciones import Accion
from cuentas.permisos import exigir


def todos_los_firmantes(request):
    exigir(request.user, Accion.ADMINISTRAR_FIRMANTES)
    todos = Contrato.objects.select_related("obra", "empresa").order_by("obra__nombre", "numero")
    filas = [(c, firmantes.de(c)) for c in todos]
    return render(request, "cobro/todos_los_firmantes.html", {"filas": filas})


def del_contrato(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_FIRMANTES)
    elegido = get_object_or_404(Contrato.objects.select_related("obra", "empresa"), pk=pk)
    con_error = None
    if request.method == "POST":
        form = FormularioDeFirmante(request.POST, auto_id=f"{request.POST.get('papel')}_%s")
        if form.is_valid():
            datos = form.cleaned_data
            try:
                guardado = firmantes.guardar(
                    request.user,
                    elegido,
                    datos["papel"],
                    nombre=datos["nombre"],
                    cargo=datos["cargo"],
                    ficha=datos["firma"],
                )
            except firmantes.FirmanteRechazado as rechazo:
                form.add_error(None, str(rechazo))
            else:
                messages.success(request, f"Firmante «{guardado.get_papel_display()}» guardado.")
                return redirect("cobro:firmantes", elegido.pk)
        con_error = form
    papeles = []
    for papel, firmante in firmantes.de(elegido):
        if con_error is not None and con_error.data.get("papel") == papel:
            form = con_error
        else:
            inicial = {"papel": papel.value}
            if firmante:
                inicial |= {"nombre": firmante.nombre, "cargo": firmante.cargo}
            form = FormularioDeFirmante(initial=inicial, auto_id=f"{papel.value}_%s")
        papeles.append((papel, firmante, pantallas.ver(firmante.firma) if firmante else "", form))
    contexto = {"contrato": elegido, "papeles": papeles}
    return render(request, "cobro/firmantes.html", contexto)


@require_POST
def subida_de_firma(request, pk):
    """Para static/js/adjunto.js. La ficha solo sirve para las firmas de este contrato."""
    exigir(request.user, Accion.ADMINISTRAR_FIRMANTES)
    elegido = get_object_or_404(Contrato, pk=pk)
    return archivos.pantallas.subida(
        request, firmantes.prefijo_de_firmas(elegido), formato=archivos.FIRMAS
    )
