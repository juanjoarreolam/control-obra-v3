"""Pantalla de devolución a proveedor, desde la recepción. La registran el almacén
(`EDITAR_ALMACEN`) o compras (`EDITAR_PEDIDOS`). Va por insumo del pedido: lo escrito para cada
insumo se reparte en orden inverso entre sus renglones (`devoluciones.repartir`). No ofrece lo que
llegó directo al frente (no está en el almacén). No muestra precios ni importes. El formulario
lleva un token de un solo uso (`devoluciones.ya_registrada`): un segundo envío del mismo lleva a
la recepción con un aviso, sin registrar otra devolución."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from almacen import libro
from almacen.acceso import ALMACEN
from compras import devoluciones, recibido_por_insumo
from compras.acceso import PEDIDOS
from compras.forms_devoluciones import FormularioDeDevolucion
from compras.models import Recepcion
from compras.pedidos import bloquear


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
        # Doble toque o reenvío: el formulario ya registró su devolución. Se pregunta con el
        # candado tomado y antes de releer, para que el segundo envío, que lo esperó, no se
        # rechace por lo que el primero ya devolvió.
        if devoluciones.ya_registrada(recepcion, request.POST.get("token")) is not None:
            messages.info(
                request, "Ese formulario ya se había enviado: no se registró otra devolución."
            )
            return redirect("compras:recepcion", pk=recepcion.pk)
        insumos = recibido_por_insumo.de_la_recepcion(recepcion)
        form = FormularioDeDevolucion(request.POST, insumos=[i for i in insumos if i.en_el_almacen])
        if form.is_valid():
            try:
                cantidades = {}
                for insumo, cantidad in form.por_insumo():
                    cantidades |= devoluciones.repartir(insumo.en_el_almacen, cantidad)
                devoluciones.devolver(
                    request.user,
                    recepcion,
                    cantidades,
                    motivo=form.cleaned_data["motivo"],
                    token=form.cleaned_data["token"],
                )
            except (devoluciones.DevolucionRechazada, libro.MovimientoRechazado) as error:
                form.add_error(None, str(error))
            else:
                messages.success(
                    request, "Devolución registrada: lo devuelto volvió a quedar por pedir."
                )
                return redirect("compras:recepcion", pk=recepcion.pk)
    return _pantalla(request, recepcion, insumos, form)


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
