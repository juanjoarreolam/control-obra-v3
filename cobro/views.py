"""Pantallas del contrato con el cliente.

Consulta quien tiene «ver estimaciones al cliente»; captura quien además tiene «preparar y emitir
estimaciones» (capturar es ver los montos: sin ver no entra). Nadie más ve montos del contrato
(ADR 0004). Los firmantes son del administrador (`cobro.views_firmantes`): aquí se ve quién
firma, nunca la imagen de su firma.

    contratos       -> los contratos de la obra con su monto vigente, y el alta
    contrato        -> la vista del contrato: datos, convenios, anticipos, apoyo, lotes, firmantes
                       y planos; con el aviso permanente si las viviendas no cuadran
    editar          -> los datos del contrato
    lotes           -> agregar lotes de la obra que no estén en ningún contrato
    convenio        -> capturar un convenio modificatorio
    anticipos, quitar_lote, quitar_anticipo, planos, reemplazar_plano -> solo POST
    subida_de_plano -> la URL firmada para subir un plano (PDF o PNG) directo al bucket
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos
from cobro import contratos, firmantes, pantallas
from cobro.forms import FormularioDeAnticipo, FormularioDeContrato, FormularioDeConvenio
from cobro.models import Anticipo, Contrato, PlanoDeConjunto
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto import ficha_del_lote
from presupuesto.models import Lote

_DATOS_DEL_CONTRATO = (
    "empresa",
    "inicio",
    "fin",
    "monto_original",
    "viviendas",
    "retencion",
    "apoyo_complementario",
    "fecha_del_apoyo",
)


def contratos_de_la_obra(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    prepara = pantallas.CONTRATOS.exigir(request.user, obra, envia=request.method == "POST")
    form = FormularioDeContrato(request.POST or None) if prepara else None
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            nuevo = contratos.dar_de_alta(
                request.user,
                obra,
                numero=datos["numero"],
                **{campo: datos[campo] for campo in _DATOS_DEL_CONTRATO},
            )
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"{nuevo} dado de alta.")
            return redirect("cobro:contrato", nuevo.pk)
    contexto = {
        "obra": obra,
        "filas": [(c, contratos.monto_vigente(c)) for c in contratos.de_la_obra(obra)],
        "form": form,
    }
    return render(request, "cobro/contratos.html", contexto)


def contrato(request, pk):
    elegido = pantallas.contrato(pk)
    prepara = pantallas.CONTRATOS.exigir(request.user, elegido.obra)
    lotes = contratos.lotes(elegido)
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "resumen": contratos.resumen(elegido),
        **_lotes_agrupados(request, elegido.obra, lotes),
        "lotes": lotes,
        # El presupuesto de los lotes se dice una vez, no en cada renglón.
        "presupuestos": list(dict.fromkeys(fila.presupuesto for fila in lotes)),
        # Solo nombre y cargo: la imagen de firma no sale de la pantalla del administrador.
        "firmantes": firmantes.de(elegido),
        "planos": _planos(elegido),
        "prepara": prepara,
        "form_de_anticipo": FormularioDeAnticipo(auto_id="anticipo_%s") if prepara else None,
        "administra_firmantes": puede(request.user, Accion.ADMINISTRAR_FIRMANTES),
    }
    return render(request, "cobro/contrato.html", contexto)


def editar(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    inicial = {"numero": elegido.numero} | {
        campo: getattr(elegido, campo) for campo in _DATOS_DEL_CONTRATO
    }
    form = FormularioDeContrato(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            contratos.cambiar(
                elegido,
                numero=datos["numero"],
                **{campo: datos[campo] for campo in _DATOS_DEL_CONTRATO},
            )
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"{elegido} guardado.")
            return redirect("cobro:contrato", elegido.pk)
    return render(
        request, "cobro/editar.html", {"obra": elegido.obra, "contrato": elegido, "form": form}
    )


def lotes(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    error = ""
    if request.method == "POST":
        pks = [p for p in request.POST.getlist("lote") if p.isdigit()]
        elegidos = list(Lote.objects.filter(pk__in=pks))
        if not elegidos:
            error = "Marca los lotes que cubre el contrato."
        else:
            try:
                contratos.agregar_lotes(elegido, elegidos)
            except contratos.ContratoRechazado as rechazo:
                error = str(rechazo)
            else:
                messages.success(
                    request,
                    f"{len(elegidos)} lote{'' if len(elegidos) == 1 else 's'} en el contrato.",
                )
                return redirect("cobro:contrato", elegido.pk)
    por_agregar = contratos.lotes_por_agregar(elegido)
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        **_lotes_agrupados(request, elegido.obra, por_agregar),
        "por_agregar": por_agregar,
        "error": error,
    }
    return render(request, "cobro/lotes.html", contexto)


def _lotes_agrupados(request, obra, filas) -> dict:
    """El «Agrupar por» de `_filtro_de_lotes.html` (solo el selector: estas pantallas no
    filtran) sobre `filas` (`FilaDeLote`): `filas`, todas, y `grupos`, por etapa o por manzana
    (None con «ninguno»: van planas)."""
    filtro = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    return {**filtro.contexto, "filas": filas, "grupos": filtro.grupos(filas)}


@require_POST
def quitar_lote(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    lote = get_object_or_404(Lote, pk=request.POST.get("lote") or 0)
    try:
        contratos.quitar_lote(elegido, lote)
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"«{lote}» ya no está en el contrato.")
    return redirect("cobro:contrato", elegido.pk)


@require_POST
def anticipos(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    form = FormularioDeAnticipo(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe el número, la fecha y el monto del anticipo.")
    else:
        try:
            contratos.agregar_anticipo(elegido, **form.cleaned_data)
        except contratos.ContratoRechazado as rechazo:
            messages.error(request, str(rechazo))
        else:
            messages.success(request, f"Anticipo {form.cleaned_data['numero']} agregado.")
    return redirect("cobro:contrato", elegido.pk)


@require_POST
def quitar_anticipo(request, pk):
    anticipo = get_object_or_404(Anticipo.objects.select_related("contrato__obra"), pk=pk)
    pantallas.exigir_que_lo_prepare(request.user, anticipo.contrato.obra)
    try:
        contratos.quitar_anticipo(anticipo)
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"{anticipo} quitado.")
    return redirect("cobro:contrato", anticipo.contrato_id)


def convenio(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    form = FormularioDeConvenio(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            nuevo = contratos.agregar_convenio(request.user, elegido, **form.cleaned_data)
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"{nuevo} agregado.")
            return redirect("cobro:contrato", elegido.pk)
    return render(
        request, "cobro/convenio.html", {"obra": elegido.obra, "contrato": elegido, "form": form}
    )


@require_POST
def subida_de_plano(request, pk):
    """Para static/js/adjunto.js: la URL firmada para subir un plano directo al bucket. La ficha
    solo sirve para los planos de este contrato."""
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    return subida(request, contratos.prefijo_de_planos(elegido), archivos.PLANOS)


@require_POST
def planos(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_prepare(request.user, elegido.obra)
    try:
        nuevo = contratos.subir_plano(
            request.user,
            elegido,
            nombre=request.POST.get("nombre", ""),
            ficha=request.POST.get("plano", ""),
        )
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Plano «{nuevo}» subido.")
    return redirect("cobro:contrato", elegido.pk)


@require_POST
def reemplazar_plano(request, pk):
    plano = get_object_or_404(PlanoDeConjunto.objects.select_related("contrato__obra"), pk=pk)
    pantallas.exigir_que_lo_prepare(request.user, plano.contrato.obra)
    try:
        contratos.reemplazar_plano(request.user, plano, ficha=request.POST.get("plano", ""))
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Plano «{plano}» reemplazado.")
    return redirect("cobro:contrato", plano.contrato_id)


def subida(request, prefijo: str, formato: archivos.Formato, *, con_vista: bool = False):
    """La URL firmada para subir un archivo de `formato` bajo `prefijo` (JSON). Si el bucket
    falla, 503 con el mensaje."""
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
    try:
        hecha = archivos.subida(prefijo, request.POST.get("tipo", ""), tamano, formato=formato)
        vista = archivos.url(hecha.clave) if con_vista else ""
    except archivos.ArchivoRechazado as error:
        estado = 503 if isinstance(error, archivos.AlmacenamientoNoDisponible) else 400
        return JsonResponse({"error": str(error)}, status=estado)
    return JsonResponse(
        {"url": hecha.url, "cabeceras": hecha.cabeceras, "ficha": hecha.ficha, "ver": vista}
    )


def _planos(contrato: Contrato) -> list[tuple[PlanoDeConjunto, str]]:
    """Cada plano con su URL para verlo, o vacía si el bucket no responde."""
    return [(plano, pantallas.ver(plano.archivo)) for plano in contrato.planos.all()]
