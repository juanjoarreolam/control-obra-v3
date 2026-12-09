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
monto vuelve a la propuesta del documento nuevo.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone

from compras.pagos import liga_a_pagos
from subcontratos import pagos, pantallas
from subcontratos.forms import FormularioDePagoDelContrato
from subcontratos.models import EstadoDeContrato


def pagos_del_contrato(request, pk):
    elegido = pantallas.contrato(pk)
    obra = elegido.obra
    registra = pantallas.PAGOS_DEL_CONTRATO.exigir(
        request.user, obra, envia=request.method == "POST"
    )
    cuenta = pagos.cuenta(elegido)
    ve_montos = pantallas.ve_montos(request.user, obra)
    form = None
    if registra and elegido.estado == EstadoDeContrato.AUTORIZADO and cuenta.documentos:
        form = FormularioDePagoDelContrato(
            request.POST or None,
            documentos=cuenta.documentos,
            elegido=request.GET.get("documento"),
            propone=ve_montos,
            initial={"fecha": timezone.localdate()},
        )
    if request.method == "POST":
        if form is None:
            messages.error(request, f"El {elegido.folio} no tiene qué pagar.")
            return redirect("subcontratos:pagos", elegido.pk)
        if form.is_valid():
            try:
                pagos.registrar(request.user, elegido, **form.datos_del_pago)
            except pagos.PagoRechazado as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Pago registrado.")
                return redirect("subcontratos:pagos", elegido.pk)
    contexto = {
        "obra": obra,
        "contrato": elegido,
        "form": form,
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "cuenta": cuenta if ve_montos else None,
        "documentos": [
            {"documento": d, "cuenta": d if ve_montos else None} for d in cuenta.documentos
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
