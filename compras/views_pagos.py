"""Pantallas de pagos: la cuenta de la obra (con el cuadre de cada pedido y lo de los contratos
con contratistas) y los pagos de cada pedido, con su cuadre.

Quién las abre y quién registra: `compras.acceso.PAGOS`. Los montos solo llegan a la plantilla
de quien puede `VER_COSTOS`: el cuadre también. «Revisar estatus», en el cuadre del pedido y en
el de sus pagos, lo pulsa quien ve ese cuadre.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from compras import cuadre, facturas, pagos
from compras.acceso import PAGOS, PEDIDOS, VEN_EL_CUADRE
from compras.forms_pagos import FormularioDePago
from compras.models import Pedido
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra

# Los filtros del cuadre en la lista de pagos (`?cuadre=`), además del valor de cada
# `cuadre.TipoDeDiferencia`: el de los pedidos con alguna diferencia y el de los que no tienen
# facturas que cuenten.
CON_DIFERENCIA, SIN_FACTURA = "con_diferencia", "sin_factura"


def lista_de_pagos(request, obra_pk):
    """La cuenta de la obra: por pedido emitido, su importe con IVA, lo pagado y el saldo, y lo
    recibido, lo facturado y las diferencias de su cuadre, con los filtros del cuadre; y lo
    mismo (sin cuadre) de lo que otras apps pagan ahí (`pagos.OTRAS_CUENTAS`: los contratos con
    contratistas)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    PAGOS.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    cuentas = pagos.cuenta(obra)
    otras = pagos.otras_cuentas(obra)
    por_pagar = sum((c.saldo for c in cuentas if c.saldo > 0), pagos.CERO) + sum(
        (c.por_pagar for _, de_otra in otras for c in de_otra), pagos.CERO
    )
    # El cuadre y sus filtros, solo para quien ve costos: que un pedido tenga una diferencia ya
    # dice algo de sus montos.
    filtro = request.GET.get("cuadre", "") if ve_costos else None
    cuadres = cuadre.de_varios(c.pedido for c in cuentas) if ve_costos else {}
    contexto = {
        "obra": obra,
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "cuentas": [
            (c.pedido, c if ve_costos else None, cuadres.get(c.pedido.pk))
            for c in cuentas
            if not ve_costos or _pasa(cuadres[c.pedido.pk], filtro)
        ],
        "hay_pedidos": bool(cuentas),
        "filtro_del_cuadre": filtro,
        "tipos_de_diferencia": cuadre.TipoDeDiferencia.choices,
        "otras": [
            (titulo, [_sin_montos(c) | {"cuenta": c if ve_costos else None} for c in de_otra])
            for titulo, de_otra in otras
            if de_otra
        ],
        "por_pagar": por_pagar if ve_costos else None,
    }
    return render(request, "compras/pagos.html", contexto)


def pagos_del_pedido(request, pk):
    """Lo pagado y el saldo por pagar del pedido, y el registro de un pago nuevo, que propone su
    por pagar (`pagos.monto_propuesto`) a quien ve costos."""
    elegido = get_object_or_404(
        Pedido.objects.select_related("obra", "proveedor", "empresa"), pk=pk
    )
    obra = elegido.obra
    registra = PAGOS.exigir(request.user, obra, envia=request.method == "POST")
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    cuenta = pagos.cuenta_del(elegido) if ve_costos else None
    form = None
    if registra and pagos.admite_pagos(elegido):
        propuesto = pagos.monto_propuesto(cuenta.saldo, ve_costos=True) if cuenta else None
        form = FormularioDePago(
            request.POST or None, initial={"fecha": timezone.localdate(), "monto": propuesto}
        )
    if request.method == "POST":
        if form is None:
            messages.error(request, f"El {elegido} no se puede pagar.")
            return redirect("compras:pagos_del_pedido", pk=elegido.pk)
        if form.is_valid():
            try:
                pagos.registrar(request.user, elegido, **form.cleaned_data)
            except pagos.PagoRechazado as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Pago registrado.")
                return redirect("compras:pagos_del_pedido", pk=elegido.pk)
    registrados = pagos.de(elegido)
    contexto = {
        "pedido": elegido,
        "obra": obra,
        "form": form,
        "pagos": [{"pago": p, "monto": p.monto if ve_costos else None} for p in registrados],
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "cuenta": cuenta,
        **bloque_del_cuadre(elegido, ve_costos),
    }
    return render(request, "compras/pagos_del_pedido.html", contexto)


