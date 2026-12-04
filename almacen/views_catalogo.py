"""La página del catálogo de unidades (menú General): cada nombre, también las unidades de Opus
de los insumos, con las claves en que es unidad de compra. La abre quien da de alta unidades en
alguna obra y el administrador (`almacen.acceso.CATALOGO_DE_UNIDADES`).

Agrega un nombre quien da de alta unidades, desde la primera obra donde las da de alta
(`donde_agrega_nombres`): si es nuevo y se parece a otros, primero los ve, y se agrega hasta que
lo confirma (`confirmar`). Le llega al administrador a sus pendientes, y aquí lo marca revisado."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from almacen import unidades
from almacen.acceso import ADMINISTRAN_UNIDADES, CATALOGO_DE_UNIDADES, donde_agrega_nombres
from almacen.forms import FormularioDeNombre
from almacen.models import NombreDeUnidad


def catalogo(request):
    agrega = CATALOGO_DE_UNIDADES.exigir_en_alguna(request.user, envia=request.method == "POST")
    form = FormularioDeNombre(request.POST or None)
    nombre, parecidos = "", []
    if request.method == "POST" and form.is_valid():
        nombre = form.cleaned_data["nombre"]
        if request.POST.get("confirmar") or not (parecidos := unidades.parecidos(nombre)):
            try:
                agregado = unidades.agregar_nombre(
                    request.user, nombre, obra=donde_agrega_nombres(request.user)
                )
            except unidades.UnidadRechazada as error:
                form.add_error("nombre", str(error))
            else:
                messages.success(request, f"«{agregado}» agregado al catálogo.")
                return redirect("almacen:catalogo")
    contexto = {
        "nombres": unidades.nombres_del_catalogo(),
        "form": form if agrega else None,
        "administra": ADMINISTRAN_UNIDADES.en_alguna(request.user),
        "por_agregar": nombre,
        "parecidos": parecidos,
    }
    return render(request, "almacen/catalogo.html", contexto)


@require_POST
def renombrar_nombre(request, pk):
    """El administrador le cambia el nombre a uno de la tabla del catálogo."""
    guardado = _del_que_administra(request, pk)
    anterior = guardado.nombre
    form = FormularioDeNombre(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe el nombre nuevo, de hasta 40 caracteres.")
        return redirect("almacen:catalogo")
    try:
        unidades.renombrar(guardado, form.cleaned_data["nombre"])
    except unidades.UnidadRechazada as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"«{anterior}» ahora se llama «{guardado}».")
    return redirect("almacen:catalogo")


@require_POST
def borrar_nombre(request, pk):
    """El administrador borra de la tabla del catálogo un nombre que nadie usa."""
    guardado = _del_que_administra(request, pk)
    try:
        unidades.borrar(guardado)
    except unidades.UnidadRechazada as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"«{guardado}» se borró del catálogo.")
    return redirect("almacen:catalogo")


@require_POST
def revisar_nombre(request, pk):
    """El administrador marca revisado un nombre agregado a mano: sale de sus pendientes."""
    guardado = _del_que_administra(request, pk)
    unidades.revisar_nombre(guardado)
    messages.success(request, f"«{guardado}» revisado.")
    return redirect("almacen:catalogo")


def _del_que_administra(request, pk) -> NombreDeUnidad:
    if not ADMINISTRAN_UNIDADES.en_alguna(request.user):
        raise PermissionDenied
    return get_object_or_404(NombreDeUnidad, pk=pk)
