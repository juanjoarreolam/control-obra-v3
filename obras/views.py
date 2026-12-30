"""Vistas de obras: lista y detalle según permisos, alta y edición del administrador, la ficha
de la obra, roles por usuario y la bandeja de avisos."""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cuentas import enlaces
from cuentas import usuarios as cambios_de_usuarios
from cuentas.acciones import Accion
from cuentas.lo_mostrado import Cambiaron
from cuentas.permisos import exigir, filtrar, puede
from obras import avisos, indirectos, parametros
from obras.asignaciones import asignar_rol, por_obra, quitar_rol
from obras.forms import (
    FormularioDeAsignacion,
    FormularioDeIndirectos,
    FormularioDeLaFicha,
    FormularioDeObra,
)
from obras.models import Asignacion, Obra

AVISOS_POR_PAGINA = 100


def lista(request):
    administra = puede(request.user, Accion.ADMINISTRAR_OBRAS)
    obras = Obra.objects.all()
    if not administra:
        obras = filtrar(request.user, Accion.VER_OBRA, obras, campo="pk")
    renglones = [(obra, puede(request.user, Accion.VER_OBRA, obra)) for obra in obras]
    contexto = {
        "renglones": renglones,
        "administra": administra,
        # Quien publica lo hace en cualquier obra: también en la que no ve, que no tiene menú.
        "publica": puede(request.user, Accion.PUBLICAR_PRESUPUESTOS),
    }
    return render(request, "obras/lista.html", contexto)


def obra(request, pk):
    """La casa de la obra. Quien tiene «Fijar el % de indirectos» en ella lo fija aquí, con su
    formulario, aunque no vea costos; los demás no lo ven y su envío es un 403. El % y el total de
    la bolsa de indirectos, a quien ve costos, le llegan de `config/navegacion.py`."""
    elegida = get_object_or_404(Obra, pk=pk)
    exigir(request.user, Accion.VER_OBRA, elegida)
    fija = puede(request.user, Accion.FIJAR_INDIRECTOS, elegida)
    if request.method == "POST" and not fija:
        raise PermissionDenied
    form = None
    if fija:
        inicial = {"porcentaje_de_indirectos": elegida.porcentaje_de_indirectos}
        form = FormularioDeIndirectos(request.POST or None, initial=inicial)
        if request.method == "POST" and form.is_valid():
            try:
                indirectos.fijar(
                    request.user, elegida, form.cleaned_data["porcentaje_de_indirectos"]
                )
            except ValidationError as error:
                form.add_error("porcentaje_de_indirectos", error)
            else:
                messages.success(request, "% de indirectos guardado.")
                return redirect("obras:obra", pk=elegida.pk)
    # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
    umbral = None
    if puede(request.user, Accion.VER_COSTOS, elegida):
        umbral = elegida.umbral_de_autorizacion
    contexto = {"obra": elegida, "umbral": umbral, "indirectos": form}
    return render(request, "obras/obra.html", contexto)


def nueva(request):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    form = FormularioDeObra(request.POST or None)
    if request.method == "POST" and form.is_valid():
        # Con su almacén o ninguno: nace al guardarla, en una señal que Django manda cuando la
        # transacción de `save()` ya cerró.
        with transaction.atomic():
            creada = form.save()
        messages.success(
            request,
            f"Obra {creada} dada de alta. Sigue: publicar su presupuesto y dar los roles.",
        )
        return redirect("obras:lista")
    return render(request, "obras/editar.html", {"form": form, "obra": None})


