"""Las pantallas de Pagos, de General. Las abre quien abre Pagos en alguna obra
(`acceso.PAGOS`); 403 si en ninguna, o si envía algo. Las cuatro llevan los filtros
`?empresa=<pk>&obra=<pk>`: vacío es todas, `empresa=sin` es «Sin empresa» (`filtro.SIN_EMPRESA`);
uno que no existe da 404, y una obra que no ve no trae nada.

    lo_por_pagar -> lo por pagar de sus obras (`pagos.lo_por_pagar`); cada renglón liga a
                    registrar su pago (`Renglon.para_registrar`) en las obras donde el usuario
                    registra pagos (`acceso.REGISTRA`)
    lo_retenido  -> lo retenido a los contratistas de sus obras (`pagos.lo_retenido`); el folio
                    de cada contrato liga a él donde el usuario ve los contratos
    reporte      -> el reporte de pagos (`pagos.reporte`) de la semana o la quincena que pide
                    `?periodo=semana|quincena&dia=AAAA-MM-DD` (vacíos: la semana de hoy; otro
                    periodo o algo que no es fecha, 404), con los mismos filtros, y la liga a su
                    Excel
    reporte_excel -> el mismo, en Excel (`pagos.excel`), como descarga con su periodo en el nombre

Y la de las fechas de un documento de lo por pagar, a la que liga su renglón:

    fechas -> su vencimiento y su programada, con quién puso cada una y cuándo, y, a quien tiene
              «Registrar pagos» en su obra, cómo moverlas (`pagos.fechas`); la abre quien abre
              Pagos en la obra del documento (`acceso.FECHAS`): 403 si no, o si envía sin
              poder moverlas; 404 si el documento no es de lo por pagar
"""

