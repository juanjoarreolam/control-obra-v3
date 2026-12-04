"""Pantallas del cumplimiento semanal (de lectura, con «ver el programa») y la reprogramación
sugerida que sale en la hoja del lote (con «capturar el programa»). Sin importes, a nadie.

    cumplimiento                 -> la obra en una semana congelada (`?semana=`, por omisión la
                                    última terminada): la cifra de vivienda y aparte la de
                                    urbanización (ADR 0024) y el % de cada presupuesto, con
                                    filtros de etapa y manzana (con uno puesto, solo los que
                                    tienen lotes y su cifra)
    cumplimiento_del_presupuesto -> sus lotes con cumplidas / programadas y su %, agrupados
                                    según «Agrupar por», cada grupo con el suyo; sin lotes, sus
                                    actividades
    cumplimiento_del_lote        -> cada actividad con su paso esperado, el alcanzado y si cumplió
    sugerencia(_del_lote)        -> POST: acepta (`sugerencia=aceptar`) o descarta lo no cumplido
                                    de la semana pasada que la hoja sugiere; vuelve a la hoja

Con el saldo inicial de avance de la obra abierto, ninguna da cifra: dicen
`cumplimiento.AL_CIERRE_DEL_SALDO` (`al_cierre_del_saldo`) y la semana en curso no se dice
provisional. El saldo se pregunta una vez por pantalla (`_de_la_semana`). La sugerencia, con él
abierto, ni se acepta ni se descarta: vuelve a la hoja con `reglas.SALDO_ABIERTO`.
"""

import datetime
from urllib.parse import parse_qsl, urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from cuentas.fechas import fecha
from obras.models import Obra
from presupuesto import ficha_del_lote
from presupuesto.models import Lote, Presupuesto
from programa import cumplimiento as del_cumplimiento
from programa import pantallas, reglas, semanas, sugerencia
from programa.semanas import Semana


