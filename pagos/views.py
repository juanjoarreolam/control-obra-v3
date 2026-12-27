"""Las pantallas de Pagos, de General. Las abre quien abre Pagos en alguna obra
(`acceso.PAGOS`); 403 si en ninguna, o si envía algo. Las cuatro llevan los filtros
`?empresa=<pk>&obra=<pk>`: vacío es todas, `empresa=sin` es «Sin empresa» (`filtro.SIN_EMPRESA`).
Una obra que el filtro no le ofrece da 404, igual que una que no existe. Una empresa que no le
ofrece (dejó de tener algo, es de otra obra o no existe: se contesta igual) lleva a la misma
pantalla sin ese filtro, con el mensaje `SIN_NADA`; el Excel, que no se baja con un filtro distinto
del pedido, a la pantalla del reporte.

    lo_por_pagar -> lo por pagar de sus obras (`pagos.lo_por_pagar`); cada renglón liga a
                    registrar su pago (`Renglon.para_registrar`: el de un pedido, «Registrar
                    pago» con su documento marcado) en las obras donde el usuario registra pagos
                    (`acceso.REGISTRA`)
    lo_retenido  -> lo retenido a los contratistas de sus obras (`pagos.lo_retenido`); el folio
                    de cada contrato liga a él donde el usuario ve los contratos
    reporte      -> el reporte de pagos (`pagos.reporte`) de la semana o la quincena que pide
                    `?periodo=semana|quincena&dia=AAAA-MM-DD` (vacíos: la semana de hoy; otro
                    periodo o algo que no es fecha, 404), con los mismos filtros, y la liga a su
                    Excel
    reporte_excel -> el mismo, en Excel (`pagos.excel`), como descarga con su periodo en el nombre

Y los gastos indirectos, a los que liga lo por pagar:

    gastos_indirectos -> los gastos indirectos de sus obras (`pagos.gastos_indirectos`), con el
                         filtro de obra y sin el de empresa (un gasto no tiene); a quien registra
                         pagos en alguna, el formulario para capturar uno en ellas, y en cada
                         gasto de ellas, la liga a corregirlo y el botón para quitarlo. Un envío a
                         una obra donde no registra pagos responde 403 (`acceso.GASTOS_INDIRECTOS`)
    gasto_indirecto   -> un gasto, con quién y cuándo lo capturó o lo corrigió por última vez; a
                         quien registra pagos en su obra, el formulario para corregirlo (también
                         su obra, entre las obras donde registra pagos) y el botón para quitarlo.
                         403 si no abre Pagos en su obra, o si envía sin registrar pagos ahí o en
                         la obra a la que lo pasa
    quitar_gasto_indirecto -> lo quita (solo por POST), con la misma regla

Capturar, corregir y quitar regresan a la lista con la obra del gasto elegida (la nueva, si se
pasó), y dicen lo que pasó: el rechazo de `pagos.gastos_indirectos`, si lo hubo, va en el
formulario.

La captura se registra una sola vez (ADR 0032): su formulario lleva el token del registro común
(`cuentas.doble_envio`) y es la captura en la obra que envía (`gastos_indirectos.formulario`). Su
segundo envío lleva a la lista de esa obra con el mensaje (`gastos_indirectos.OTRO_GASTO`), sin
validar nada más; el token reenviado con otra obra caducó. Corregir fija un valor y no lo lleva.

Y la de registrar un pago a un proveedor:

    registrar_pago -> lo que la empresa de la dirección le debe a su proveedor, de las obras donde
                      el usuario registra pagos (`pagos.registrar_pago`), con el formulario de la
                      transferencia: los documentos que nombra la dirección (`?documento=`) llegan
                      marcados, si algo de ellos se puede pagar ya, y, a quien ve costos, con eso
                      propuesto. La abre quien registra pagos en alguna obra, vea costos o no
                      (`acceso.REGISTRAR_PAGO`): 403 si en ninguna, también al enviar; 404 si la
                      empresa o el proveedor no existen. Enviado, registra la transferencia
                      (`compras.pagos.registrar_transferencia`) y lleva a lo por pagar (a quien no
                      abre Pagos, a la misma pantalla) con la referencia, el monto y cuántos
                      renglones aplicó; un rechazo va junto al renglón de su documento, o arriba si
                      ya no está en la lista. La empresa y la obra con que se filtró lo por pagar
                      llegan en la liga de su renglón, y con ellas regresan la miga y el registro

El registro de un pago se registra una sola vez (ADR 0032): su formulario lleva el token del
registro común y es el de esa empresa a ese proveedor (`compras.pagos.formulario_de_registrar`).
Su segundo envío no registra otro pago y lleva a donde lleva un registro, con el mensaje
(`compras.pagos.OTRO_PAGO`).

Y la de las fechas de un documento de lo por pagar, a la que liga su renglón:

    fechas -> su vencimiento y su programada, con quién puso cada una y cuándo, y, a quien tiene
              «Registrar pagos» en su obra, cómo moverlas (`pagos.fechas`); la abre quien abre
              Pagos en la obra del documento (`acceso.FECHAS`): 403 si no, o si envía sin
              poder moverlas; 404 si el documento no es de lo por pagar
"""

