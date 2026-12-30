"""El catálogo de almacenes, de Administración: lo abre y lo cambia quien administra obras
(`ADMINISTRAR_OBRAS`). Las reglas y el historial son de `almacen.conexiones`.

    catalogo       -> cada almacén con las obras que surte
    almacen        -> uno: su nombre, sus obras (separarlas) y conectarle otra
    conectar_obra  -> si hay claves con otra descripción, vuelve con las dos y pide confirmar
    separar_obra
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from almacen import almacenes, conexiones
from almacen.forms_almacenes import FormularioDeConexion, FormularioDelAlmacen
from almacen.models import Almacen
from cuentas.acciones import Accion
from cuentas.lo_mostrado import Cambiaron
from cuentas.permisos import exigir
from obras.models import Obra


def catalogo(request):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    return render(request, "almacen/almacenes.html", {"almacenes": conexiones.lista()})


def almacen(request, pk):
    elegido = _almacen_que_administra(request, pk)
    form = _formulario_del_nombre(elegido, request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            conexiones.renombrar(
                request.user, elegido, form.cleaned_data["nombre"], mostrado=form.lo_mostrado()
            )
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        except conexiones.ConexionRechazada as error:
            form.add_error("nombre", error.mensajes)
        else:
            messages.success(request, f"Almacén {elegido} guardado.")
            return redirect("almacen:almacenes")
    return _pantalla(request, elegido, form=form)


@require_POST
def conectar_obra(request, pk):
    elegido = _almacen_que_administra(request, pk)
    form = FormularioDeConexion(request.POST, almacen=elegido)
    por_confirmar = None
    if form.is_valid():
        obra = form.cleaned_data["obra"]
        try:
            conexiones.conectar(
                request.user, obra, elegido, confirmadas=form.cleaned_data["confirmadas"]
            )
        except conexiones.FaltaConfirmar as falta:
            por_confirmar = {"obra": obra, "revision": falta.revision}
        except conexiones.ConexionRechazada as error:
            form.add_error(None, error.mensajes)
        else:
            messages.success(request, f"El almacén {elegido} ya surte a {obra}.")
            return redirect("almacen:almacen", elegido.pk)
    return _pantalla(request, elegido, form_de_conexion=form, por_confirmar=por_confirmar)


@require_POST
def separar_obra(request, pk, obra_pk):
    elegido = _almacen_que_administra(request, pk)
    obra = get_object_or_404(Obra, pk=obra_pk)
    try:
        suyo = conexiones.separar(request.user, obra, de=elegido)
    except conexiones.ConexionRechazada as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{obra} ya no usa el almacén {elegido}: ahora la surte {suyo}.")
    return redirect("almacen:almacen", elegido.pk)


def _almacen_que_administra(request, pk) -> Almacen:
    """403 a quien no administra las obras, exista o no el almacén."""
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    return get_object_or_404(Almacen, pk=pk)


def _formulario_del_nombre(elegido: Almacen, datos=None) -> FormularioDelAlmacen:
    return FormularioDelAlmacen(datos, initial={"nombre": elegido.nombre})


def _pantalla(request, elegido: Almacen, *, form=None, form_de_conexion=None, por_confirmar=None):
    """La pantalla con sus formularios; el que llega es el que se envió, con sus errores."""
    elegido = get_object_or_404(Almacen, pk=elegido.pk)  # como quedó, no como llegó en el envío
    sus_obras = almacenes.obras(elegido)
    con_historia = almacenes.con_historia(sus_obras) if len(sus_obras) > 1 else set()
    contexto = {
        "almacen": elegido,
        "obras": [(obra, obra.pk not in con_historia) for obra in sus_obras],
        "comparte": len(sus_obras) > 1,
        "hay_otras": Obra.objects.exclude(en_su_almacen__almacen=elegido).exists(),
        "form": _formulario_del_nombre(elegido) if form is None else form,
        "form_de_conexion": form_de_conexion or FormularioDeConexion(almacen=elegido),
        "por_confirmar": por_confirmar,
    }
    return render(request, "almacen/almacen.html", contexto)
