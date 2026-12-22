"""Pantallas de las estimaciones al cliente (#204).

Consulta quien tiene «ver estimaciones al cliente»; prepara el borrador quien además tiene
«preparar y emitir estimaciones» (preparar es ver los montos: sin ver no entra). Nadie más ve
montos de una estimación (ADR 0004).

    estimaciones     -> las del contrato con su carátula, el historial (estado, periodo, importe,
                        líquido, PDF; quién emitió y cuándo, quién canceló, cuándo y por qué) y
                        crear el borrador
    estimacion       -> la vista previa: el encabezado del contrato y las cinco secciones del PDF
                        (Carátula, Estimación, Generador, Croquis y Reporte fotográfico) con los
                        firmantes (nombre y cargo, nunca la imagen de firma)
    descargar_pdf    -> el PDF de borrador (con marca de agua y sin firmas) o, de una emitida o
                        cancelada, el que se guardó al emitirla (nunca se regenera)
    emitir           -> solo POST: emitir el borrador (genera y guarda el PDF definitivo)
    cancelar         -> cancelar la última emitida, con motivo; si hay un borrador después,
                        confirmar que se borra
    borrador         -> preparar el borrador: periodo, viviendas, unidades por concepto (excluir o
                        incluir), conceptos a mano, fotos y avisos (también si el PDF pasaría de
                        20 MB)
    a_mano           -> el volumen de un concepto a mano y los renglones de su generador
    fotos            -> las fotos de un concepto: elegir de las propuestas y subir otras
    caratula         -> sobrescribir amortizaciones y retención; liberaciones, deducciones y
                        penalizaciones
    crear_borrador, unidades, subir_fotos, quitar_foto, amortizacion, retencion, renglones,
    quitar_renglon -> solo POST
    subida_de_foto   -> la URL firmada para subir una foto del borrador directo al bucket
"""

from decimal import Decimal

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos.pantallas
from almacen.cifras import sin_coma_de_miles
from archivos import turno
from cobro import borradores, caratula, emision, estimaciones, firmantes, pantallas, pdf
from cobro.forms import (
    FormularioDeCancelacion,
    FormularioDePeriodo,
    FormularioDeRenglon,
    FormularioDeSobrescritura,
)
from cobro.models import (
    Anticipo,
    ConceptoDelContrato,
    EstimacionAlCliente,
    FotoDeLaEstimacion,
    RenglonDeLaCaratula,
    VolumenAMano,
)
from cuentas import enviados

RENGLONES_EN_BLANCO = 3  # renglones vacíos del generador a mano para capturar más
APOYO = "apoyo"  # en el formulario de amortización, el apoyo complementario
_VOLUMEN = VolumenAMano._meta.get_field("volumen")  # la columna en que cabe lo capturado a mano


def estimaciones_del_contrato(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_vea(request.user, elegido.obra)
    todas = estimaciones.del_contrato(elegido)
    vigentes = [e for e in todas if not e.es_cancelada]
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "caratula": caratula.de(vigentes[-1]) if vigentes else None,
        "borrador": next((e for e in todas if e.es_borrador), None),
        # El historial del contrato, la más reciente primero: cada una con su fila de carátula.
        "historial": [(e, caratula.de(e).actual) for e in reversed(todas)],
        "prepara": pantallas.los_prepara(request.user, elegido.obra),
    }
    return render(request, "cobro/estimaciones.html", contexto)