import datetime
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from compras import pagos as de_compras_pagos
from compras.models import (
    Comprobante,
    Empresa,
    EstadoDePedido,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
    Transferencia,
)
from cuentas import doble_envio, enviados
from cuentas.fechas import fecha as escrita
from cuentas.lo_mostrado import Cambiaron
from cuentas.pesos import pesos
from obras.models import Obra
from pagos import acceso, excel, filtro
from pagos import fechas as de_las_fechas
from pagos import gastos_indirectos as de_los_gastos
from pagos import lo_por_pagar as consulta
from pagos import lo_retenido as de_lo_retenido
from pagos import registrar_pago as de_registrar
from pagos import reporte as del_reporte
from pagos.forms import (
    FormularioDeCapturaDeGasto,
    FormularioDeCorreccionDeGasto,
    FormularioDeFecha,
    FormularioDePago,
)
from pagos.models import GastoIndirecto
from presupuesto.hoja_de_excel import descarga
from subcontratos import pantallas as de_subcontratos
from subcontratos.models import (
    AnticipoDelContrato,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)

SIN_NADA = "Esa empresa no tiene nada por pagar, pagado ni retenido en tus obras."
_NO_SE_OFRECE = object()  # la empresa que pide la dirección y el filtro no le ofrece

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
    if empresa is _NO_SE_OFRECE:
        return _sin_esa_empresa(request, "pagos:lo_por_pagar")
    return render(
        request,
        "pagos/lo_por_pagar.html",
        {
            "lectura": consulta.de(request.user, empresa=empresa, obra=obra),
            "registra_en": set(acceso.REGISTRA.obras(request.user).values_list("pk", flat=True)),
            "filtro": urlencode(_como_se_piden(empresa, obra)),
            **_opciones(request, empresa, obra),
        },
    )


def lo_retenido(request):
    acceso.PAGOS.exigir_en_alguna(request.user, envia=request.method == "POST")
    empresa, obra = _filtros(request)
    if empresa is _NO_SE_OFRECE:
        return _sin_esa_empresa(request, "pagos:lo_retenido")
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
    if empresa is _NO_SE_OFRECE:
        return _sin_esa_empresa(request, "pagos:reporte")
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
    if empresa is _NO_SE_OFRECE:
        return _sin_esa_empresa(request, "pagos:reporte")
    lectura = del_reporte.de(request.user, tipo, dia, empresa=empresa, obra=obra)
    nombre = f"reporte-de-pagos-{tipo}-{lectura.periodo.inicio.isoformat()}.xlsx"
    return descarga(excel.del_reporte(lectura, empresa=empresa, obra=obra), nombre)


