"""Pantallas de las estimaciones de subcontrato (#227), internas y mobile-first.

Las ve quien tiene «ver contratos con contratistas» y «ver costos» (una estimación es toda
montos; `pantallas.ve_la_estimacion` es el único punto que decide quién ve una enviada). Captura
y envía el borrador quien además tiene «editar». Autoriza o rechaza quien tiene «autorizar»,
salvo la que llenó o envió (dirección sí) (ADR 0002 y 0004). El formulario de autorizar lleva la
huella de lo que la página muestra (`estimaciones.huella`): si la estimación cambió desde que se
abrió, no se autoriza. Rechazar no la lleva.

    estimaciones  -> las del contrato, la más nueva primero, y la liga a su borrador
    borrador      -> renglones por lote (sin lotes, por etiqueta) con sus subtotales, carátula,
                     periodo, deducciones y sobrescrituras; enviar
    estimacion    -> una enviada como pantalla imprimible (carátula y renglones), con autorizar
                     y rechazar para quien le toca y, autorizada, sus pagos
    periodo, amortizacion, retencion, deducciones, quitar_deduccion, devoluciones,
    quitar_devolucion, enviar, autorizar, rechazar      -> solo POST
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from avance.acceso import AVANCE
from cuentas import enviados
from subcontratos import estimaciones, pagos, pantallas, vista_de_la_estimacion
from subcontratos.forms import (
    NEGATIVO,
    FormularioDeDeduccion,
    FormularioDeDevolucion,
    FormularioDePeriodo,
    FormularioDeSobrescritura,
)
from subcontratos.models import (
    DeduccionDeLaEstimacion,
    DevolucionDeRetencion,
    EstadoDeContrato,
    EstadoDeEstimacion,
)


def lista(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_vea(request.user, elegido.obra)
    pantallas.exigir_que_vea_las_estimaciones(request.user, elegido)
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "estimaciones": estimaciones.del_contrato(elegido),
        "prepara": pantallas.edita(request.user, elegido.obra)
        and elegido.estado == EstadoDeContrato.AUTORIZADO,
    }
    return render(request, "subcontratos/estimaciones.html", contexto)


def borrador(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    try:
        contenido = estimaciones.borrador(elegido)
    except estimaciones.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect("subcontratos:estimaciones", elegido.pk)
    estimacion = contenido.estimacion
    fila = contenido.caratula.actual
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "contenido": contenido,
        "agrupada": _agrupada(request, elegido, contenido),
        "estimacion": estimacion,
        "falta_el_anticipo": pantallas.falta_el_anticipo_original(elegido, con_montos=True),
        "form_de_periodo": FormularioDePeriodo(
            initial={"inicio": contenido.inicio, "fin": contenido.fin}, auto_id="periodo_%s"
        ),
        "form_de_deduccion": FormularioDeDeduccion(auto_id="deduccion_%s"),
        "form_de_amortizacion": FormularioDeSobrescritura(
            initial={
                "monto": fila.amortizacion.sobrescrita,
                "motivo": fila.amortizacion.motivo,
            },
            auto_id="amortizacion_%s",
        ),
        "formularios_de_retencion": _formularios_de_retencion(fila),
        "form_de_devolucion": _form_de_devolucion(elegido, contenido.caratula),
    }
    return render(request, "subcontratos/borrador.html", contexto)


@require_POST
def periodo(request, pk):
    elegido = _del_borrador(request, pk)
    form = FormularioDePeriodo(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe el inicio y el fin del periodo.")
    else:
        _capturar(
            request,
            lambda: estimaciones.cambiar_periodo(request.user, elegido, **form.cleaned_data),
            "Periodo guardado.",
        )
    return redirect("subcontratos:borrador", elegido.pk)


@require_POST
def amortizacion(request, pk):
    elegido = _del_borrador(request, pk)
    form = FormularioDeSobrescritura(request.POST)
    if not form.is_valid():
        messages.error(request, _por_que_no(form, "La amortización es un monto de cero o más."))
    else:
        _capturar(
            request,
            lambda: estimaciones.sobrescribir_amortizacion(
                request.user, elegido, **form.cleaned_data
            ),
            "Amortización guardada.",
        )
    return redirect("subcontratos:borrador", elegido.pk)


def _formularios_de_retencion(fila) -> list[tuple]:
    """La sobrescritura de cada retención del contrato, con lo que ya lleva el borrador: pares
    (`caratula.RetencionDeLaFila`, formulario), en el orden de las del contrato."""
    return [
        (
            retenida,
            FormularioDeSobrescritura(
                initial={"monto": retenida.sobrescrita, "motivo": retenida.motivo},
                auto_id=f"retencion_{retenida.retencion.pk}_%s",
            ),
        )
        for retenida in fila.retenciones
    ]


@require_POST
def retencion(request, pk):
    """La sobrescritura de la retención del contrato que dice `retencion` (su pk); la de otro
    contrato la rechaza el dominio."""
    elegido = _del_borrador(request, pk)
    form = FormularioDeSobrescritura(request.POST)
    if not form.is_valid():
        messages.error(request, _por_que_no(form, estimaciones.RETENCION_DE_CERO_O_MAS))
        return redirect("subcontratos:borrador", elegido.pk)
    try:
        suya = estimaciones.sobrescribir_retencion(
            request.user,
            elegido,
            enviados.entero(request.POST.get("retencion")),
            **form.cleaned_data,
        )
    except estimaciones.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Se guardó «{suya.nombre}».")
    return redirect("subcontratos:borrador", elegido.pk)


def _por_que_no(form: FormularioDeSobrescritura, negativo: str) -> str:
    """Por qué no se guarda la sobrescritura: `negativo` si el monto es menor que cero; si no,
    cada error con el nombre de su campo («Monto: Introduzca un número.»)."""
    if form.has_error("monto", NEGATIVO):
        return negativo
    return " ".join(
        f"{form[campo].label}: {error}"
        for campo, errores in form.errors.items()
        for error in errores
    )


@require_POST
def deducciones(request, pk):
    elegido = _del_borrador(request, pk)
    form = FormularioDeDeduccion(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe qué se deduce y un monto mayor que cero.")
    else:
        _capturar(
            request,
            lambda: estimaciones.agregar_deduccion(request.user, elegido, **form.cleaned_data),
            "Deducción agregada.",
        )
    return redirect("subcontratos:borrador", elegido.pk)


@require_POST
def quitar_deduccion(request, pk):
    deduccion = get_object_or_404(
        DeduccionDeLaEstimacion.objects.select_related("estimacion__contrato__obra"), pk=pk
    )
    elegido = deduccion.estimacion.contrato
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    _capturar(
        request,
        lambda: estimaciones.quitar_deduccion(request.user, deduccion),
        "Deducción quitada.",
    )
    return redirect("subcontratos:borrador", elegido.pk)


def _form_de_devolucion(contrato, hoja) -> FormularioDeDevolucion | None:
    """La devolución de una de sus retenciones, cada una con lo que tiene por devolver y si se le
    devolvió de más (`caratula.Caratula.para_devolver`); None si el contrato no lleva
    retenciones."""
    if not hoja.retenciones:
        return None
    return FormularioDeDevolucion(
        contrato=contrato,
        saldos={s.retencion.pk: s for s in hoja.para_devolver},
        auto_id="devolucion_%s",
    )


@require_POST
def devoluciones(request, pk):
    elegido = _del_borrador(request, pk)
    form = FormularioDeDevolucion(request.POST, contrato=elegido)
    if not form.is_valid():
        messages.error(request, "Elige la retención y escribe un monto mayor que cero.")
    else:
        datos = form.cleaned_data
        _capturar(
            request,
            lambda: estimaciones.agregar_devolucion(
                request.user, elegido, datos["retencion"], monto=datos["monto"]
            ),
            "Devolución agregada.",
        )
    return redirect("subcontratos:borrador", elegido.pk)


@require_POST
def quitar_devolucion(request, pk):
    devolucion = get_object_or_404(
        DevolucionDeRetencion.objects.select_related("estimacion__contrato__obra"), pk=pk
    )
    elegido = devolucion.estimacion.contrato
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    _capturar(
        request,
        lambda: estimaciones.quitar_devolucion(request.user, devolucion),
        "Devolución quitada.",
    )
    return redirect("subcontratos:borrador", elegido.pk)


@require_POST
def enviar(request, pk):
    elegido = _del_borrador(request, pk)
    try:
        enviada = estimaciones.enviar(request.user, elegido)
    except estimaciones.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect("subcontratos:borrador", elegido.pk)
    messages.success(request, f"{enviada} enviada a autorización.")
    return redirect("subcontratos:estimacion", enviada.pk)


def estimacion(request, pk):
    elegida = pantallas.estimacion(pk)
    contrato = elegida.contrato
    if elegida.es_borrador:
        pantallas.exigir_que_lo_edite(request.user, contrato.obra)
        return redirect("subcontratos:borrador", contrato.pk)
    pantallas.exigir_que_vea_la_estimacion(request.user, elegida)
    autorizada = elegida.estado == EstadoDeEstimacion.AUTORIZADA
    saldo = pagos.saldo_por_pagar(contrato, elegida) if autorizada else None
    registra = pantallas.PAGOS_DEL_CONTRATO.edita(request.user, contrato.obra)
    contexto = {
        "obra": contrato.obra,
        "contrato": contrato,
        "estimacion": elegida,
        "contenido": (contenido := estimaciones.de(elegida)),
        "agrupada": _agrupada(request, contrato, contenido),
        "autoriza": (autoriza := estimaciones.autorizable(request.user, elegida)),
        "huella": estimaciones.huella(contenido) if autoriza else "",
        # Tiene el permiso, pero la llenó o la envió: la pantalla le dice por qué no.
        "es_su_autor": estimaciones.no_autoriza_por_autor(request.user, elegida),
        # Quien ve la estimación ve sus montos: sus pagos, con monto.
        "pagos": pagos.de_la_estimacion(elegida) if autorizada else None,
        "saldo": saldo,
        # Pagada, ya no se registra otro pago.
        "para_registrar": pagos.para_registrar(contrato, elegida) if registra and saldo else None,
        # Quien ve la estimación ve costos. Autorizada ya no cambia: no avisa.
        "falta_el_anticipo": (
            "" if autorizada else pantallas.falta_el_anticipo_original(contrato, con_montos=True)
        ),
    }
    return render(request, "subcontratos/estimacion.html", contexto)


@require_POST
def autorizar(request, pk):
    elegida = _para_autorizar(request, pk)
    # Sin huella (una página abierta antes de que la llevara) va vacía: se rechaza.
    vista = enviados.texto(request.POST.get("huella"))
    _capturar(
        request,
        lambda: estimaciones.autorizar(request.user, elegida, huella_vista=vista),
        f"{elegida} autorizada.",
    )
    return redirect("subcontratos:estimacion", elegida.pk)


@require_POST
def rechazar(request, pk):
    elegida = _para_autorizar(request, pk)
    motivo = enviados.texto(request.POST.get("motivo"))
    try:
        estimaciones.rechazar(request.user, elegida, motivo)
    except estimaciones.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect("subcontratos:estimacion", elegida.pk)
    messages.success(request, f"{elegida} rechazada: vuelve a borrador.")
    return redirect("subcontratos:estimaciones", elegida.contrato_id)


def _agrupada(request, contrato, contenido):
    """Los renglones agrupados; los subtotales y el total, a quien ve costos, y la liga de cada
    uno a su avance, a quien lo abre."""
    return vista_de_la_estimacion.agrupada(
        contenido,
        con_montos=pantallas.ve_montos(request.user, contrato.obra),
        liga_al_avance=AVANCE.abre(request.user, contrato.obra),
    )


def _del_borrador(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    return elegido


def _para_autorizar(request, pk):
    elegida = pantallas.estimacion(pk)
    pantallas.exigir_que_vea_la_estimacion(request.user, elegida)
    if elegida.es_borrador:  # aún se captura: no hay nada que autorizar
        raise PermissionDenied
    if not estimaciones.le_toca_autorizar(request.user, elegida):
        raise PermissionDenied
    return elegida


def _capturar(request, operacion, hecho: str) -> None:
    try:
        operacion()
    except estimaciones.EstimacionRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, hecho)