@require_POST
def crear_borrador(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    try:
        nuevo = borradores.crear(request.user, elegido)
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect("cobro:estimaciones", elegido.pk)
    messages.success(request, f"Borrador de la {nuevo} creado.")
    return redirect("cobro:borrador", nuevo.pk)


def estimacion(request, pk):
    elegida = _estimacion(pk)
    obra = elegida.contrato.obra
    pantallas.exigir_que_lo_vea(request.user, obra)
    contenido = estimaciones.de(elegida)
    contrato = elegida.contrato
    la_caratula = caratula.de(elegida, contenido)
    contexto = {
        "obra": obra,
        "contrato": contrato,
        "estimacion": elegida,
        "contenido": contenido,
        "caratula": la_caratula,
        "anticipos": list(contrato.anticipos.all()),
        "convenios": list(contrato.convenios.all()),
        # Solo nombre y cargo: la imagen de firma no sale en ninguna pantalla (ADR 0007).
        "firmantes": [(papel.label, f.nombre, f.cargo) for papel, f in firmantes.de(contrato) if f],
        "croquis": [
            (c, [(p, pantallas.ver(p.archivo)) for p in c.concepto.planos.all()])
            for c in contenido.estimados
        ],
        "reporte": [(c, [pantallas.ver(f.clave) for f in c.fotos]) for c in contenido.estimados],
        "prepara": elegida.es_borrador and pantallas.los_prepara(request.user, obra),
        "cancela": emision.cancelable(elegida) and pantallas.los_prepara(request.user, obra),
    }
    return render(request, "cobro/estimacion.html", contexto)


def descargar_pdf(request, pk):
    """El PDF de borrador, generado en la petición, o el de una emitida o cancelada: el que se
    guardó al emitirla, byte a byte (pasa por la app, que es la que pregunta el permiso)."""
    elegida = _estimacion(pk)
    pantallas.exigir_que_lo_vea(request.user, elegida.contrato.obra)
    try:
        if elegida.es_borrador:
            with turno.de_uno_en_uno():  # las fotos y los planos pesan: `archivos.turno`
                datos = pdf.de_la_estimacion(elegida)
        else:
            datos = emision.pdf_guardado(elegida)
    except archivos.ArchivoRechazado as rechazo:
        messages.error(request, str(rechazo))
        return redirect("cobro:estimacion", elegida.pk)
    sufijo = {"borrador": "-borrador", "cancelada": "-cancelada"}.get(elegida.estado, "")
    nombre = f"estimacion-{elegida.numero}-{elegida.contrato.numero}{sufijo}.pdf"
    respuesta = HttpResponse(datos, content_type="application/pdf")
    respuesta["Content-Disposition"] = f'inline; filename="{nombre}"'
    return respuesta


@require_POST
def emitir(request, pk):
    elegida = _borrador(request, pk)
    try:
        with turno.de_uno_en_uno():  # arma el PDF; se pide antes de que emitir tome candados
            emitida = emision.emitir(request.user, elegida)
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect("cobro:borrador", elegida.pk)
    messages.success(request, f"{emitida} emitida: su PDF ya es el documento oficial.")
    return redirect("cobro:estimacion", emitida.pk)


def cancelar(request, pk):
    elegida = _estimacion(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegida.contrato.obra)
    if not elegida.es_emitida:
        raise Http404
    posterior = borradores.de(elegida.contrato)
    form = FormularioDeCancelacion(request.POST or None, borrador=posterior)
    if request.method == "POST" and form.is_valid():
        try:
            nuevo = emision.cancelar(
                request.user,
                elegida,
                form.cleaned_data["motivo"],
                borrar_borrador=form.cleaned_data.get("borrar_borrador", False),
            )
        except borradores.EstimacionRechazada as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(
                request,
                f"{elegida} cancelada. Este es su borrador con el mismo número, con lo que se "
                "le había capturado.",
            )
            return redirect("cobro:borrador", nuevo.pk)
    contexto = {
        "obra": elegida.contrato.obra,
        "contrato": elegida.contrato,
        "estimacion": elegida,
        "cancelable": emision.cancelable(elegida),
        "posterior": posterior,
        "form": form,
    }
    return render(request, "cobro/cancelar.html", contexto)


def borrador(request, pk):
    elegida = _borrador(request, pk)
    inicial = {"inicio": elegida.inicio, "fin": elegida.fin, "viviendas": elegida.viviendas}
    form = FormularioDePeriodo(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        try:
            borradores.cambiar(elegida, **form.cleaned_data)
        except borradores.EstimacionRechazada as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, "Periodo guardado.")
            return redirect("cobro:borrador", elegida.pk)
    contenido = estimaciones.de(elegida)
    contexto = {
        "obra": elegida.contrato.obra,
        "contrato": elegida.contrato,
        "estimacion": elegida,
        "contenido": contenido,
        "form": form,
        "liquido": caratula.de(elegida, contenido).actual.liquido,
        "pesado": _pesado(contenido),
        "peso_maximo": pdf.PESO_MAXIMO // archivos.MEGA,
    }
    return render(request, "cobro/borrador.html", contexto)


def _pesado(contenido) -> int | None:
    """Los MB que pesaría el PDF si pasa del máximo; None si no (o si el bucket no responde:
    el aviso no vale un error)."""
    try:
        peso = pdf.peso_estimado(contenido)
    except archivos.ArchivoRechazado:
        return None
    return -(-peso // archivos.MEGA) if peso > pdf.PESO_MAXIMO else None


@require_POST
def unidades(request, pk, concepto_pk):
    """Las casillas de las unidades de un concepto: las marcadas entran, las demás mostradas
    quedan excluidas (pasan a la siguiente)."""
    elegida = _borrador(request, pk)
    concepto = _concepto(elegida, concepto_pk)
    mostradas = {_unidad(clave) for clave in request.POST.getlist("mostrada")}
    marcadas = {_unidad(clave) for clave in request.POST.getlist("unidad")} & mostradas
    try:
        borradores.elegir_unidades(
            elegida, concepto, excluidas=mostradas - marcadas, incluidas=marcadas
        )
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Unidades de {concepto.clave} guardadas.")
    return redirect("cobro:borrador", elegida.pk)


def a_mano(request, pk, concepto_pk):
    elegida = _borrador(request, pk)
    concepto = _concepto(elegida, concepto_pk)
    error = ""
    if request.method == "POST":
        try:
            borradores.a_mano(
                elegida,
                concepto,
                volumen=_decimal(request.POST.get("volumen")),
                renglones=list(
                    zip(
                        map(enviados.texto, request.POST.getlist("donde")),
                        map(_decimal, request.POST.getlist("cantidad")),
                        strict=False,
                    )
                ),
            )
        except borradores.EstimacionRechazada as rechazo:
            error = str(rechazo)
        else:
            messages.success(request, f"Volumen de {concepto.clave} guardado.")
            return redirect("cobro:borrador", elegida.pk)
    contenido = estimaciones.de(elegida)
    (del_concepto,) = [c for c in contenido.conceptos if c.concepto.pk == concepto.pk]
    if request.method == "POST":
        volumen = request.POST.get("volumen", "")
        renglones = list(
            zip(request.POST.getlist("donde"), request.POST.getlist("cantidad"), strict=False)
        )
    else:
        volumen = del_concepto.a_mano.volumen.normalize() if del_concepto.a_mano else ""
        renglones = [(r.texto, r.cantidad.normalize()) for r in del_concepto.generador_a_mano]
    renglones += [("", "")] * RENGLONES_EN_BLANCO
    contexto = {
        "obra": elegida.contrato.obra,
        "contrato": elegida.contrato,
        "estimacion": elegida,
        "concepto": concepto,
        "del_concepto": del_concepto,
        "volumen": volumen,
        "renglones": renglones,
        "error": error,
    }
    return render(request, "cobro/a_mano.html", contexto)


def fotos(request, pk, concepto_pk):
    elegida = _borrador(request, pk)
    concepto = _concepto(elegida, concepto_pk)
    if request.method == "POST":
        marcadas = enviados.enteros(request.POST.getlist("foto"))
        try:
            borradores.elegir_fotos(elegida, concepto, marcadas)
        except borradores.EstimacionRechazada as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, f"Fotos de {concepto.clave} guardadas.")
        return redirect("cobro:fotos", elegida.pk, concepto.pk)
    contenido = estimaciones.de(elegida)
    (del_concepto,) = [c for c in contenido.conceptos if c.concepto.pk == concepto.pk]
    # Por clave: la propuesta de una foto compartida puede ser otra fila que la elegida.
    elegidas = {f.clave for f in del_concepto.fotos if f.de_avance_id}
    propuestas = estimaciones.fotos_propuestas(elegida, concepto, contenido)
    contexto = {
        "obra": elegida.contrato.obra,
        "contrato": elegida.contrato,
        "estimacion": elegida,
        "concepto": concepto,
        "del_concepto": del_concepto,
        "propuestas": [(f, pantallas.ver(f.clave), f.clave in elegidas) for f in propuestas],
        "subidas": [(f, pantallas.ver(f.clave)) for f in del_concepto.fotos if not f.de_avance_id],
        "paginas": _paginas(del_concepto.fotos),
        "maximo_de_fotos": borradores.FOTOS,
    }
    return render(request, "cobro/fotos.html", contexto)


@require_POST
def subida_de_foto(request, pk):
    """Para static/js/fotos-de-avance.js: la URL firmada para subir una foto del borrador. La
    ficha solo sirve para las estimaciones de este contrato."""
    elegida = _borrador(request, pk)
    return archivos.pantallas.subida(request, borradores.prefijo_de_fotos(elegida))


@require_POST
def subir_fotos(request, pk, concepto_pk):
    elegida = _borrador(request, pk)
    concepto = _concepto(elegida, concepto_pk)
    try:
        nuevas = borradores.subir_fotos(elegida, concepto, request.POST.getlist("foto"))
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(
            request, f"{len(nuevas)} foto{'' if len(nuevas) == 1 else 's'} de {concepto.clave}."
        )
    return redirect("cobro:fotos", elegida.pk, concepto.pk)


@require_POST
def quitar_foto(request, pk):
    foto = get_object_or_404(FotoDeLaEstimacion.objects.select_related("estimacion"), pk=pk)
    elegida = _borrador(request, foto.estimacion_id)
    try:
        borradores.quitar_foto(foto)
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, "La foto ya no sale en la estimación.")
    return redirect("cobro:fotos", elegida.pk, foto.concepto_id)