def gastos_indirectos(request):
    """Al llegar una captura, después del permiso (la obra que envía, donde registra pagos) y
    antes de validar nada más, pregunta si su formulario ya se envió; si sí, lo dice y lleva a la
    lista de esa obra. Sin una obra que se lea no pregunta: el formulario la rechaza. Antes de
    pintar un rechazo vuelve a preguntar: el primer envío pudo terminar mientras tanto, y un
    rechazo nunca le gana al mensaje."""
    envia = request.method == "POST"
    registra = acceso.GASTOS_INDIRECTOS.exigir_en_alguna(request.user, envia=envia)
    obra = _elegido(request, "obra", consulta.obras(request.user))
    enviada = _obra_enviada_con_permiso(request) if envia else None
    respuesta = _preguntar(request, enviada)
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _ya_capturado(request, enviada)
    donde = _donde_registra(request.user)
    registra_en = set(donde.values_list("pk", flat=True))
    form = None
    if registra:
        form = FormularioDeCapturaDeGasto(
            request.POST if envia else None,
            obras=donde,
            initial={"obra": obra} if obra is not None and obra.pk in registra_en else None,
        )
    if envia:
        try:
            capturado = _capturar(request, form, respuesta)
        except doble_envio.YaSeEnvio:
            return _ya_capturado(request, enviada)
        if capturado is not None:
            return redirect(_lista(capturado.obra))
        # No capturó: antes del rechazo, otra vez la pregunta.
        if isinstance(_preguntar(request, enviada), doble_envio.YaSeEnvio):
            return _ya_capturado(request, enviada)
    return render(
        request,
        "pagos/gastos_indirectos.html",
        {
            "gastos": de_los_gastos.de(request.user, obra),
            "registra_en": registra_en,
            "form": form,
            "obras": consulta.obras(request.user),
            "obra_elegida": obra,
        },
    )


def gasto_indirecto(request, pk: int):
    gasto = get_object_or_404(GastoIndirecto.objects.select_related("obra", "capturado_por"), pk=pk)
    envia = request.method == "POST"
    corrige = acceso.GASTOS_INDIRECTOS.exigir(request.user, gasto.obra, envia=envia)
    form = None
    if corrige:
        form = FormularioDeCorreccionDeGasto(
            request.POST if envia else None,
            obras=_donde_registra(request.user),
            initial={
                "obra": gasto.obra,
                "concepto": gasto.concepto,
                "fecha": gasto.fecha,
                "monto": gasto.monto,
            },
        )
    if envia and (corregido := _corregir(request, form, gasto)) is not None:
        return redirect(_lista(corregido.obra))
    return render(
        request,
        "pagos/gasto_indirecto.html",
        {"gasto": gasto, "form": form, "lista": _lista(gasto.obra)},
    )


@require_POST
def quitar_gasto_indirecto(request, pk: int):
    gasto = get_object_or_404(GastoIndirecto.objects.select_related("obra"), pk=pk)
    acceso.GASTOS_INDIRECTOS.exigir(request.user, gasto.obra, envia=True)
    try:
        de_los_gastos.quitar(request.user, gasto)
    except de_los_gastos.GastoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Gasto indirecto «{gasto.concepto}» quitado.")
    return redirect(_lista(gasto.obra))


def _capturar(request, form, respuesta) -> GastoIndirecto | None:
    """Captura el gasto que envía el formulario: el capturado, o None si el token es de otro
    formulario (`respuesta`, lo que contestó la pregunta), o si el formulario o el dominio lo
    rechazan (y entonces el formulario dice por qué). `doble_envio.YaSeEnvio` si otro envío del
    mismo formulario terminó mientras tanto."""
    if isinstance(respuesta, doble_envio.Caduco):
        form.add_error(None, str(respuesta))
        return None
    if not form.is_valid():
        return None
    datos = form.cleaned_data
    try:
        gasto = de_los_gastos.capturar(
            request.user,
            datos["obra"],
            datos["concepto"],
            datos["fecha"],
            datos["monto"],
            token=datos["token"],
        )
    except doble_envio.Caduco as caduco:
        form.add_error(None, str(caduco))
        return None
    except de_los_gastos.GastoRechazado as rechazo:
        _rechazado(form, rechazo)
        return None
    messages.success(request, f"Gasto indirecto «{gasto.concepto}» capturado en {gasto.obra}.")
    return gasto