import datetime

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from compras.models import (
    Comprobante,
    Empresa,
    EstadoDePedido,
    Pedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import enviados
from cuentas.fechas import fecha as escrita
from obras.models import Obra
from pagos import acceso, excel, filtro
from pagos import fechas as de_las_fechas
from pagos import lo_por_pagar as consulta
from pagos import lo_retenido as de_lo_retenido
from pagos import reporte as del_reporte
from pagos.forms import FormularioDeFecha
from presupuesto.hoja_de_excel import descarga
from subcontratos import pantallas as de_subcontratos
from subcontratos.models import (
    AnticipoDelContrato,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

# Los documentos de lo por pagar, como los nombra la dirección de sus fechas.
_DOCUMENTOS = {
    "factura": lambda: Comprobante.objects.filter(
        tipo=TipoDeComprobante.FACTURA, situacion=SituacionDeLaFactura.LIGADA
    ).select_related("pedido__obra", "pedido__empresa", "pedido__proveedor"),
    "por-facturar": lambda: Pedido.objects.filter(
        numero__isnull=False, estado__in=[EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO]
    ).select_related("obra", "empresa", "proveedor"),
    "estimacion": lambda: EstimacionDeSubcontrato.objects.filter(
        estado=EstadoDeEstimacion.AUTORIZADA
    ).select_related("contrato__obra", "contrato__contratista"),
    "anticipo": lambda: AnticipoDelContrato.objects.filter(
        contrato__estado=EstadoDeContrato.AUTORIZADO
    ).select_related("contrato__obra", "contrato__contratista"),
}


def lo_por_pagar(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    return render(
        request,
        "pagos/lo_por_pagar.html",
        {
            "lectura": consulta.de(request.user, empresa=empresa, obra=obra),
            "registra_en": set(acceso.REGISTRA.obras(request.user).values_list("pk", flat=True)),
            **_opciones(request, empresa, obra),
        },
    )


def lo_retenido(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    ven_contratos = de_subcontratos.CONTRATOS.obras_donde_abre(request.user)
    return render(
        request,
        "pagos/lo_retenido.html",
        {
            "retenido": de_lo_retenido.de(request.user, empresa=empresa, obra=obra),
            "con_contratos": set(ven_contratos.values_list("pk", flat=True)),
            **_opciones(request, empresa, obra),
        },
    )


def reporte(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    tipo, dia = _periodo(request)
    liga_al_excel = reverse("pagos:reporte_excel")
    if request.GET:
        liga_al_excel += f"?{request.GET.urlencode()}"
    return render(
        request,
        "pagos/reporte.html",
        {
            "reporte": del_reporte.de(request.user, tipo, dia, empresa=empresa, obra=obra),
            "tipos_de_periodo": list(del_reporte.Tipo),
            "tipo_elegido": tipo,
            "dia_elegido": dia,
            "liga_al_excel": liga_al_excel,
            **_opciones(request, empresa, obra),
        },
    )


def reporte_excel(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    tipo, dia = _periodo(request)
    lectura = del_reporte.de(request.user, tipo, dia, empresa=empresa, obra=obra)
    nombre = f"reporte-de-pagos-{tipo}-{lectura.periodo.inicio.isoformat()}.xlsx"
    return descarga(excel.del_reporte(lectura, empresa=empresa, obra=obra), nombre)


def fechas(request, tipo: str, pk: int):
    if tipo not in _DOCUMENTOS:
        raise Http404
    documento = get_object_or_404(_DOCUMENTOS[tipo](), pk=pk)
    obra = de_las_fechas.obra(documento)
    mueve = acceso.FECHAS.exigir(request.user, obra, envia=request.method == "POST")
    if request.method == "POST":
        return _mover(request, documento)
    ques = [FormularioDeFecha.PROGRAMADA]
    if tipo != "por-facturar":
        ques.insert(0, FormularioDeFecha.VENCIMIENTO)
    las_fechas = de_las_fechas.de(documento)
    actuales = {
        FormularioDeFecha.VENCIMIENTO: las_fechas.vence,
        FormularioDeFecha.PROGRAMADA: las_fechas.programada,
    }
    return render(
        request,
        "pagos/fechas.html",
        {
            "tipo": tipo,
            "documento": documento,
            # No va como `obra`: la pantalla es de General, como lo por pagar, y el menú no
            # cambia de obra.
            "obra_del_documento": obra,
            "pagos_de_la_obra": acceso.de_la_obra(obra),
            "fechas": las_fechas,
            "formularios": {
                que: FormularioDeFecha(que=que, initial={"fecha": actuales[que]}) for que in ques
            }
            if mueve
            else {},
        },
    )


def _mover(request, documento):
    """Mueve la fecha que pide el formulario y regresa a la pantalla de sus fechas, con lo que
    pasó: el rechazo de `pagos.fechas`, si lo hubo."""
    form = FormularioDeFecha(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe la fecha, con día, mes y año.")
        return redirect(request.path)
    que, fecha = form.cleaned_data["que"], form.cleaned_data["fecha"]
    if que == FormularioDeFecha.VENCIMIENTO:
        mover, cual = de_las_fechas.mover_vencimiento, "Fecha de vencimiento movida"
    else:
        mover, cual = de_las_fechas.mover_programada, "Fecha programada movida"
    try:
        mover(request.user, documento, fecha)
    except de_las_fechas.FechaRechazada as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{cual} al {escrita(fecha)}.")
    return redirect(request.path)


def _filtros(request) -> tuple:
    """La empresa (o «Sin empresa») y la obra que pide la dirección; None las que no pide."""
    if request.GET.get("empresa") == filtro.SIN_EMPRESA.pk:
        empresa = filtro.SIN_EMPRESA
    else:
        empresa = _elegido(request, "empresa", Empresa)
    return empresa, _elegido(request, "obra", Obra)


def _periodo(request) -> tuple[del_reporte.Tipo, datetime.date]:
    """El tipo de periodo y el día que pide la dirección: sin ellos, la semana y hoy."""
    tipo = request.GET.get("periodo") or del_reporte.SEMANA
    if tipo not in list(del_reporte.Tipo):
        raise Http404
    dia = request.GET.get("dia")
    if not dia:
        return del_reporte.Tipo(tipo), timezone.localdate()
    try:
        return del_reporte.Tipo(tipo), datetime.date.fromisoformat(dia)
    except ValueError:
        raise Http404 from None


def _opciones(request, empresa, obra) -> dict:
    """Lo que pintan los filtros: lo que ofrecen y lo elegido."""
    return {
        "empresas": consulta.empresas(request.user),
        "obras": consulta.obras(request.user),
        "empresa_elegida": empresa,
        "obra_elegida": obra,
    }


def _elegido(request, nombre: str, modelo):
    """El registro de `modelo` que pide `?<nombre>=<pk>`; None si no pide ninguno, y 404 si el
    pk no se lee o no existe."""
    pedido = request.GET.get(nombre, "")
    if not pedido:
        return None
    elegido = enviados.elegido(modelo.objects, pedido)
    if elegido is None:
        raise Http404
    return elegido