def caratula_del_borrador(request, pk):
    elegida = _borrador(request, pk)
    contenido = estimaciones.de(elegida)
    la_caratula = caratula.de(elegida, contenido)
    contexto = {
        "obra": elegida.contrato.obra,
        "contrato": elegida.contrato,
        "estimacion": elegida,
        "caratula": la_caratula,
        "amortizaciones": [
            (a, a.adelanto.anticipo.pk if a.adelanto.anticipo else APOYO)
            for a in la_caratula.actual.amortizaciones
        ],
        "form_de_renglon": FormularioDeRenglon(),
        "form_de_retencion": FormularioDeSobrescritura(
            auto_id="retencion_%s",
            initial={
                "monto": elegida.retencion_sobrescrita,
                "motivo": elegida.motivo_de_la_retencion,
            },
        ),
    }
    return render(request, "cobro/caratula_del_borrador.html", contexto)


@require_POST
def amortizacion(request, pk):
    elegida = _borrador(request, pk)
    adelanto = request.POST.get("adelanto", "")
    if adelanto == APOYO:
        anticipo = None
    elif (pk := enviados.entero(adelanto)) is not None:
        anticipo = get_object_or_404(Anticipo, pk=pk, contrato=elegida.contrato_id)
    else:
        raise Http404
    form = FormularioDeSobrescritura(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe un monto válido.")
    else:
        try:
            borradores.sobrescribir_amortizacion(elegida, anticipo, **form.cleaned_data)
        except borradores.EstimacionRechazada as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, "Amortización guardada.")
    return redirect("cobro:caratula", elegida.pk)


