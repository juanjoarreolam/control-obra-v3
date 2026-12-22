"""Pantallas de pagos de compras: el cuadre de los pedidos de la obra y los pagos de cada pedido,
con su cuadre.

«Cuadre de los pedidos» la abre quien ve el cuadre (`compras.acceso.CUADRE`): abre los pedidos o
sus pagos y ve costos. Lo por pagar de todas las obras ya no está aquí: está en Pagos, de General
(spec #35). Los pagos de un pedido los abre y los registra `compras.acceso.PAGOS`; sus montos
solo llegan a la plantilla de quien puede `VER_COSTOS`, el cuadre también, y la miga a Pagos, a
quien lo abre en la obra (`pagos.liga_a_pagos`). «Revisar estatus», en el cuadre del pedido y en
el de sus pagos, lo pulsa quien ve ese cuadre.

El registro de un pago lleva el token del registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032): su segundo envío no registra otro pago y vuelve a los pagos
del pedido con el mensaje (`pagos.OTRO_PAGO`), sin validar nada más.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from compras import cuadre, facturas, pagos
from compras.acceso import CUADRE, LIGAN_FACTURAS, PAGOS, PEDIDOS, VEN_EL_CUADRE
from compras.forms_pagos import FormularioDePago
from compras.models import Pedido
from compras.views_facturas import en_la_pestana, preguntar_al_sat
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra

# Los filtros del cuadre de los pedidos (`?cuadre=`), además del valor de cada
# `cuadre.TipoDeDiferencia`: el de los pedidos con alguna diferencia y el de los que no tienen
# facturas que cuenten.
CON_DIFERENCIA, SIN_FACTURA = "con_diferencia", "sin_factura"


def cuadre_de_los_pedidos(request, obra_pk):
    """El cuadre de los pedidos de la obra: por pedido emitido, su importe con IVA, lo pagado y su
    saldo por pagar, y lo recibido, lo facturado y las diferencias de su cuadre, con los filtros
    del cuadre. Todo son montos: la abre solo quien ve costos (`CUADRE`). El folio de cada pedido
    lleva a sus pagos a quien los abre y, a los demás, al pedido."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    CUADRE.exigir(request.user, obra)
    cuentas = pagos.cuenta(obra)
    filtro = request.GET.get("cuadre", "")
    cuadres = cuadre.de_varios(c.pedido for c in cuentas)
    contexto = {
        "obra": obra,
        # Por pedido: su cuenta, su cuadre y lo que tiene a favor (None si no tiene).
        "cuentas": [
            (c.pedido, c, cuadres[c.pedido.pk], -c.saldo if c.saldo < 0 else None)
            for c in cuentas
            if _pasa(cuadres[c.pedido.pk], filtro)
        ],
        "hay_pedidos": bool(cuentas),
        "filtro_del_cuadre": filtro,
        "tipos_de_diferencia": cuadre.TipoDeDiferencia.choices,
        "folio_a": "compras:pagos_del_pedido"
        if PAGOS.abre(request.user, obra)
        else "compras:pedido",
    }
    return render(request, "compras/cuadre_de_los_pedidos.html", contexto)


def pagos_del_pedido(request, pk):
    """Lo pagado y el saldo por pagar del pedido, con lo que se puede pagar ya y lo que espera
    autorización (lo facturado de más, `compras.facturado_de_mas`), y el registro de un pago nuevo,
    que propone lo que se puede pagar ya (`pagos.monto_propuesto`) a quien ve costos.

    Al llegar un envío, después del permiso y antes que nada más (el estado del pedido, el
    formulario, su saldo por pagar), pregunta si su formulario ya se envió; si sí, lo dice y
    vuelve a los pagos del pedido. Antes de mostrar un rechazo, o de salir sin registrar, vuelve a
    preguntar: el primer envío pudo terminar mientras tanto, y un rechazo nunca le gana al
    mensaje."""
    elegido = get_object_or_404(
        Pedido.objects.select_related("obra", "proveedor", "empresa"), pk=pk
    )
    obra = elegido.obra
    envia = request.method == "POST"
    registra = PAGOS.exigir(request.user, obra, envia=envia)
    enviado = _preguntar(request, elegido) if envia else None
    if isinstance(enviado, doble_envio.YaSeEnvio):
        return _ya_se_habia_enviado(request, elegido)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    del_pedido = pagos.cuenta_del(elegido)
    cuenta = del_pedido if ve_costos else None
    form = None
    if registra and pagos.admite_pagos(elegido):
        # Propone lo que se puede pagar ya: sin lo facturado de más que espera autorización.
        propuesto = pagos.monto_propuesto(cuenta.pagable, ve_costos=True) if cuenta else None
        form = FormularioDePago(
            request.POST or None, initial={"fecha": timezone.localdate(), "monto": propuesto}
        )
    if envia and form is not None:
        if isinstance(enviado, doble_envio.Caduco):
            # El token es de otro formulario: no se registra nada.
            form.add_error(None, str(enviado))
        elif form.is_valid():
            try:
                pagos.registrar(request.user, elegido, **form.cleaned_data)
            except doble_envio.YaSeEnvio:
                return _ya_se_habia_enviado(request, elegido)
            except (doble_envio.Caduco, pagos.PagoRechazado) as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Pago registrado.")
                return redirect("compras:pagos_del_pedido", pk=elegido.pk)
    if envia:
        # No registró: antes del rechazo, o de salir, otra vez la pregunta.
        if isinstance(_preguntar(request, elegido), doble_envio.YaSeEnvio):
            return _ya_se_habia_enviado(request, elegido)
        if form is None:
            messages.error(request, f"El {elegido} no se puede pagar.")
            return redirect("compras:pagos_del_pedido", pk=elegido.pk)
    registrados = pagos.de(elegido)
    contexto = {
        "pedido": elegido,
        "obra": obra,
        "form": form,
        "pagos": [{"pago": p, "monto": p.monto if ve_costos else None} for p in registrados],
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "cuenta": cuenta,
        # Lo facturado de más que espera autorización (`compras.facturado_de_mas`): el aviso, sin
        # cifras, también a quien no ve costos.
        "espera_autorizacion": bool(del_pedido.en_espera),
        "nada_pagable": bool(del_pedido.en_espera) and del_pedido.pagable <= 0,
        # La miga de regreso a Pagos, de General: solo a quien lo abre en la obra.
        "liga_a_pagos": pagos.liga_a_pagos(request.user, obra),
        **bloque_del_cuadre(request.user, elegido, ve_costos),
    }
    return render(request, "compras/pagos_del_pedido.html", contexto)


