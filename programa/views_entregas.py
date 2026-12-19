"""Pantallas del programa de entregas (#218), por contrato con el cliente.

Las abre y las edita quien dice `pantallas.ENTREGAS`: quien ve el programa, quien ve los contratos
con el cliente (le pregunta a cobro) o quien edita las entregas; solo este último pone fechas y
registra entregas. Ninguna muestra importes, ni los del contrato (ADR 0004): por eso el programa
lleva su propia lista de contratos, y quien solo ve el programa no necesita entrar al contrato de
`cobro`.

    de_la_obra -> los contratos de la obra con cuántos lotes van entregados, vencidos y sin fecha
    contrato   -> sus lotes con fecha comprometida, entrega y semáforo, filtrados por etapa y
                  manzana y agrupados según «Agrupar por»; quien edita pone una fecha a los que
                  marque (un motivo si ya tenían)
    lote       -> el historial de la fecha comprometida del lote y su entrega; quien edita cambia
                  su fecha o registra la entrega con la fecha del acta
    leyenda    -> los lotes por fecha comprometida (y los sin fecha) y, dentro de cada fecha,
                  según «Agrupar por», para imprimir y colorear fuera de la app el plano de
                  conjunto
"""

import datetime

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from cobro import contratos
from cobro import pantallas as de_cobro
from cobro.models import Contrato
from cuentas import enviados
from cuentas.fechas import fecha as escrita
from obras.models import Obra
from presupuesto import ficha_del_lote
from programa import entregas, pantallas
from programa.entregas import Estado, ProgramaDeEntregasRechazado


def de_la_obra(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    pantallas.ENTREGAS.exigir(request.user, obra)
    filas = []
    for contrato in contratos.de_la_obra(obra):
        estados = [f.estado for f in entregas.lotes(contrato) if not f.retirado]
        filas.append((contrato, len(estados), _cuantos(estados)))
    return render(request, "programa/entregas_de_la_obra.html", {"obra": obra, "filas": filas})


def contrato(request, pk):
    elegido = _contrato(pk)
    obra = elegido.obra
    edita = pantallas.ENTREGAS.exigir(request.user, obra, envia=request.method == "POST")
    filtros = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    filas = entregas.lotes(elegido)
    error = ""
    if request.method == "POST":
        marcadas = set(request.POST.getlist("lote"))
        elegidos = [f.lote for f in filas if str(f.lote.pk) in marcadas]
        try:
            cambiados = entregas.comprometer(
                request.user,
                elegido,
                elegidos,
                enviados.fecha(request.POST.get("fecha")),
                enviados.texto(request.POST.get("motivo")),
            )
        except ProgramaDeEntregasRechazado as rechazo:
            error = str(rechazo)
        else:
            _avisar(request, cambiados, enviados.fecha(request.POST.get("fecha")))
            filtrado = filtros.filtrado
            return redirect(f"{request.path}?{filtrado}" if filtrado else request.path)
    else:
        marcadas = set()
    vigentes = [f for f in filas if not f.retirado]
    visibles = [f for f in vigentes if filtros.pasa(f.lote)]
    if request.method != "POST" and request.GET.get("todos") == "1":
        marcadas = {str(f.lote.pk) for f in visibles if f.estado != Estado.ENTREGADO}
    contexto = {
        "obra": obra,
        "contrato": elegido,
        "filas": visibles,
        "grupos": filtros.grupos(visibles),
        "retirados": [f for f in filas if f.retirado and filtros.pasa(f.lote)],
        "cuantos": _cuantos([f.estado for f in vigentes]),
        "total": len(vigentes),
        "edita": edita,
        "ve_el_contrato": de_cobro.ve_los_contratos(request.user, obra),
        "marcadas": marcadas,
        "fecha_elegida": request.POST.get("fecha", ""),
        "motivo": enviados.texto(request.POST.get("motivo")),
        "error": error,
        **filtros.contexto,
    }
    return render(request, "programa/entregas.html", contexto)


def lote(request, pk, lote_pk):
    elegido = _contrato(pk)
    obra = elegido.obra
    edita = pantallas.ENTREGAS.exigir(request.user, obra, envia=request.method == "POST")
    fila = next((f for f in entregas.lotes(elegido) if f.lote.pk == lote_pk), None)
    if fila is None:
        raise Http404
    error = ""
    if request.method == "POST":
        try:
            if "fecha_del_acta" in request.POST:
                entregas.entregar(
                    request.user, elegido, fila.lote, enviados.fecha(request.POST["fecha_del_acta"])
                )
                messages.success(request, f"Entrega de «{fila.lote.nombre}» registrada.")
            else:
                nueva = enviados.fecha(request.POST.get("fecha"))
                cambiados = entregas.comprometer(
                    request.user,
                    elegido,
                    [fila.lote],
                    nueva,
                    enviados.texto(request.POST.get("motivo")),
                )
                _avisar(request, cambiados, nueva)
        except ProgramaDeEntregasRechazado as rechazo:
            error = str(rechazo)
        else:
            return redirect("programa:entrega_del_lote", elegido.pk, fila.lote.pk)
    contexto = {
        "obra": obra,
        "contrato": elegido,
        "fila": fila,
        "historial": entregas.historial(fila.lote),
        "edita": edita and not fila.retirado and fila.entrega is None,
        "fecha_elegida": request.POST.get("fecha", ""),
        "acta_elegida": request.POST.get("fecha_del_acta", ""),
        "motivo": enviados.texto(request.POST.get("motivo")),
        "error": error,
    }
    return render(request, "programa/entrega_del_lote.html", contexto)


def leyenda(request, pk):
    elegido = _contrato(pk)
    pantallas.ENTREGAS.exigir(request.user, elegido.obra)
    filtros = ficha_del_lote.FiltroDeLotes(elegido.obra, request.GET)
    grupos = entregas.leyenda(entregas.lotes(elegido))
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        # Cada fecha con sus lotes por etapa o manzana (None con «ninguno»: la lista plana).
        "grupos": [(grupo, filtros.grupos(grupo.filas)) for grupo in grupos],
        "total": sum(len(g.filas) for g in grupos),
        **filtros.contexto,
    }
    return render(request, "programa/leyenda.html", contexto)


def _contrato(pk) -> Contrato:
    return get_object_or_404(Contrato.objects.select_related("obra"), pk=pk)


def _cuantos(estados: list[Estado]) -> dict[str, int]:
    """{valor del estado: cuántos}, con todos los estados, para la plantilla."""
    return {e.value: estados.count(e) for e in Estado}


def _avisar(request, cambiados: list, fecha: datetime.date | None) -> None:
    n = len(cambiados)
    if not n:
        messages.info(request, "Ya tenían esa fecha comprometida: no cambió nada.")
        return
    cuantos = "1 lote" if n == 1 else f"{n} lotes"
    messages.success(request, f"Fecha comprometida del {escrita(fecha)} en {cuantos}.")
