"""«Firmas de autorización» (Administración): la firma de autorización de cada obra, solo del
administrador (`ADMINISTRAR_OBRAS`). Sigue el patrón de «Firmantes» de cobro: la lista de las
obras y, por obra, su firma.

    firmas_de_autorizacion_de_las_obras -> todas las obras con su firma o «Sin firma»
    firma_de_autorizacion               -> la firma de una obra: verla, guardarla
    quitar_la_firma_de_autorizacion
    subida_de_la_firma_de_autorizacion  -> la URL firmada para subir la imagen (adjunto.js)

La imagen se sube directo al bucket con `archivos`; la pantalla muestra la copia reducida que
imprime el PDF del pedido.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos
import archivos.pantallas
from compras import firmas_de_autorizacion
from compras.forms_pedidos import FormularioDeFirma
from cuentas.acciones import Accion
from cuentas.permisos import exigir
from obras.models import Obra


def firmas_de_autorizacion_de_las_obras(request):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    filas = firmas_de_autorizacion.de_las_obras()
    return render(request, "compras/firmas_de_autorizacion.html", {"filas": filas})


def firma_de_autorizacion(request, obra_pk):
    elegida = _elegida(request, obra_pk)
    if request.method != "POST":
        return _pantalla(request, elegida)
    form = FormularioDeFirma(request.POST)
    if form.is_valid():
        datos = form.cleaned_data
        try:
            firmas_de_autorizacion.guardar(
                request.user,
                elegida,
                cargo=datos["cargo"],
                nombre=datos["nombre"],
                ficha=datos["firma"],
            )
        except firmas_de_autorizacion.FirmaRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Firma de autorización de {elegida} guardada.")
            return redirect("compras:firma_de_autorizacion", elegida.pk)
    return _pantalla(request, elegida, form)


@require_POST
def quitar_la_firma_de_autorizacion(request, obra_pk):
    elegida = _elegida(request, obra_pk)
    firmas_de_autorizacion.quitar(request.user, elegida)
    messages.success(request, f"{elegida} quedó sin firma: sus pedidos nuevos salen sin ella.")
    return redirect("compras:firma_de_autorizacion", elegida.pk)


@require_POST
def subida_de_la_firma_de_autorizacion(request, obra_pk):
    """La ficha solo sirve para la firma de esta obra."""
    elegida = _elegida(request, obra_pk)
    return archivos.pantallas.subida(
        request, firmas_de_autorizacion.prefijo(elegida), formato=archivos.FIRMAS
    )


def _elegida(request, obra_pk) -> Obra:
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    return get_object_or_404(Obra, pk=obra_pk)


def _pantalla(request, elegida: Obra, form: FormularioDeFirma | None = None):
    """La pantalla con su formulario; el que llega es el que se envió, con sus errores."""
    firma = firmas_de_autorizacion.de(elegida)
    if form is None:
        inicial = {}
        if firma:
            inicial = {"cargo": firma.cargo_de_la_firma, "nombre": firma.nombre_de_la_firma}
        form = FormularioDeFirma(initial=inicial)
    contexto = {
        "obra": elegida,
        "firma": firma,
        "form": form,
        "ver": _url_para_verla(firma.firma) if firma else "",
    }
    return render(request, "compras/firma_de_autorizacion.html", contexto)


def _url_para_verla(clave: str) -> str:
    """La URL para ver la imagen; vacía si el bucket no responde (la pantalla lo dice)."""
    try:
        return archivos.url(clave)
    except archivos.ArchivoRechazado:
        return ""