def _preguntar(request, pedido: Pedido):
    """Lo que el registro común contesta del token que llegó en el envío a los pagos de `pedido`
    (`doble_envio.preguntar`)."""
    return doble_envio.preguntar(request.POST.get("token"), pagos.formulario(pedido))


def _ya_se_habia_enviado(request, pedido: Pedido):
    """El segundo envío del formulario: el mensaje, informativo, y los pagos del pedido."""
    doble_envio.informar(request, pagos.OTRO_PAGO)
    return redirect("compras:pagos_del_pedido", pk=pedido.pk)


def bloque_del_cuadre(quien, pedido: Pedido, ve_costos: bool) -> dict:
    """Lo que lleva el bloque del cuadre de un pedido emitido (`compras/_cuadre_del_pedido.html`,
    en el pedido y en sus pagos): a quien ve costos, el cuadre; a quien no, solo el folio y la
    fecha de sus facturas, si está sustituida y su estatus en el SAT. Un pedido sin folio no
    lleva bloque.

    `por_ligar`, el atajo «Ligar facturas (N por ligar)»: cuántas candidatas tiene el pedido
    (`facturas.cuantas_candidatas`), solo a quien liga en su obra (`LIGAN_FACTURAS`), si el
    pedido se liga (está emitido o cerrado) y si tiene alguna ligada, aunque ya no cuente, o alguna
    candidata. Si no, None: sin atajo. Lleva (`ligar_en`) a «Pedidos por facturar» con el pedido
    elegido (`views_facturas.en_la_pestana`)."""
    if pedido.numero is None:
        return {"cuadre": None, "facturas_sin_importes": None, "por_ligar": None}
    if ve_costos:
        del_cuadre = cuadre.de(pedido)
        por_ligar = _por_ligar(quien, pedido, del_cuadre)
        return {
            "cuadre": del_cuadre,
            "facturas_sin_importes": None,
            "por_ligar": por_ligar,
            "ligar_en": None if por_ligar is None else en_la_pestana(pedido),
        }
    return {
        "cuadre": None,
        "por_ligar": None,
        # Los importes ni siquiera llegan a la plantilla de quien no debe verlos.
        "facturas_sin_importes": [
            {
                "folio": f.folio_mostrado,
                "fecha": f.fecha_emision,
                "sustituida": f.sustituida,
                "estatus": f.estatus,
                "sin_novedad": f.estatus_sin_novedad,
                "cancelado": f.cancelado,
                "no_cuenta_en_el_sat": f.no_cuenta_en_el_sat,
            }
            for f in cuadre.ligadas(pedido)
        ],
    }


def _por_ligar(quien, pedido: Pedido, del_cuadre: cuadre.Cuadre) -> int | None:
    """La N del atajo «Ligar facturas (N por ligar)» del bloque del cuadre, o None sin atajo (ver
    `bloque_del_cuadre`). Sale aunque N sea 0 si el pedido tiene ligadas: para desligar o ligar
    un ajuste."""
    if pedido.estado not in facturas.PEDIDOS_QUE_SE_LIGAN:
        return None
    if not LIGAN_FACTURAS.en(quien, pedido.obra):
        return None
    candidatas = facturas.cuantas_candidatas(quien, pedido)
    return candidatas if candidatas or del_cuadre.facturas else None


@require_POST
def revisar_estatus_del_pedido(request, pk):
    """Consulta al SAT, al momento, el estatus de los comprobantes de los que depende el cuadre del
    pedido (`cuadre.de_los_que_depende`), y vuelve a la pantalla de donde se pulsó (`volver`: el
    pedido o sus pagos). Si el SAT está ocupado (`estatus.SatOcupado`), lo dice y no consulta
    nada. Lo revisa quien ve el cuadre (`VEN_EL_CUADRE`): abre el pedido o sus pagos y ve costos
    en la obra."""
    elegido = get_object_or_404(Pedido.objects.select_related("obra"), pk=pk)
    if not VEN_EL_CUADRE.en(request.user, elegido.obra) or elegido.numero is None:
        raise PermissionDenied
    revision = preguntar_al_sat(request, lambda: facturas.revisar_estatus_del_pedido(elegido))
    if revision is not None:
        _lo_que_respondio_el_sat(request, revision)
    volver = request.POST.get("volver")
    if volver not in ("pedido", "pagos_del_pedido"):
        volver = "pedido" if PEDIDOS.abre(request.user, elegido.obra) else "pagos_del_pedido"
    return redirect(f"compras:{volver}", pk=elegido.pk)


def _lo_que_respondio_el_sat(request, revision: facturas.Revision) -> None:
    """El mensaje de «Revisar estatus» del cuadre del pedido, con lo que respondió el SAT."""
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
