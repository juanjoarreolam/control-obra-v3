"""Pantalla de los pagos de un contrato con contratista (#228), hermana de la de los pagos de un
pedido: lo que se debe de su anticipo y de cada estimación autorizada, lo pagado y el saldo, sus
pagos registrados y el registro de uno nuevo en parcialidades.

La ve quien ve pagos o contratos con contratistas en la obra; registra quien tiene «registrar
pagos» (ADR 0004). Los montos solo llegan a la plantilla de quien puede «ver costos». Lo por
pagar de todas las obras está en Pagos, de General: su liga sale solo a quien lo abre en la obra
(`compras.pagos.liga_a_pagos`).

El documento que se paga lo dice la dirección (`?documento=`, `pagos.para_registrar`): el
formulario viene con él elegido y, a quien ve costos, con su saldo propuesto como monto. Cada
documento de la tabla lleva su liga «Pagar» a la página con él; el elegido no, se marca, y el
encabezado del registro lo nombra. Elegir otro es una carga normal: lo capturado se olvida y el
monto vuelve a la propuesta del documento nuevo. El documento que ya no debe nada no lleva liga,
y en el contrato que ya no debe nada (`Cuenta.por_pagar` en cero, sin restar lo que esté a favor)
una nota sin montos toma el lugar del registro.

El registro lleva el token del registro común de formularios ya enviados (`cuentas.doble_envio`,
ADR 0032): su segundo envío, con el documento que sea, no registra otro pago y vuelve a los pagos
del contrato, sin documento elegido, con el mensaje de los pagos (`compras.pagos.OTRO_PAGO`),
sin validar nada más.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone

from compras.pagos import OTRO_PAGO, liga_a_pagos
from cuentas import doble_envio
from subcontratos import pagos, pantallas
from subcontratos.forms import FormularioDePagoDelContrato
from subcontratos.models import EstadoDeContrato


def pagos_del_contrato(request, pk):
    """Al llegar un envío, después del permiso y antes que nada más (el estado del contrato, el
    formulario, el saldo del documento), pregunta si su formulario ya se envió; si sí, lo dice y
    vuelve a los pagos del contrato. Antes de mostrar un rechazo, o de salir sin registrar, vuelve
    a preguntar: el primer envío pudo terminar mientras tanto, y un rechazo nunca le gana al
    mensaje."""
    elegido = pantallas.contrato(pk)
    obra = elegido.obra
    envia = request.method == "POST"
    registra = pantallas.PAGOS_DEL_CONTRATO.exigir(request.user, obra, envia=envia)
    enviado = _preguntar(request, elegido) if envia else None
    if isinstance(enviado, doble_envio.YaSeEnvio):
        return _ya_se_habia_enviado(request, elegido)
    cuenta = pagos.cuenta(elegido)
    ve_montos = pantallas.ve_montos(request.user, obra)
    se_paga = registra and elegido.estado == EstadoDeContrato.AUTORIZADO and cuenta.documentos
    form = None
    if se_paga and cuenta.por_pagar:
        form = FormularioDePagoDelContrato(
            request.POST or None,
            documentos=cuenta.documentos,
            elegido=request.GET.get("documento"),
            propone=ve_montos,
            initial={"fecha": timezone.localdate()},
        )
    if envia and form is not None:
        if isinstance(enviado, doble_envio.Caduco):
            # El token es de otro formulario: no se registra nada.
            form.add_error(None, str(enviado))
        elif form.is_valid():
            try:
                pagos.registrar(request.user, elegido, **form.datos_del_pago)
            except doble_envio.YaSeEnvio:
                return _ya_se_habia_enviado(request, elegido)
            except (doble_envio.Caduco, pagos.PagoRechazado) as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Pago registrado.")
                return redirect("subcontratos:pagos", elegido.pk)
    if envia:
        # No registró: antes del rechazo, o de salir, otra vez la pregunta.
        if isinstance(_preguntar(request, elegido), doble_envio.YaSeEnvio):
            return _ya_se_habia_enviado(request, elegido)
        if form is None:
            messages.error(request, f"El {elegido.folio} no tiene qué pagar.")
            return redirect("subcontratos:pagos", elegido.pk)
    contexto = {
        "obra": obra,
        "contrato": elegido,
        "form": form,
        "nada_por_pagar": se_paga and not cuenta.por_pagar,
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "cuenta": cuenta if ve_montos else None,
        "documentos": [
            # `debe`, sin monto: si se ofrece pagarlo, también a quien no ve costos.
            {"documento": d, "cuenta": d if ve_montos else None, "debe": d.saldo > 0}
            for d in cuenta.documentos
        ],
        "pagos": [{"pago": p, "monto": p.monto if ve_montos else None} for p in pagos.de(elegido)],
        # Sin montos: la lee también quien no ve costos.
        "nota_del_anticipo": elegido.estado == EstadoDeContrato.AUTORIZADO
        and pagos.tiene_anticipos_de_antes_del_alta(elegido),
        "ve_contrato": pantallas.CONTRATOS.abre(request.user, obra),
        # Pagos, de General, con la obra elegida: solo a quien lo abre en la obra.
        "liga_a_pagos": liga_a_pagos(request.user, obra),
        # Una estimación autorizada: la ve quien ve las del contrato (`ve_la_estimacion`).
        "ve_estimaciones": pantallas.ve_las_estimaciones(request.user, elegido),
    }
    return render(request, "subcontratos/pagos.html", contexto)


def _preguntar(request, contrato):
    """Lo que el registro común contesta del token que llegó en el envío a los pagos de
    `contrato` (`doble_envio.preguntar`)."""
    return doble_envio.preguntar(request.POST.get("token"), pagos.formulario(contrato))


def _ya_se_habia_enviado(request, contrato):
    """El segundo envío del formulario: el mensaje, informativo, y los pagos del contrato, sin
    documento elegido."""
    doble_envio.informar(request, OTRO_PAGO)
    return redirect("subcontratos:pagos", contrato.pk)
