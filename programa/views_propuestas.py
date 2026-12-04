"""Generar la requisición propuesta desde el programa de suministros (#217, ADR 0013).

    generar -> solo POST (`semana` = inicio de una de las 5 semanas visibles): arma la propuesta
               de esa semana y lleva a ella (`compras:requisicion`, donde se edita, envía o
               descarta). Si ya hay una, pinta la confirmación; con `reemplazar=1`, descarta la
               anterior con sus ediciones y arma otra. Con el saldo inicial de avance abierto
               vuelve a suministros con el aviso como mensaje, haya o no propuesta.

La genera quien ve el programa y puede «crear, enviar y cancelar requisiciones» en la obra. La
confirmación no muestra importes, como ninguna pantalla del programa (ADR 0004).
"""

import datetime

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from compras import acceso as de_compras
from compras.propuestas import PropuestaRechazada, YaHayPropuesta
from obras.models import Obra
from programa import pantallas, propuestas, semanas


@require_POST
def generar(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    pantallas.PROGRAMA.exigir(request.user, obra)
    de_compras.REQUISICIONES.exigir(request.user, obra, envia=True)
    semana = _semana(request, obra)
    try:
        propuesta = propuestas.generar(
            obra, semana, reemplazar=request.POST.get("reemplazar") == "1"
        )
    except YaHayPropuesta as ya:
        contexto = {"obra": obra, "semana": semana, "propuesta": ya.propuesta}
        return render(request, "programa/generar_propuesta.html", contexto)
    except PropuestaRechazada as rechazo:
        messages.error(request, str(rechazo))
        suministros = reverse("programa:suministros", args=[obra.pk])
        return redirect(f"{suministros}?semana={semana.inicio.isoformat()}")
    messages.success(request, "Requisición propuesta generada: revísala y envíala a compras.")
    return redirect("compras:requisicion", pk=propuesta.pk)


def _semana(request, obra) -> semanas.Semana:
    """La semana visible que empieza en `semana` (404 si no es una de ellas)."""
    try:
        inicio = datetime.date.fromisoformat(request.POST.get("semana", ""))
    except ValueError:
        raise Http404 from None
    semana = next((s for s in semanas.visibles(obra) if s.inicio == inicio), None)
    if semana is None:
        raise Http404
    return semana
