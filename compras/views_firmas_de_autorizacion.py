"""«Firmas de autorización» (Administración): la firma de autorización de cada obra, solo del
administrador (`ADMINISTRAR_OBRAS`). Sigue el patrón de «Firmantes» de cobro: la lista de las
obras y, por obra, su firma.

    firmas_de_autorizacion_de_las_obras -> todas las obras con su firma o «Sin firma»
    firma_de_autorizacion_de_la_obra    -> la firma de una obra: verla, guardarla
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
from compras.models import FirmaDeAutorizacion
from cuentas.acciones import Accion
from cuentas.lo_mostrado import Cambiaron
from cuentas.permisos import exigir
from obras.models import Obra


def firmas_de_autorizacion_de_las_obras(request):
    exigir(request.user, Accion.ADMINISTRAR_OBRAS)
    filas = firmas_de_autorizacion.de_las_obras()
    return render(request, "compras/firmas_de_autorizacion.html", {"filas": filas})


def firma_de_autorizacion_de_la_obra(request, obra_pk):
    elegida = _elegida(request, obra_pk)
    if request.method != "POST":
        return _pantalla(request, elegida)
    form = _formulario(firmas_de_autorizacion.de(elegida), request.POST)
    if form.is_valid():
        datos = form.cleaned_data
        try:
            firmas_de_autorizacion.guardar(
                request.user,
                elegida,
                cargo=datos["cargo"],
                nombre=datos["nombre"],
                ficha=datos["firma"],
                mostrado=form.lo_mostrado(),
            )
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron, _cambio_la_firma(elegida, cambiaron.ahora))
        except firmas_de_autorizacion.FirmaRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Firma de autorización de {elegida} guardada.")
            return redirect("compras:firma_de_autorizacion", elegida.pk)
    return _pantalla(request, elegida, form)


def _cambio_la_firma(obra: Obra, ahora: dict) -> str:
    """Otra persona cambió la firma mientras esta pantalla estaba abierta: de quién es ahora."""
    de_quien = "ahora la obra no tiene firma"
    if ahora["imagen"]:
        de_quien = f"ahora es de {', '.join(filter(None, (ahora['nombre'], ahora['cargo'])))}"
    return (
        f"La firma de «{obra}» cambió mientras tenías abierta la pantalla: {de_quien}. Vuelve a "
        "revisarla."
    )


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


def _formulario(vigente: FirmaDeAutorizacion | None, datos=None) -> FormularioDeFirma:
    inicial = {"cargo": "", "nombre": "", "imagen": ""}
    if vigente:
        inicial = {
            "cargo": vigente.cargo_de_la_firma,
            "nombre": vigente.nombre_de_la_firma,
            "imagen": vigente.firma,
        }
    return FormularioDeFirma(datos, initial=inicial)


def _pantalla(request, elegida: Obra, form: FormularioDeFirma | None = None):
    """La pantalla con su formulario; el que llega es el que se envió, con sus errores."""
    vigente = firmas_de_autorizacion.de(elegida)
    contexto = {
        "obra": elegida,
        "firma": vigente,
        "form": _formulario(vigente) if form is None else form,
        "ver": archivos.pantallas.url_para_ver(vigente.firma) if vigente else "",
    }
    return render(request, "compras/firma_de_autorizacion.html", contexto)