def _corregir(request, form, gasto: GastoIndirecto) -> GastoIndirecto | None:
    """Corrige `gasto` con lo que envía el formulario: el corregido, o None si el formulario o el
    dominio lo rechazan, o si otra persona cambió lo mismo mientras tanto (y entonces el formulario
    dice por qué). 403 si lo pasa a una obra donde no registra pagos, antes de leer lo demás."""
    _obra_enviada_con_permiso(request)
    if not form.is_valid():
        return None
    datos = form.cleaned_data
    try:
        corregido = de_los_gastos.corregir(
            request.user,
            gasto,
            datos["concepto"],
            datos["fecha"],
            datos["monto"],
            obra=datos["obra"],
            mostrado=form.lo_mostrado(),
        )
    except de_los_gastos.GastoRechazado as rechazo:
        _rechazado(form, rechazo)
        return None
    except Cambiaron as cambiaron:
        form.rechazar(cambiaron)
        return None
    if corregido.obra != gasto.obra:
        messages.success(
            request,
            f"Gasto indirecto «{corregido.concepto}» corregido y pasado a {corregido.obra}.",
        )
    else:
        messages.success(request, f"Gasto indirecto «{corregido.concepto}» corregido.")
    return corregido


def _obra_enviada_con_permiso(request) -> Obra | None:
    """La obra que envía el formulario, o None si no envía una que se lea y exista; 403 si es una
    donde `request.user` no registra pagos."""
    if (pedida := enviados.elegido(Obra.objects, request.POST.get("obra"))) is not None:
        acceso.GASTOS_INDIRECTOS.exigir(request.user, pedida, envia=True)
    return pedida


def _preguntar(request, obra: Obra | None):
    """Lo que el registro común contesta del token que llegó en la captura enviada a `obra`
    (`doble_envio.preguntar`); None sin obra: no se sabe a qué formulario preguntar."""
    if obra is None:
        return None
    return doble_envio.preguntar(request.POST.get("token"), de_los_gastos.formulario(obra))


def _ya_capturado(request, obra: Obra):
    """El segundo envío de la captura: el mensaje, informativo, y la lista de esa obra."""
    doble_envio.informar(request, de_los_gastos.OTRO_GASTO)
    return redirect(_lista(obra))


def _donde_registra(usuario):
    """Las obras donde `usuario` captura gastos indirectos, por nombre."""
    return acceso.GASTOS_INDIRECTOS.quien_edita.obras(usuario).order_by("nombre")


def _rechazado(form, rechazo: de_los_gastos.GastoRechazado) -> None:
    for porque in rechazo.porques:
        form.add_error(None, porque)


def _lista(obra) -> str:
    """Los gastos indirectos con `obra` elegida en el filtro."""
    return f"{reverse('pagos:gastos_indirectos')}?obra={obra.pk}"


def registrar_pago(request, empresa_pk: int, proveedor_pk: int):
    """Al llegar un envío, después del permiso (registrar pagos en alguna obra) y antes de validar
    nada más, pregunta si su formulario (el de esa empresa a ese proveedor) ya se envió; si sí, lo
    dice y lleva a donde lleva un registro. Antes de pintar un rechazo vuelve a preguntar: el
    primer envío pudo terminar mientras tanto, y un rechazo nunca le gana al mensaje."""
    envia = request.method == "POST"
    acceso.REGISTRAR_PAGO.exigir_en_alguna(request.user, envia=envia)
    empresa = get_object_or_404(Empresa, pk=empresa_pk)
    proveedor = get_object_or_404(Proveedor, pk=proveedor_pk)
    formulario = de_compras_pagos.formulario_de_registrar(empresa, proveedor)
    respuesta = _preguntar_por_el_pago(request, formulario) if envia else None
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _ya_se_registro(request)
    marcados = (request.POST if envia else request.GET).getlist("documento")
    lectura = de_registrar.de(request.user, empresa, proveedor, marcados)
    form = FormularioDePago(
        request.POST if envia else None, documentos=lectura.documentos, hoy=timezone.localdate()
    )
    if envia:
        try:
            hecha = _registrar_el_pago(request, form, respuesta, empresa, proveedor)
        except doble_envio.YaSeEnvio:
            return _ya_se_registro(request)
        if hecha is not None:
            return redirect(_despues_de_registrar(request))
        # No registró: antes del rechazo, otra vez la pregunta.
        if isinstance(_preguntar_por_el_pago(request, formulario), doble_envio.YaSeEnvio):
            return _ya_se_registro(request)
    return render(
        request,
        "pagos/registrar_pago.html",
        {
            "lectura": lectura,
            "form": form,
            "suma": form.suma(),
            # Las migas vuelven a lo por pagar a quien lo abre; Pagos exige ver costos.
            "lo_por_pagar": _lo_por_pagar_filtrado(request)
            if acceso.PAGOS.abre_en_alguna(request.user)
            else None,
            "filtro": _filtro_con_que_se_vino(request),
        },
    )


