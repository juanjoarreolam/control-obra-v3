"""Las pantallas de «Por pagar a contratistas» (spec #909), de General. Las abre quien abre el
reporte en alguna obra (`acceso.POR_PAGAR_A_CONTRATISTAS`); 403 si en ninguna, o si envía algo.

    pantalla -> elegir la semana: un día, con el lunes de la en curso elegido y hasta su domingo
                (no ofrece semanas futuras), y el botón que descarga su PDF
    pdf      -> el PDF de la semana que contiene `?semana=AAAA-MM-DD` (`reportes.por_pagar`), como
                descarga con su lunes en el nombre: vacía es la en curso, una futura se regresa a
                la en curso (lo decide el reporte) y una que no es fecha da 404
"""

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from cuentas import periodos
from reportes import acceso, pdf_por_pagar, por_pagar
from reportes.views import fecha_pedida


def pantalla(request):
    acceso.POR_PAGAR_A_CONTRATISTAS.exigir_en_alguna(request.user, envia=request.method == "POST")
    semana = periodos.semana(timezone.localdate())
    return render(request, "reportes/por_pagar.html", {"semana": semana})


def pdf(request):
    acceso.POR_PAGAR_A_CONTRATISTAS.exigir_en_alguna(request.user, envia=request.method == "POST")
    reporte = por_pagar.reporte(request.user, fecha_pedida(request, "semana"))
    nombre = f"por-pagar-a-contratistas-{reporte.semana.inicio.isoformat()}.pdf"
    respuesta = HttpResponse(
        pdf_por_pagar.del_reporte(reporte, timezone.now()), content_type="application/pdf"
    )
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta
