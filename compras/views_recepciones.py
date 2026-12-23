"""Pantallas de recepción, pensadas para el celular del almacenista.

Recibir (y pedir la URL para subir la foto): `EDITAR_ALMACEN` en la obra. Su formulario lleva el
token del registro común de formularios ya enviados (`cuentas.doble_envio`): el segundo envío del
mismo formulario no registra otra recepción y lleva a la que registró el primero. Ver recepciones:
quien abre el almacén (`almacen.acceso`) o los pedidos (`compras.acceso.PEDIDOS`, desde el
pedido); igual el reporte de entregas directas al frente. Cerrar con faltante: `EDITAR_PEDIDOS`.
Devolver al proveedor (desde la recepción): `compras.views_devoluciones`. Ninguna muestra precios
ni importes.
"""

from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos
from almacen import libro
from almacen.acceso import ALMACEN, exigir_ver_almacen
from compras import lo_que_volvio, recepciones, recibido_por_insumo, views_devoluciones
from compras.acceso import PEDIDOS
from compras.forms_recepciones import FormularioDeRecepcion
from compras.models import EstadoDePedido, Pedido, Recepcion
from compras.pedidos import bloquear
from cuentas import doble_envio, enviados
from obras.models import Obra
from presupuesto import vigente

_ULTIMAS = 50