def _registrar_el_pago(request, form, respuesta, empresa, proveedor) -> Transferencia | None:
    """Registra la transferencia que envía el formulario (`compras.pagos.registrar_transferencia`)
    y lo dice: la registrada, o None si el token es de otro formulario (`respuesta`, lo que
    contestó la pregunta), si algún documento marcado ya no está en la app, o si el formulario o
    el registro la rechazan (y entonces el formulario dice por qué, junto al renglón del documento
    si está en la lista). `doble_envio.YaSeEnvio` si otro envío del mismo formulario terminó
    mientras tanto."""
    if isinstance(respuesta, doble_envio.Caduco):
        form.add_error(None, str(respuesta))
        return None
    if not form.is_valid():
        return None
    renglones = form.renglones()
    documentos = de_registrar.documentos(clave for clave, _ in renglones)
    if any(clave not in documentos for clave, _ in renglones):
        form.add_error(None, "Un documento que marcaste ya no está en la app: vuelve a abrirla.")
        return None
    datos = form.cleaned_data
    try:
        hecha = de_compras_pagos.registrar_transferencia(
            request.user,
            empresa,
            proveedor,
            fecha=datos["fecha"],
            referencia=datos["referencia"],
            monto=datos["monto"],
            renglones=[(documentos[clave], monto) for clave, monto in renglones],
            token=datos["token"],
        )
    except doble_envio.Caduco as caduco:
        form.add_error(None, str(caduco))
        return None
    except de_compras_pagos.RenglonRechazado as rechazo:
        form.rechazar(de_registrar.clave(rechazo.documento), str(rechazo))
        return None
    except de_compras_pagos.PagoRechazado as rechazo:
        form.add_error(None, str(rechazo))
        return None
    cuantos = len(renglones)
    messages.success(
        request,
        f"Pago «{hecha.referencia}» de {pesos(hecha.monto)} registrado, con {cuantos} "
        f"{'renglón' if cuantos == 1 else 'renglones'}.",
    )
    return hecha


def _preguntar_por_el_pago(request, formulario: doble_envio.Formulario):
    """Lo que el registro común contesta del token que llegó en el envío de «Registrar pago»
    (`doble_envio.preguntar`)."""
    return doble_envio.preguntar(request.POST.get("token"), formulario)


def _ya_se_registro(request):
    """El segundo envío de «Registrar pago»: el mensaje, informativo, y a donde lleva un
    registro."""
    doble_envio.informar(request, de_compras_pagos.OTRO_PAGO)
    return redirect(_despues_de_registrar(request))


def _despues_de_registrar(request) -> str:
    """A donde lleva un registro: lo por pagar con el filtro con que se vino, a quien abre Pagos
    (exige ver costos); a quien no, la misma pantalla, para registrar otro."""
    if acceso.PAGOS.abre_en_alguna(request.user):
        return _lo_por_pagar_filtrado(request)
    return request.path


def _lo_por_pagar_filtrado(request) -> str:
    """Lo por pagar con el filtro con que se vino a «Registrar pago»."""
    filtro_elegido = urlencode(_filtro_con_que_se_vino(request))
    return reverse("pagos:lo_por_pagar") + (f"?{filtro_elegido}" if filtro_elegido else "")