@require_POST
def retencion(request, pk):
    elegida = _borrador(request, pk)
    form = FormularioDeSobrescritura(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe un monto válido.")
    else:
        try:
            borradores.sobrescribir_retencion(elegida, **form.cleaned_data)
        except borradores.EstimacionRechazada as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, "Retención guardada.")
    return redirect("cobro:caratula", elegida.pk)


@require_POST
def renglones(request, pk):
    elegida = _borrador(request, pk)
    form = FormularioDeRenglon(request.POST)
    if not form.is_valid():
        messages.error(request, "Elige qué es y escribe la nota y un monto mayor que cero.")
    else:
        datos = form.cleaned_data
        try:
            nuevo = borradores.agregar_renglon(
                elegida, datos["tipo"], texto=datos["texto"], monto=datos["monto"]
            )
        except borradores.EstimacionRechazada as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, f"{nuevo.get_tipo_display()} agregada.")
    return redirect("cobro:caratula", elegida.pk)


@require_POST
def quitar_renglon(request, pk):
    renglon = get_object_or_404(RenglonDeLaCaratula, pk=pk)
    elegida = _borrador(request, renglon.estimacion_id)
    try:
        borradores.quitar_renglon(renglon)
    except borradores.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    return redirect("cobro:caratula", elegida.pk)


# Comunes.


def _estimacion(pk) -> EstimacionAlCliente:
    return get_object_or_404(
        EstimacionAlCliente.objects.select_related("contrato__obra", "contrato__empresa"), pk=pk
    )


def _borrador(request, pk) -> EstimacionAlCliente:
    """La estimación, si quien pide la prepara (403 si no) y sigue en borrador (404 si no)."""
    elegida = _estimacion(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegida.contrato.obra)
    if not elegida.es_borrador:
        raise Http404
    return elegida


def _concepto(estimacion: EstimacionAlCliente, pk) -> ConceptoDelContrato:
    return get_object_or_404(ConceptoDelContrato, pk=pk, contrato=estimacion.contrato_id)


def _unidad(clave: str) -> tuple[int, str, str]:
    """«lote|nivel|orientación» de una casilla."""
    lote, _, resto = enviados.texto(clave).partition("|")
    etiqueta, _, orientacion = resto.partition("|")
    if (pk := enviados.entero(lote)) is None:
        raise Http404
    return (pk, etiqueta, orientacion)


def _decimal(texto) -> Decimal | None:
    texto = sin_coma_de_miles(texto)
    if not texto:
        return None
    if (leido := enviados.decimal(texto, _VOLUMEN)) is None:
        raise borradores.EstimacionRechazada(f"«{texto}» no es una cantidad.")
    return leido


def _paginas(fotos) -> int:
    """Cuántas páginas del reporte fotográfico ocupan."""
    return -(-len(fotos) // pdf.FOTOS_POR_HOJA)