def lista(request, obra_pk):
    """Los pedidos emitidos por recibir y las últimas recepciones de la obra."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = exigir_ver_almacen(request.user, obra)
    contexto = {
        "obra": obra,
        "edita": edita,
        "por_recibir": Pedido.objects.filter(obra=obra, estado=EstadoDePedido.EMITIDO)
        .select_related("proveedor", "empresa")
        .order_by("emitido_en", "pk"),
        "recepciones": Recepcion.objects.filter(pedido__obra=obra)
        .select_related("pedido__empresa", "pedido__proveedor", "recibida_por")
        .order_by("-recibida_en", "-pk")[:_ULTIMAS],
        "tope_de_recepciones": _ULTIMAS,
    }
    return render(request, "compras/recepciones.html", contexto)


def recibir(request, pk):
    pedido = get_object_or_404(Pedido.objects.select_related("obra", "proveedor", "empresa"), pk=pk)
    ALMACEN.exigir(request.user, pedido.obra, envia=True)
    formulario = recepciones.formulario_de_recibir(pedido)
    # El segundo envío del mismo formulario lleva a su recepción antes de que nada lo rechace:
    # ni el estado del pedido (que la primera pudo cerrar), ni la foto, ni las casillas. El
    # estado se leyó antes de preguntar: si la recepción de este formulario cerró el pedido, la
    # pregunta ya la ve.
    if request.method == "POST" and (ya := _si_ya_se_envio(request, formulario)):
        return ya
    if pedido.estado != EstadoDePedido.EMITIDO:
        messages.info(request, f"El {pedido} está {pedido.get_estado_display().lower()}.")
        return redirect("compras:recepciones", obra_pk=pedido.obra_id)
    if request.method != "POST":
        form = FormularioDeRecepcion(renglones=_con_lo_recibido(pedido))
        return _pantalla_de_recibir(request, pedido, form)
    # La cantidad de cada insumo se reparte sobre lo que falta: con el pedido bloqueado, otra
    # recepción a la vez espera y reparte sobre lo que esta deje.
    with transaction.atomic():
        bloquear(pedido)
        # Otra vez, con el pedido tomado: el envío que esperó a uno igual lleva a su recepción.
        respuesta = _preguntar(request, formulario)
        if isinstance(respuesta, doble_envio.YaSeEnvio):
            return _a_su_recepcion(request, respuesta)
        form = FormularioDeRecepcion(request.POST, renglones=_con_lo_recibido(pedido))
        if isinstance(respuesta, doble_envio.Caduco):
            # El token es de otro formulario: «caducó», valide o no lo demás; no se recibe nada.
            form.add_error(None, str(respuesta))
        elif form.is_valid():
            try:
                recepcion = recepciones.recibir(
                    request.user,
                    pedido,
                    form.cantidades(),
                    ficha_de_la_foto=form.cleaned_data["foto"],
                    remision=form.cleaned_data["remision"],
                    nota=form.cleaned_data["nota"],
                    directo_al_frente=form.directos(),
                    token=form.cleaned_data["token"],
                )
            except doble_envio.YaSeEnvio as enviado:
                return _a_su_recepcion(request, enviado)
            except (
                doble_envio.Caduco,
                recepciones.RecepcionRechazada,
                libro.MovimientoRechazado,
            ) as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Recepción del {pedido} registrada.")
                return redirect("compras:recepcion", pk=recepcion.pk)
    # Un rechazo nunca le gana al mensaje: si mientras tanto el mismo formulario registró su
    # recepción (un envío igual que esperaba al pedido), se lleva a ella.
    return _si_ya_se_envio(request, formulario) or _pantalla_de_recibir(request, pedido, form)


# Cómo sigue el mensaje del segundo envío (`doble_envio.informar` pone el inicio común).
_OTRA_RECEPCION = "no se registró otra recepción. Para registrar otra, abre el formulario de nuevo."


def _preguntar(request, formulario):
    """Lo que contesta el registro común por el token del envío (`doble_envio.preguntar`)."""
    return doble_envio.preguntar(request.POST.get("token"), formulario)


def _si_ya_se_envio(request, formulario):
    """Si el formulario del envío ya registró su recepción, la redirección a ella con el mensaje;
    si no (o si su token es de otro formulario: «caducó» va entre los errores del formulario),
    None."""
    ya = _preguntar(request, formulario)
    if isinstance(ya, doble_envio.YaSeEnvio):
        return _a_su_recepcion(request, ya)
    return None


def _a_su_recepcion(request, enviado: doble_envio.YaSeEnvio):
    doble_envio.informar(request, _OTRA_RECEPCION)
    return redirect("compras:recepcion", pk=enviado.registrado)


def _con_lo_recibido(pedido) -> list:
    """Los renglones del pedido con lo recibido de cada uno, con lo que leen
    `insumos_del_pedido` y la plantilla."""
    llegado = recepciones.recibido(pedido)
    return [
        (r, llegado.get(r.pk, recepciones.CERO))
        for r in pedido.renglones.select_related(
            "renglon_de_requisicion__requisicion",
            "renglon_de_requisicion__insumo",
            *vigente.para_nombrar(
                partida="renglon_de_requisicion__partida", lote="renglon_de_requisicion__lote"
            ),
            "articulo",
        )
    ]


def _pantalla_de_recibir(request, pedido, form):
    contexto = {
        "pedido": pedido,
        "obra": pedido.obra,
        "form": form,
        "foto": _foto_subida(pedido, form),
    }
    return render(request, "compras/recibir.html", contexto)


@require_POST
def subida_de_remision(request, pk):
    """Para static/js/remision.js: la URL firmada para subir la foto directo al bucket. La ficha
    solo sirve para recibir este pedido. Si el bucket falla, 503 con el mensaje."""
    pedido = get_object_or_404(Pedido, pk=pk)
    ALMACEN.exigir(request.user, pedido.obra, envia=True)
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
    try:
        subida = archivos.subida(
            recepciones.prefijo_de_fotos(pedido), request.POST.get("tipo", ""), tamano
        )
        ver = archivos.url(subida.clave)
    except archivos.ArchivoRechazado as error:
        estado = 503 if isinstance(error, archivos.AlmacenamientoNoDisponible) else 400
        return JsonResponse({"error": str(error)}, status=estado)
    return JsonResponse(
        {"url": subida.url, "cabeceras": subida.cabeceras, "ficha": subida.ficha, "ver": ver}
    )


def recepcion(request, pk):
    elegida = get_object_or_404(
        Recepcion.objects.select_related(
            "pedido__obra", "pedido__proveedor", "pedido__empresa", "recibida_por"
        ),
        pk=pk,
    )
    obra = elegida.pedido.obra
    if not PEDIDOS.abre(request.user, obra):
        exigir_ver_almacen(request.user, obra)
    foto, sin_foto = None, "No se puede mostrar: falta configurar el almacenamiento de fotos."
    try:
        foto = archivos.url(elegida.foto)
    except archivos.AlmacenamientoNoDisponible as error:
        sin_foto = str(error)
    except archivos.ArchivoRechazado:
        pass
    insumos = recibido_por_insumo.de_la_recepcion(elegida)
    las_devoluciones = list(
        elegida.devoluciones.select_related("devuelta_por").prefetch_related("renglones")
    )
    for una in las_devoluciones:
        una.lo_devuelto = recibido_por_insumo.lo_devuelto(una, insumos)
    contexto = {
        "recepcion": elegida,
        "pedido": elegida.pedido,
        "obra": obra,
        "foto": foto,
        "sin_foto": sin_foto,
        "insumos": insumos,
        "devoluciones": las_devoluciones,
        # Solo si a algún insumo le queda algo por devolver: lo que llegó directo al frente no
        # se devuelve al proveedor (no está en el almacén).
        "devuelve": views_devoluciones.devuelve(request.user, obra)
        and any(insumo.por_devolver > 0 for insumo in insumos),
    }
    return render(request, "compras/recepcion.html", contexto)


def entregas_directas(request, obra_pk):
    """Lo que llegó directo al frente, por partida de control y lote, con el total de cada
    insumo en unidad de Opus."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    exigir_ver_almacen(request.user, obra)
    grupos = []
    for partida, lote, renglones in recepciones.entregas_directas(obra):
        totales: dict[int, list] = {}
        for r in renglones:
            insumo = r.renglon.renglon_de_requisicion.insumo
            totales.setdefault(insumo.pk, [insumo, Decimal(0)])[1] += r.cantidad_en_opus
        grupos.append((partida, lote, list(totales.values()), renglones))
    return render(request, "compras/entregas_directas.html", {"obra": obra, "grupos": grupos})


@require_POST
def cerrar_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    PEDIDOS.exigir(request.user, pedido.obra, envia=True)
    try:
        regresos = recepciones.cerrar_con_faltante(
            request.user, pedido, enviados.texto(request.POST.get("motivo"))
        )
    except recepciones.RecepcionRechazada as error:
        messages.error(request, str(error))
    else:
        messages.success(request, lo_que_volvio.mensaje(lo_que_volvio.CERRAR, regresos))
    return redirect("compras:pedido", pk=pedido.pk)


def _foto_subida(pedido, form) -> str | None:
    """Si el formulario vuelve con errores y la foto ya se subió, la URL para verla (None si no
    se puede: la ficha sigue en el formulario y la recepción dirá qué falta)."""
    ficha = form.data.get("foto") if form.is_bound else None
    if not ficha:
        return None
    try:
        return archivos.url(archivos.confirmar(ficha, recepciones.prefijo_de_fotos(pedido)))
    except archivos.ArchivoRechazado:
        return None
