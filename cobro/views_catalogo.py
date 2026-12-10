"""Pantallas del catálogo del contrato (#202).

Consulta quien tiene «ver estimaciones al cliente»; captura quien además tiene «preparar y emitir
estimaciones» (capturar es ver los precios: sin ver no entra). Nadie más ve los precios alzados
(ADR 0004).

    catalogo           -> los conceptos del contrato, el alta y el cierre del catálogo original
    concepto           -> un concepto: sus datos (y cambiarlos), su historial, sus posiciones
                          ligadas y sus planos de conjunto
    unidades           -> las unidades terminadas hoy de cada concepto ligado, lote por lote,
                          con aviso si rebasan la cantidad contractual; solo consulta
    cerrar_catalogo, posiciones, desligar, planos_del_concepto, quitar_concepto -> solo POST
"""

from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cobro import catalogo, pantallas, unidades
from cobro.forms import FormularioDeConcepto
from cobro.models import ConceptoDelContrato, PlanoDeConjunto
from cuentas import enviados

_DATOS = (
    "clave",
    "grupo",
    "descripcion",
    "unidad",
    "cantidad",
    "precio_alzado",
    "unidad_de_conteo",
)


def catalogo_del_contrato(request, pk):
    elegido = pantallas.contrato(pk)
    prepara = pantallas.CONTRATOS.exigir(request.user, elegido.obra, envia=request.method == "POST")
    form = FormularioDeConcepto(request.POST or None, contrato=elegido) if prepara else None
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            nuevo = catalogo.agregar(
                request.user,
                elegido,
                convenio=datos.get("convenio"),
                **{campo: datos[campo] for campo in _DATOS},
            )
        except catalogo.CatalogoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"Concepto {nuevo.clave} agregado.")
            return redirect("cobro:concepto", nuevo.pk)
    conceptos = catalogo.de(elegido)
    ligadas = catalogo.partidas_ligadas(elegido)
    filas = [catalogo.EnElCatalogo(c, ligadas.get(c.pk, ())) for c in conceptos]
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "conceptos": conceptos,
        "grupos": catalogo.por_grupo(filas),
        "total": sum((f.importe for f in filas), Decimal(0)),
        "prepara": prepara,
        "form": form,
    }
    return render(request, "cobro/catalogo.html", contexto)


@require_POST
def cerrar_catalogo(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    try:
        catalogo.cerrar(request.user, elegido)
    except catalogo.CatalogoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(
            request, "Catálogo original cerrado: desde ahora cada cambio cita un convenio."
        )
    return redirect("cobro:catalogo", elegido.pk)


def concepto(request, pk):
    elegido = _concepto(pk)
    contrato = elegido.contrato
    prepara = pantallas.CONTRATOS.exigir(
        request.user, contrato.obra, envia=request.method == "POST"
    )
    form = None
    if prepara:
        inicial = {campo: getattr(elegido, campo) for campo in _DATOS}
        form = FormularioDeConcepto(request.POST or None, contrato=contrato, initial=inicial)
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            catalogo.cambiar(
                request.user,
                elegido,
                convenio=datos.get("convenio"),
                **{campo: datos[campo] for campo in _DATOS},
            )
        except catalogo.CatalogoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"Concepto {datos['clave']} guardado.")
            return redirect("cobro:concepto", elegido.pk)
    candidatas = catalogo.candidatas(contrato)
    en_candidatas = {c.clave for c in candidatas}
    ligadas = catalogo.ligadas(elegido)
    contexto = {
        "obra": contrato.obra,
        "contrato": contrato,
        "concepto": elegido,
        "form": form,
        "prepara": prepara,
        "prototipos": catalogo.por_prototipo_y_nivel(candidatas),
        "a_mano": not ligadas,
        # Ligadas a una posición que ya no está en los prototipos del contrato (quitaron sus
        # lotes o se retiró): se ven y se desligan aparte.
        "fuera": [p for p in ligadas if p.pk not in en_candidatas],
        "planos": list(contrato.planos.all()),
        "asignados": {plano.pk for plano in elegido.planos.all()},
        "cambios": list(elegido.cambios.select_related("convenio", "hecho_por")),
    }
    return render(request, "cobro/concepto.html", contexto)


@require_POST
def posiciones(request, pk):
    elegido = _concepto(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.contrato.obra)
    marcadas = enviados.enteros(request.POST.getlist("posicion"))
    try:
        catalogo.elegir_posiciones(elegido, marcadas)
    except catalogo.CatalogoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Posiciones de {elegido.clave} guardadas.")
    return redirect("cobro:concepto", elegido.pk)


@require_POST
def desligar(request, pk):
    elegido = _concepto(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.contrato.obra)
    if (posicion := enviados.entero(request.POST.get("posicion"))) is not None:
        try:
            catalogo.desligar(elegido, posicion)
        except catalogo.CatalogoRechazado as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, "Posición desligada.")
    return redirect("cobro:concepto", elegido.pk)


@require_POST
def planos_del_concepto(request, pk):
    elegido = _concepto(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.contrato.obra)
    pks = enviados.enteros(request.POST.getlist("plano"))
    try:
        catalogo.asignar_planos(elegido, PlanoDeConjunto.objects.filter(pk__in=pks))
    except catalogo.CatalogoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Planos de {elegido.clave} guardados.")
    return redirect("cobro:concepto", elegido.pk)


@require_POST
def quitar_concepto(request, pk):
    elegido = _concepto(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.contrato.obra)
    try:
        catalogo.quitar(elegido)
    except catalogo.CatalogoRechazado as rechazo:
        messages.error(request, str(rechazo))
        return redirect("cobro:concepto", elegido.pk)
    messages.success(request, f"Concepto {elegido.clave} quitado.")
    return redirect("cobro:catalogo", elegido.contrato_id)


def unidades_terminadas(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_vea(request.user, elegido.obra)
    ligadas = catalogo.partidas_ligadas(elegido)
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        # Cada concepto ligado con sus partidas, para el encabezado de su sección.
        "conceptos": [(c, ligadas.get(c.concepto.pk, ())) for c in unidades.terminadas(elegido)],
        "a_mano": [c for c in catalogo.de(elegido) if not c.ligadas],
    }
    return render(request, "cobro/unidades.html", contexto)


def _concepto(pk) -> ConceptoDelContrato:
    return get_object_or_404(
        ConceptoDelContrato.objects.select_related(
            "contrato__obra", "contrato__empresa", "convenio"
        ),
        pk=pk,
    )