def cumplimiento(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    pantallas.PROGRAMA.exigir(request.user, obra)
    filtros = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    contexto = _de_la_semana(request, obra, filtros)
    if contexto["semana"]:
        contexto["de_la_obra"] = del_cumplimiento.de_la_obra(
            obra,
            contexto["semana"],
            **filtros.elegidos,
            avance_conocido=contexto["avance_conocido"],
        )
    return render(request, "programa/cumplimiento.html", {"obra": obra, **contexto})


def cumplimiento_del_presupuesto(request, pk):
    elegido = pantallas.presupuesto(pk)
    if elegido.nivel_de_lotificacion is None:
        return _del_lote(request, elegido, None)
    pantallas.PROGRAMA.exigir(request.user, elegido.obra)
    filtros = ficha_del_lote.FiltroDeLotes(elegido.obra, request.GET)
    contexto = _de_la_semana(request, elegido.obra, filtros)
    if contexto["semana"]:
        del_presupuesto = del_cumplimiento.del_presupuesto(
            elegido,
            contexto["semana"],
            **filtros.elegidos,
            avance_conocido=contexto["avance_conocido"],
        )
        contexto["del_presupuesto"] = del_presupuesto
        contexto["grupos"] = del_cumplimiento.por_grupo(filtros.grupos(del_presupuesto.lotes))
    contexto.update(obra=elegido.obra, presupuesto=elegido)
    return render(request, "programa/cumplimiento_del_presupuesto.html", contexto)


def cumplimiento_del_lote(request, pk, lote_pk):
    elegido = pantallas.presupuesto(pk)
    return _del_lote(request, elegido, pantallas.lote_del_presupuesto(elegido, lote_pk))


def _del_lote(request, presupuesto: Presupuesto, lote: Lote | None):
    obra = presupuesto.obra
    pantallas.PROGRAMA.exigir(request.user, obra)
    contexto = _de_la_semana(request, obra, ficha_del_lote.FiltroDeLotes(obra, request.GET))
    if contexto["semana"]:
        contexto["del_lote"] = del_cumplimiento.del_lote(
            presupuesto, lote, contexto["semana"], avance_conocido=contexto["avance_conocido"]
        )
    contexto.update(obra=obra, presupuesto=presupuesto, lote=lote)
    return render(request, "programa/cumplimiento_del_lote.html", contexto)


def _de_la_semana(request, obra: Obra, filtros: ficha_del_lote.FiltroDeLotes) -> dict:
    """La semana pedida (o la última terminada con actividades) y las que se ofrecen. Una
    semana que aún no se congela no tiene cumplimiento: 404. Con una semana, si el avance de la
    obra ya se conoce (`avance_conocido`, una consulta) y, si no, el aviso que lo dice
    (`al_cierre_del_saldo`)."""
    hoy = timezone.localdate()
    ofrecidas = del_cumplimiento.semanas(obra, hoy)
    pedida = request.GET.get("semana")
    if pedida:
        semana = _congelada(obra, pedida, hoy)
        if semana not in ofrecidas:
            ofrecidas = sorted([*ofrecidas, semana], reverse=True)
    else:
        terminadas = [s for s in ofrecidas if s.fin < hoy]
        semana = (terminadas or ofrecidas or [None])[0]
    consulta = ""
    avance_conocido = True
    if semana:
        avance_conocido = reglas.avance_conocido(obra)
        consulta = urlencode({"semana": semana.inicio.isoformat()})
        if filtros.filtrado:
            consulta += f"&{filtros.filtrado}"
    return {
        "semana": semana,
        "ofrecidas": ofrecidas,
        "en_curso": semanas.en_curso(obra, hoy),
        "consulta": consulta,
        # Lo que cada formulario vuelve a mandar: el de la semana, los filtros; el de los
        # filtros (`_filtro_de_lotes.html`), la semana.
        "con_los_filtros": parse_qsl(filtros.filtrado),
        "conservar": [("semana", semana.inicio.isoformat())] if semana else [],
        "avance_conocido": avance_conocido,
        "al_cierre_del_saldo": "" if avance_conocido else del_cumplimiento.AL_CIERRE_DEL_SALDO,
        "de_la_obra": None,
        "del_presupuesto": None,
        "del_lote": None,
        **filtros.contexto,
    }


def _congelada(obra: Obra, pedida: str, hoy: datetime.date) -> Semana:
    try:
        inicio = datetime.date.fromisoformat(pedida)
    except ValueError:
        raise Http404 from None
    semana = semanas.de(obra, inicio)
    if semana.inicio != inicio or not semana.congelada(hoy):
        raise Http404
    return semana


@require_POST
def sugerencia_del_presupuesto(request, pk):
    elegido = pantallas.presupuesto(pk)
    if elegido.nivel_de_lotificacion is not None:
        raise Http404
    return _sugerencia(request, elegido, None)


@require_POST
def sugerencia_del_lote(request, pk, lote_pk):
    elegido = pantallas.presupuesto(pk)
    return _sugerencia(request, elegido, pantallas.lote_del_presupuesto(elegido, lote_pk))


def _sugerencia(request, presupuesto: Presupuesto, lote: Lote | None):
    pantallas.exigir_que_lo_capture(request.user, presupuesto.obra)
    hoja = (
        reverse("programa:lote", args=[presupuesto.pk, lote.pk])
        if lote
        else reverse("programa:presupuesto", args=[presupuesto.pk])
    )
    que = request.POST.get("sugerencia")
    if not reglas.avance_conocido(presupuesto.obra):
        # Una petición armada o una hoja abierta desde antes: con el saldo abierto no hay
        # sugerencia que aceptar ni descartar (`sugerencia.de`).
        messages.error(request, reglas.SALDO_ABIERTO)
    elif que == "descartar":
        sugerencia.descartar(request.user, presupuesto, lote)
        messages.info(
            request, "Sugerencia descartada: vuelve a haber una cuando termine la semana en curso."
        )
    elif que == "aceptar":
        guardado = sugerencia.aceptar(request.user, presupuesto, lote)
        n = len(guardado.guardadas)
        if n:
            semana = fecha(guardado.guardadas[0].semana)
            cuantas = "1 actividad programada" if n == 1 else f"{n} actividades programadas"
            messages.success(request, f"Sugerencia aceptada: {cuantas} en la semana del {semana}.")
        elif not guardado.rechazos:
            messages.info(request, "Ya no hay nada que sugerir en esta hoja.")
        for rechazo in guardado.rechazos:
            messages.warning(request, f"{rechazo.partida.nombre}: {rechazo.porque}")
    return redirect(hoja)