def _filtro_con_que_se_vino(request) -> dict:
    """La empresa y la obra del filtro de lo por pagar que trae la liga de su renglón o, al
    enviar, los campos ocultos del formulario: `{nombre: valor}`, solo las que el filtro le
    ofrece, para no regresarlo a un 404."""
    datos = request.POST if request.method == "POST" else request.GET
    obra = enviados.elegido(consulta.obras(request.user), datos.get("obra"))
    if (pedida := datos.get("empresa")) == filtro.SIN_EMPRESA.pk:
        empresa = filtro.SIN_EMPRESA
    else:
        empresa = enviados.elegido(consulta.con_algo(request.user), pedida)
    return _como_se_piden(empresa, obra)


def _como_se_piden(empresa, obra) -> dict:
    """Los filtros elegidos, como los pide la dirección."""
    elegidos = {"empresa": empresa, "obra": obra}
    return {nombre: elegido.pk for nombre, elegido in elegidos.items() if elegido is not None}


def fechas(request, tipo: str, pk: int):
    if tipo not in _DOCUMENTOS:
        raise Http404
    documento = get_object_or_404(_DOCUMENTOS[tipo](), pk=pk)
    obra = de_las_fechas.obra(documento)
    mueve = acceso.FECHAS.exigir(request.user, obra, envia=request.method == "POST")
    if request.method == "POST":
        return _mover(request, documento)
    # Primero la de todos los días: cuándo se paga. El vencimiento es lo pactado con el proveedor.
    ques = [FormularioDeFecha.PROGRAMADA]
    if tipo != "por-facturar":
        ques.append(FormularioDeFecha.VENCIMIENTO)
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
    """La empresa (o «Sin empresa») y la obra que pide la dirección, entre las que ve quien la
    abre; None las que no pide, y `_NO_SE_OFRECE` la empresa que el filtro no le ofrece. 404 si la
    obra no es de las suyas."""
    obra = _elegido(request, "obra", consulta.obras(request.user))
    pedida = request.GET.get("empresa", "")
    if not pedida:
        return None, obra
    if pedida == filtro.SIN_EMPRESA.pk:
        return filtro.SIN_EMPRESA, obra
    empresa = enviados.elegido(consulta.con_algo(request.user), pedida)
    return (_NO_SE_OFRECE if empresa is None else empresa), obra


def _sin_esa_empresa(request, pantalla: str):
    """A la `pantalla` con los demás filtros y sin la empresa, con el porqué."""
    messages.warning(request, SIN_NADA)
    demas = request.GET.copy()
    del demas["empresa"]
    return redirect(f"{reverse(pantalla)}?{demas.urlencode()}" if demas else reverse(pantalla))


def _periodo(request) -> tuple[del_reporte.Tipo, datetime.date]:
    """El tipo de periodo y el día que pide la dirección: sin ellos, la semana y hoy."""
    tipo = request.GET.get("periodo") or del_reporte.SEMANA
    if tipo not in list(del_reporte.Tipo):
        raise Http404
    dia = request.GET.get("dia")
    if not dia:
        return del_reporte.Tipo(tipo), timezone.localdate()
    if (leido := enviados.fecha(dia)) is None:
        raise Http404
    return del_reporte.Tipo(tipo), leido


def _opciones(request, empresa, obra) -> dict:
    """Lo que pintan los filtros: lo que ofrecen y lo elegido."""
    return {
        "empresas": consulta.empresas(request.user),
        "obras": consulta.obras(request.user),
        "empresa_elegida": empresa,
        "obra_elegida": obra,
    }


def _elegido(request, nombre: str, entre):
    """El registro que pide `?<nombre>=<pk>`; None si no pide ninguno, y 404 si el pk no se lee o
    no está `entre` los que ve (un QuerySet)."""
    pedido = request.GET.get(nombre, "")
    if not pedido:
        return None
    elegido = enviados.elegido(entre, pedido)
    if elegido is None:
        raise Http404
    return elegido