def editar(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    elegida = get_object_or_404(Obra, pk=pk)
    form = FormularioDeObra(request.POST or None, instance=elegida)
    if request.method == "POST" and form.is_valid():
        try:
            parametros.cambiar(
                request.user, elegida, mostrado=form.lo_mostrado(), **form.cleaned_data
            )
        except ValidationError as error:  # la obra empezó a usar su fecha de corte mientras tanto
            form.add_error(None, error)
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        else:
            messages.success(request, f"Obra {elegida} guardada.")
            return redirect("obras:lista")
    return render(request, "obras/editar.html", {"form": form, "obra": elegida})


def ficha(request, pk):
    """La ficha de la obra: la consulta quien tiene rol en ella y la edita quien puede."""
    elegida = get_object_or_404(Obra, pk=pk)
    # El administrador la edita aunque no tenga rol en la obra; los demás necesitan uno.
    la_ve = puede(request.user, Accion.VER_OBRA, elegida)
    edita = puede(request.user, Accion.ADMINISTRAR_OBRAS) or puede(
        request.user, Accion.EDITAR_FICHA, elegida
    )
    if not edita:
        exigir(request.user, Accion.VER_OBRA, elegida)
        if request.method == "POST":
            raise PermissionDenied
    form = FormularioDeLaFicha(request.POST or None, instance=elegida) if edita else None
    if form is not None and request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Ficha de la obra guardada.")
        return redirect("obras:ficha", pk=elegida.pk)
    return render(request, "obras/ficha.html", {"obra": elegida, "form": form, "la_ve": la_ve})


def roles(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    usuarios = (
        get_user_model()
        .objects.filter(is_active=True)
        .prefetch_related("asignaciones__rol", "asignaciones__obra")
    )
    for usuario in usuarios:
        usuario.roles_por_obra = por_obra(usuario.asignaciones.all())
    return render(request, "obras/roles.html", {"usuarios": usuarios})


def roles_de_usuario(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    usuario = get_object_or_404(get_user_model(), pk=pk)
    cambia = cambios_de_usuarios.puede_cambiar(request.user, usuario)
    if request.method == "POST" and not cambia:
        return _no_se_le_cambian_los_roles(request, usuario)
    form = FormularioDeAsignacion(request.POST or None)
    if request.method == "POST" and form.is_valid():
        rol, obra = form.cleaned_data["rol"], form.cleaned_data["obra"]
        asignar_rol(request.user, usuario, rol, obra)
        donde = obra.nombre if obra else "todas las obras, también las futuras"
        messages.success(request, f"{usuario.username} ya es {rol} en {donde}.")
        return redirect("obras:roles_de_usuario", pk=usuario.pk)
    asignaciones = por_obra(usuario.asignaciones.select_related("rol", "obra"))
    contexto = {"usuario": usuario, "asignaciones": asignaciones, "form": form, "cambia": cambia}
    return render(request, "obras/roles_de_usuario.html", contexto)


@require_POST
def quitar(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    asignacion = get_object_or_404(Asignacion.objects.select_related("usuario"), pk=pk)
    usuario = asignacion.usuario
    if not cambios_de_usuarios.puede_cambiar(request.user, usuario):
        return _no_se_le_cambian_los_roles(request, usuario)
    quitar_rol(request.user, asignacion)
    messages.success(request, "Rol quitado.")
    return redirect("obras:roles_de_usuario", pk=usuario.pk)


def _no_se_le_cambian_los_roles(request, usuario):
    messages.error(request, cambios_de_usuarios.SOLO_SUPERUSUARIOS)
    return redirect("obras:roles_de_usuario", pk=usuario.pk)


def bandeja(request):
    """Los avisos de quien entra, el más nuevo primero, en páginas de `AVISOS_POR_PAGINA` con el
    pie de `templates/_paginas.html` (`?pagina=`). Una página que no existe la resuelve
    `Paginator.get_page`: un número de más, o el cero, lleva a la última; lo que no es número, a
    la primera."""
    pagina = Paginator(avisos.bandeja(request.user), AVISOS_POR_PAGINA).get_page(
        request.GET.get("pagina")
    )
    return render(request, "obras/avisos.html", {"pagina": pagina})


@require_POST
def abrir_aviso(request, pk):
    """Marca el aviso como leído y lleva a lo que avisa."""
    recibido = get_object_or_404(avisos.bandeja(request.user), pk=pk)
    avisos.marcar_leido(request.user, recibido)
    return redirect(enlaces.interno(recibido.aviso.enlace) or "obras:avisos")


@require_POST
def avisos_leidos(request):
    avisos.marcar_leidos(request.user)
    return redirect("obras:avisos")