def bloque_del_cuadre(pedido: Pedido, ve_costos: bool) -> dict:
    """Lo que lleva el bloque del cuadre de un pedido emitido (`compras/_cuadre_del_pedido.html`,
    en el pedido y en sus pagos): a quien ve costos, el cuadre; a quien no, solo el folio y la
    fecha de sus facturas, si está sustituida y su estatus en el SAT. Un pedido sin folio no
    lleva bloque."""
    if pedido.numero is None:
        return {"cuadre": None, "facturas_sin_importes": None}
    if ve_costos:
        return {"cuadre": cuadre.de(pedido), "facturas_sin_importes": None}
    return {
        "cuadre": None,
        # Los importes ni siquiera llegan a la plantilla de quien no debe verlos.
        "facturas_sin_importes": [
            {
                "folio": f.folio_mostrado,
                "fecha": f.fecha_emision,
                "sustituida": f.sustituida,
                "estatus": f.estatus,
                "sin_novedad": f.estatus_sin_novedad,
                "cancelado": f.cancelado,
            }
            for f in cuadre.ligadas(pedido)
        ],
    }


@require_POST
def revisar_estatus_del_pedido(request, pk):
    """Consulta al SAT, al momento, el estatus de los comprobantes de los que depende el cuadre del
    pedido (`cuadre.de_los_que_depende`), y vuelve a la pantalla de donde se pulsó (`volver`: el
    pedido o sus pagos). Lo revisa quien ve el cuadre (`VEN_EL_CUADRE`): abre el pedido o sus
    pagos y ve costos en la obra."""
    elegido = get_object_or_404(Pedido.objects.select_related("obra"), pk=pk)
    if not VEN_EL_CUADRE.en(request.user, elegido.obra) or elegido.numero is None:
        raise PermissionDenied
    revision = facturas.revisar_estatus_del_pedido(elegido)
    if revision.comprobantes == 0:
        # Le desligaron sus facturas con la pantalla abierta: no había nada que consultar, y cero
        # de cero no es un éxito.
        messages.info(
            request, "El pedido ya no tiene comprobantes: no hay nada que revisar en el SAT."
        )
    elif revision.respondidos == revision.comprobantes:
        de_cuantos = (
            "el comprobante"
            if revision.comprobantes == 1
            else f"los {revision.comprobantes} comprobantes"
        )
        messages.success(request, f"El SAT respondió por {de_cuantos} del pedido.")
    else:
        messages.error(
            request,
            f"El SAT respondió por {revision.respondidos} de los {revision.comprobantes} "
            "comprobantes del pedido: los demás siguen como estaban.",
        )
    volver = request.POST.get("volver")
    if volver not in ("pedido", "pagos_del_pedido"):
        volver = "pedido" if PEDIDOS.abre(request.user, elegido.obra) else "pagos_del_pedido"
    return redirect(f"compras:{volver}", pk=elegido.pk)


def _pasa(del_pedido: cuadre.Cuadre, filtro: str) -> bool:
    """¿Deja el filtro del cuadre (`?cuadre=`) el renglón del pedido? Sin filtro, o con uno que
    no existe, sí."""
    tipos = [d.tipo for d in del_pedido.diferencias]
    if filtro == CON_DIFERENCIA:
        return bool(tipos)
    if filtro == SIN_FACTURA:
        return del_pedido.sin_factura
    if filtro in cuadre.TipoDeDiferencia.values:
        return filtro in tipos
    return True


def _sin_montos(cuenta: pagos.OtraCuenta) -> dict:
    return {
        "folio": cuenta.folio,
        "url": cuenta.url,
        "de_quien": cuenta.de_quien,
        "que": cuenta.que,
    }
