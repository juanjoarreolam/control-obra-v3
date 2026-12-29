"""El catálogo de almacenes (Administración): qué obras surte cada almacén, solo de quien
administra obras (`ADMINISTRAR_OBRAS`).

    lista    -> cada almacén con las obras que surte
    almacen  -> su nombre, sus obras (separarlas) y las que se le pueden conectar
    conectar, separar

La pantalla ofrece solo lo que se puede y dice por qué no lo demás; `almacen.almacenes` lo vuelve a
revisar con los candados tomados. Si la obra trae claves con otra descripción, conectar regresa a la
pantalla del almacén con la obra en la consulta (`?conectar=<pk>`): enseña las dos descripciones y
el botón que confirma justo esas. Conectar y separar no llevan la protección contra el doble envío
(ADR 0032): el segundo envío ya no cambia nada y lo dice.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from almacen import almacenes
from almacen.forms import FormularioDeAlmacen
from almacen.models import Almacen
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.lo_mostrado import Cambiaron
from cuentas.permisos import exigir
from obras.models import Obra


def lista(request):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    return render(request, "almacen/almacenes.html", {"catalogo": almacenes.catalogo()})


def almacen(request, pk):
    elegido = _elegido(request, pk)
    form = FormularioDeAlmacen(request.POST or None, initial={"nombre": elegido.nombre})
    if request.method == "POST" and form.is_valid():
        try:
            almacenes.renombrar(
                request.user, elegido, form.cleaned_data["nombre"], mostrado=form.lo_mostrado()
            )
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        except almacenes.AlmacenRechazado as error:
            if not Almacen.objects.filter(pk=pk).exists():
                return _a_la_lista(request, error)
            form.add_error("nombre", str(error))
        else:
            messages.success(request, f"«{elegido}» guardado.")
            return redirect("almacen:almacen", elegido.pk)
    por_separar = {movible.obra: movible for movible in almacenes.por_separar(elegido)}
    por_conectar = almacenes.por_conectar(elegido)
    se_conectan = [movible.obra for movible in por_conectar if not movible.impedimentos]
    contexto = {
        "almacen": elegido,
        "form": form,
        "surte": [(obra, por_separar.get(obra)) for obra in almacenes.obras(elegido)],
        "detenido": almacenes.detenido_por_un_conteo(elegido),
        "se_conectan": se_conectan,
        "no_se_conectan": [movible for movible in por_conectar if movible.impedimentos],
        **_por_confirmar(request, elegido, se_conectan),
    }
    return render(request, "almacen/almacen.html", contexto)


@require_POST
def conectar(request, pk):
    elegido = _elegido(request, pk)
    obra = _obra(request)
    if obra is None:
        messages.error(request, "Elige la obra que se conecta.")
        return redirect("almacen:almacen", pk)
    try:
        conectada = almacenes.conectar(
            request.user, obra, elegido, confirmado=request.POST.get("confirmado", "")
        )
    except almacenes.PorConfirmar:
        por_confirmar = f"{reverse('almacen:almacen', args=[pk])}?conectar={obra.pk}"
        if not request.POST.get("confirmado"):
            return redirect(f"{por_confirmar}#por-confirmar")
        messages.warning(
            request,
            "Las descripciones cambiaron desde que las viste: revísalas y confirma de nuevo.",
        )
        return redirect(por_confirmar)  # sin el ancla, que en el celular escondería el mensaje
    except almacenes.AlmacenRechazado as error:
        return _rechazado(request, pk, error)
    if conectada:
        messages.success(request, f"«{elegido}» ahora surte también a {obra}.")
    else:
        messages.info(request, f"«{elegido}» ya surte a {obra}: no cambió nada.")
    return redirect("almacen:almacen", pk)


@require_POST
def separar(request, pk):
    elegido = _elegido(request, pk)
    obra = _obra(request)
    if obra is None:
        messages.error(request, "Elige la obra que se separa.")
        return redirect("almacen:almacen", pk)
    try:
        suyo = almacenes.separar(request.user, obra, elegido)
    except almacenes.AlmacenRechazado as error:
        return _rechazado(request, pk, error)
    if suyo is not None:
        messages.success(request, f"{obra} se separó de «{elegido}»: ahora la surte «{suyo}».")
    else:
        messages.info(request, f"«{elegido}» ya no surte a {obra}: no cambió nada.")
    return redirect("almacen:almacen", pk)


def _elegido(request, pk) -> Almacen:
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    return get_object_or_404(Almacen, pk=pk)


def _obra(request) -> Obra | None:
    """La obra que manda el formulario; None si no manda una que exista."""
    return enviados.elegido(Obra.objects.all(), request.POST.get("obra"))


def _por_confirmar(request, elegido: Almacen, se_conectan: list[Obra]) -> dict:
    """La obra de `?conectar=` con las claves que traen otra descripción y su huella; nada si no se
    puede conectar o no hay qué confirmar."""
    obra = enviados.elegido(Obra.objects.all(), request.GET.get("conectar"))
    if obra not in se_conectan:
        return {}
    diferencias = almacenes.descripciones_distintas(obra, elegido)
    if not diferencias:
        return {}
    return {
        "por_confirmar": obra,
        "diferencias": diferencias,
        "huella": almacenes.huella(diferencias),
    }


def _rechazado(request, pk, error: almacenes.AlmacenRechazado):
    """Dice por qué, en la pantalla del almacén o, si mientras tanto desapareció, en la lista."""
    if not Almacen.objects.filter(pk=pk).exists():
        return _a_la_lista(request, error)
    messages.error(request, str(error))
    return redirect("almacen:almacen", pk)


def _a_la_lista(request, error: almacenes.AlmacenRechazado):
    messages.error(request, str(error))
    return redirect("almacen:almacenes")
