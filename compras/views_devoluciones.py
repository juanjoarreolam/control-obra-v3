"""Pantalla de devolución a proveedor, desde la recepción. La registran el almacén
(`EDITAR_ALMACEN`) o compras (`EDITAR_PEDIDOS`). Va por insumo del pedido: lo escrito para cada
insumo se reparte en orden inverso entre sus renglones (`devoluciones.repartir`). No ofrece lo que
llegó directo al frente (no está en el almacén). No muestra precios ni importes. El formulario
lleva el token del registro común de formularios ya enviados (`cuentas.doble_envio`,
`devoluciones.formulario`): un segundo envío del mismo lleva a la recepción con un mensaje
informativo, sin registrar otra devolución ni validar nada más. El mensaje de éxito dice, por
insumo, lo que volvió a quedar por pedir, lo que cubría el excedente del pedido y lo que era de
más (`lo_que_volvio`)."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from almacen import libro
from almacen.acceso import ALMACEN
from compras import devoluciones, lo_que_volvio, recibido_por_insumo
from compras.acceso import PEDIDOS
from compras.forms_devoluciones import FormularioDeDevolucion
from compras.models import Recepcion
from compras.pedidos import bloquear
from cuentas import doble_envio

_OTRA_DEVOLUCION = (
    "no se registró otra devolución. Para registrar otra, abre el formulario de nuevo."
)


def devuelve(usuario, obra) -> bool:
    """¿Puede registrar devoluciones a proveedor en la obra? Quien edita el almacén o los
    pedidos."""
    return ALMACEN.edita(usuario, obra) or PEDIDOS.edita(usuario, obra)


def devolver(request, pk):
    recepcion = get_object_or_404(
        Recepcion.objects.select_related("pedido__obra", "pedido__proveedor", "pedido__empresa"),
        pk=pk,
    )
    pedido = recepcion.pedido
    if not devuelve(request.user, pedido.obra):
        raise PermissionDenied
    if request.method != "POST":
        insumos = recibido_por_insumo.de_la_recepcion(recepcion)
        # Se ofrecen solo los insumos con algo por devolver; el envío, en cambio, se arma con
        # todos los que llegaron al almacén, para que un segundo formulario abierto diga que ya
        # no queda nada de su insumo.
        form = FormularioDeDevolucion(insumos=[i for i in insumos if i.por_devolver > 0])
        return _pantalla(request, recepcion, insumos, form)
    # Lo escrito de cada insumo se reparte sobre lo que queda por devolver: con el pedido
    # bloqueado, otra devolución a la vez espera y reparte sobre lo que esta deje.
    with transaction.atomic():
        bloquear(pedido)
        # Doble toque, reenvío o «Atrás»: el formulario ya registró su devolución. Se pregunta
        # con el candado tomado y antes de releer y de validar el formulario, para que el
        # segundo envío, que lo esperó, no se rechace por lo que el primero ya devolvió. Con el
        # pedido tomado la respuesta ya no cambia: otro envío del mismo formulario espera este
        # candado antes de apartar su token, así que no hace falta volver a preguntar antes de
        # un rechazo.
        ya = doble_envio.preguntar(request.POST.get("token"), devoluciones.formulario(recepcion))
        if isinstance(ya, doble_envio.YaSeEnvio):
            return _a_la_recepcion_ya_devuelta(request, recepcion)
        insumos = recibido_por_insumo.de_la_recepcion(recepcion)
        form = FormularioDeDevolucion(request.POST, insumos=[i for i in insumos if i.en_el_almacen])
        if isinstance(ya, doble_envio.Caduco):
            # El token es de otro formulario: «caducó», valide o no lo demás; no se devuelve nada.
            form.add_error(None, str(ya))
        elif form.is_valid():
            try:
                cantidades = {}
                for insumo, cantidad in form.por_insumo():
                    cantidades |= devoluciones.repartir(insumo.en_el_almacen, cantidad)
                devolucion = devoluciones.devolver(
                    request.user,
                    recepcion,
                    cantidades,
                    motivo=form.cleaned_data["motivo"],
                    token=form.cleaned_data["token"],
                )
            except doble_envio.YaSeEnvio:
                return _a_la_recepcion_ya_devuelta(request, recepcion)
            except doble_envio.Caduco as caduco:
                form.add_error(None, str(caduco))
            except (devoluciones.DevolucionRechazada, libro.MovimientoRechazado) as error:
                form.add_error(None, str(error))
            else:
                messages.success(
                    request,
                    lo_que_volvio.mensaje(
                        lo_que_volvio.DEVOLVER, devolucion.regresos, devolucion.de_mas
                    ),
                )
                return redirect("compras:recepcion", pk=recepcion.pk)
    return _pantalla(request, recepcion, insumos, form)


def _a_la_recepcion_ya_devuelta(request, recepcion):
    doble_envio.informar(request, _OTRA_DEVOLUCION)
    return redirect("compras:recepcion", pk=recepcion.pk)


def _pantalla(request, recepcion, insumos, form):
    pedido = recepcion.pedido
    contexto = {
        "recepcion": recepcion,
        "pedido": pedido,
        "obra": pedido.obra,
        "form": form,
        # Los insumos con algo que llegó directo al frente: eso no se devuelve desde aquí.
        "directos": [i for i in insumos if any(r.directo_al_frente for r in i.recibidos)],
    }
    return render(request, "compras/devolver.html", contexto)
