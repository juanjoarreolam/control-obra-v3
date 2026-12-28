"""Pantallas de pedidos, pensadas para el celular de compras y dirección (las de las
empresas, en `compras.views_empresas`).

Quién los abre y quién los arma, los cancela y les corrige el SKU,
`compras.acceso.PEDIDOS` (autorizar abre lo que se autoriza); autorizar y rechazar con
`AUTORIZAR_PEDIDOS` (nadie lo suyo, salvo dirección). Precios e importes solo llegan a la
plantilla de quien puede `VER_COSTOS` (el cuadre del pedido también), y el PDF (que los trae)
solo lo descarga quien puede verlos.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Prefetch, Value, When
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from almacen.unidades import Cantidad
from compras import (
    autorizacion_del_pedido,
    comparativo,
    facturado_de_mas,
    lo_que_volvio,
    pagos,
    pedidos,
    recepciones,
    umbral,
)
from compras.acceso import PAGOS, PEDIDOS
from compras.forms_pedidos import FormularioDePedido
from compras.insumo_del_pedido import InsumoDelPedido, insumos_del_pedido
from compras.models import (
    TOPE_DEL_SKU,
    Empresa,
    EstadoDePedido,
    Pedido,
    Proveedor,
    RenglonDePedido,
)
from compras.views_cotizaciones import _vista, las_que_abre, url_del_comparativo
from compras.views_pagos import bloque_del_cuadre
from cuentas import doble_envio, enviados
from cuentas.acciones import Accion
from cuentas.permisos import exigir, puede, tiene
from obras.models import Obra
from presupuesto import vigente

# Pedidos.

# Los de «Pedidos de la obra» por página, como el Historial de cambios.
PEDIDOS_POR_PAGINA = 100


@dataclass(frozen=True)
class _Importes:
    subtotal: Decimal
    iva: Decimal  # con el ajuste de IVA que le toca
    total: Decimal
    ajuste_de_iva: Decimal  # el que le toca a lo que sigue pedido (cero: no se dice)


def lista_de_pedidos(request, obra_pk):
    """Lo listo para pedir, por proveedor, y los pedidos de la obra en páginas de
    `PEDIDOS_POR_PAGINA` (los por autorizar primero, luego del más nuevo al más viejo); una
    página que no existe lleva a la última."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = PEDIDOS.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    de_la_obra = (
        Pedido.objects.filter(obra=obra)
        .select_related("proveedor", "empresa", "creado_por")
        .alias(
            por_autorizar=Case(
                When(estado=EstadoDePedido.POR_AUTORIZAR, then=Value(0)), default=Value(1)
            )
        )
        .order_by("por_autorizar", "-creado_en", "-pk")
    )
    # Sus renglones solo los leen los importes: solo para quien los ve, y solo los de la página.
    if ve_costos:
        de_la_obra = de_la_obra.prefetch_related("renglones")
    pagina = Paginator(de_la_obra, PEDIDOS_POR_PAGINA).get_page(request.GET.get("pagina"))
    contexto = {
        "obra": obra,
        "edita": edita,
        "listos": [
            (proveedor, len(grupo))
            for proveedor, grupo in comparativo.listos_para_pedir(obra).items()
        ]
        if edita
        else [],
        "pedidos": [(p, _importes(p) if ve_costos else None) for p in pagina],
        "pagina": pagina,
        "ve_costos": ve_costos,
    }
    return render(request, "compras/pedidos.html", contexto)


def nuevo_pedido(request, obra_pk):
    """El pedido nuevo de la obra a un proveedor. Su formulario lleva el token del registro común
    de formularios ya enviados (`cuentas.doble_envio`): después del permiso y antes de validar
    nada, se pregunta si ya creó su pedido (doble clic, reenvío, «Atrás» con otros datos); si sí,
    lleva a él con un mensaje informativo. Se vuelve a preguntar antes de cualquier rechazo y de
    «No hay nada listo para pedir»: un envío a la vez del mismo formulario pudo crearlo mientras
    tanto."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    PEDIDOS.exigir(request.user, obra, envia=True)
    proveedor = get_object_or_404(Proveedor, pk=enviados.entero(request.GET.get("proveedor")))
    envia = request.method == "POST"
    respuesta = _preguntar(request, obra) if envia else None
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _al_pedido_ya_creado(request, respuesta)
    propuesta = pedidos.propuesta(obra, proveedor)
    if not propuesta:
        if envia and (ya := _si_ya_se_creo(request, obra)):
            return ya
        messages.info(request, f"No hay nada listo para pedir a {proveedor}.")
        return redirect("compras:pedidos", obra_pk=obra.pk)
    empresa_propuesta = pedidos.empresa_propuesta(proveedor)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    form = FormularioDePedido(
        request.POST or None,
        propuesta=propuesta,
        ve_costos=ve_costos,
        initial={
            "empresa": empresa_propuesta.pk if empresa_propuesta else None,
            "uso_del_cfdi": empresa_propuesta.uso_del_cfdi if empresa_propuesta else "",
        },
    )
    if isinstance(respuesta, doble_envio.Caduco):
        # El token es de otro formulario: «caducó», valide o no lo demás; no se crea nada.
        form.add_error(None, str(respuesta))
    elif envia and form.is_valid():
        try:
            pedido = pedidos.crear(
                request.user,
                obra,
                proveedor,
                form.cleaned_data["empresa"],
                form.a_pedir(),
                condiciones=form.cleaned_data["condiciones"],
                token=form.cleaned_data["token"],
                uso_del_cfdi=form.cleaned_data["uso_del_cfdi"],
                ajuste_de_iva=form.cleaned_data.get("ajuste_de_iva") or Decimal(0),
                motivo_de_autorizacion=form.cleaned_data["motivo_de_autorizacion"],
            )
        except doble_envio.YaSeEnvio as ya:
            return _al_pedido_ya_creado(request, ya)
        except doble_envio.Caduco as caduco:
            form.add_error(None, str(caduco))
        except pedidos.SinMotivo as error:
            form.add_error("motivo_de_autorizacion", str(error))
        except pedidos.PedidoRechazado as error:
            form.add_error(None, str(error))
        else:
            if pedido.estado == EstadoDePedido.EMITIDO:
                messages.success(request, f"Pedido {pedido.folio} emitido.")
            else:
                messages.success(request, _quedo_por_autorizar(pedido))
            return redirect("compras:pedido", pk=pedido.pk)
    if envia and (ya := _si_ya_se_creo(request, obra)):
        return ya
    contexto = {
        "obra": obra,
        "proveedor": proveedor,
        "form": form,
        "ve_costos": ve_costos,
        "sin_empresas": not Empresa.objects.exists(),
    }
    if ve_costos:
        # El aviso del motivo antes de enviar, con lo que cuenta para el umbral lo que abre la
        # pantalla y los pedidos recientes a este proveedor (ADR 0036): montos, solo para quien ve
        # costos. Quien no los ve lo sabe al enviar.
        recientes = umbral.recientes(obra, proveedor, timezone.localdate())
        valor = form.valor_para_el_umbral()
        contexto |= {
            "recientes": recientes,
            "valor_para_el_umbral": valor,
            "cuenta_distinto": valor != form.total_con_iva(),
            "rebasa_el_umbral": umbral.medir(
                valor, recientes.suma, obra.umbral_de_autorizacion
            ).rebasa,
        }
    return render(request, "compras/nuevo_pedido.html", contexto)


def _quedo_por_autorizar(pedido: Pedido) -> str:
    """El mensaje de un pedido nuevo por autorizar: si rebasó el umbral solo por sumarle los
    pedidos recientes a su proveedor, lo dice (sin montos: lo lee también quien no ve costos). La
    medida es la de `pedidos.crear`: lo que guardó y el umbral de la obra que tomó al medirlo."""
    medida = umbral.medir(
        pedido.valor_para_el_umbral,
        pedido.recientes_para_el_umbral,
        pedido.obra.umbral_de_autorizacion,
    )
    if medida.por_la_suma:
        return (
            "Con los otros pedidos a este proveedor de los últimos 7 días, el pedido rebasa el "
            "umbral de la obra: quedó por autorizar."
        )
    return "El pedido rebasa el umbral de la obra: quedó por autorizar."


def _preguntar(request, obra):
    """Lo que contesta el registro común por el token del envío al pedido nuevo de `obra`."""
    return doble_envio.preguntar(request.POST.get("token"), pedidos.formulario_nuevo(obra))


def _si_ya_se_creo(request, obra) -> HttpResponse | None:
    """Si el formulario del pedido nuevo de `obra` que llegó ya creó su pedido: el mensaje y la
    redirección a él. Si no, o si su token es de otro formulario («caducó» va entre los errores
    del formulario), None."""
    ya = _preguntar(request, obra)
    return _al_pedido_ya_creado(request, ya) if isinstance(ya, doble_envio.YaSeEnvio) else None


def _al_pedido_ya_creado(request, ya: doble_envio.YaSeEnvio) -> HttpResponse:
    doble_envio.informar(
        request, "no se creó otro pedido. Para crear otro, abre el formulario de nuevo."
    )
    return redirect("compras:pedido", pk=ya.registrado)


def pedido(request, pk):
    # Sus renglones, precargados una vez: la lista de insumos, sus importes (`_importes`) y su
    # cuadre los leen de ahí.
    renglones_a_nombrar = RenglonDePedido.objects.select_related(
        "renglon_de_requisicion__requisicion",
        "renglon_de_requisicion__insumo",
        *vigente.para_nombrar(
            partida="renglon_de_requisicion__partida", lote="renglon_de_requisicion__lote"
        ),
        "articulo",
        "cotizacion",
    )
    elegido = get_object_or_404(
        Pedido.objects.select_related(
            "obra", "proveedor", "empresa", "creado_por"
        ).prefetch_related(Prefetch("renglones", queryset=renglones_a_nombrar)),
        pk=pk,
    )
    obra = elegido.obra
    edita = PEDIDOS.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    autoriza = _autoriza(request.user, elegido)
    renglones = list(elegido.renglones.all())
    llegado = recepciones.recibido(elegido)
    devuelto = recepciones.devuelto_al_proveedor(elegido)
    emitido = elegido.estado == EstadoDePedido.EMITIDO
    sus_recepciones = list(elegido.recepciones.select_related("recibida_por"))
    insumos = insumos_del_pedido(renglones)
    # Quien autoriza ve las demás ofertas de cada insumo sin salir del pedido: los comparativos de
    # todos, de una vez.
    comparativos = comparativo.de_varios(obra, [i.item for i in insumos]) if autoriza else {}
    contexto = {
        "pedido": elegido,
        "obra": obra,
        "ve_costos": ve_costos,
        "insumos": [
            _insumo_en_pantalla(
                insumo,
                llegado,
                devuelto,
                ve_costos=ve_costos,
                comparativo_del_item=comparativos.get(insumo.item),
            )
            for insumo in insumos
        ],
        # El folio de cada requisición liga solo si quien mira la abre; si no, va como texto.
        "abiertas": las_que_abre(request.user, [q for i in insumos for q in i.requisiciones]),
        "hay_devuelto": bool(devuelto),
        # Las del detalle de cada insumo: la partida (o el lote) y lo pedido; lo recibido si tiene
        # recepciones y lo devuelto si tiene devoluciones. Para la banda de cada lote.
        "columnas_del_detalle": 2 + bool(sus_recepciones) + bool(devuelto),
        "importes": _importes(elegido) if ve_costos else None,
        # Un monto: solo para quien ve costos. None también si ningún renglón tiene costo de Opus
        # (los de la bolsa no tienen).
        "ahorro_de_compra": elegido.ahorro_de_compra if ve_costos else None,
        "autoriza": autoriza,
        # Lo que se lee al autorizarlo: el motivo, lo que rebasa y las señales (spec #2).
        "para_autorizar": autorizacion_del_pedido.para_autorizar(
            elegido, insumos, ve_costos=ve_costos
        )
        if elegido.estado == EstadoDePedido.POR_AUTORIZAR
        else None,
        "cancela": edita and pedidos.cancelable(elegido),
        # El SKU de cada insumo del pedido se corrige (spec #86) por autorizar, emitido o cerrado.
        "corrige_sku": edita and pedidos.sku_corregible(elegido),
        "tope_del_sku": TOPE_DEL_SKU,
        "recepciones": sus_recepciones,
        "recibe": emitido and puede(request.user, Accion.EDITAR_ALMACEN, obra),
        # Lo que exige el cierre: que tenga recepciones, aunque se haya devuelto lo recibido.
        "cierra": edita and emitido and bool(sus_recepciones),
        "con_pdf": elegido.numero is not None and ve_costos,
        "facturado_de_mas": _facturado_de_mas(request.user, elegido, ve_costos),
        **_pagos(request.user, elegido, ve_costos),
        **bloque_del_cuadre(request.user, elegido, ve_costos),
    }
    return render(request, "compras/pedido.html", contexto)


def _facturado_de_mas(usuario, pedido: Pedido, ve_costos: bool) -> dict | None:
    """La sección «Facturado de más por autorizar» (`compras.facturado_de_mas`), o None si nada
    espera: las facturas que esperan, con su monto solo a quien ve costos y en qué difieren de lo
    pedido, la huella de lo que se ve y si `usuario` lo autoriza."""
    if pedido.numero is None:
        return None
    espera = facturado_de_mas.por_autorizar(pedido)
    if espera is None:
        return None
    diferencias = facturado_de_mas.diferencias(pedido, espera, ve_costos=ve_costos)
    return {
        "esperan": [
            {
                "folio": d.factura.folio_mostrado,
                "fecha": d.factura.fecha_emision,
                "espera": d.espera if ve_costos else None,
                "diferencias": diferencias.get(d.factura.pk, []),
            }
            for d in espera.esperan
        ],
        "en_espera": espera.en_espera if ve_costos else None,
        "huella": facturado_de_mas.huella(espera),
        "autoriza": facturado_de_mas.puede_autorizar(usuario, pedido, espera),
    }


@require_POST
def autorizar_facturado_de_mas(request, pk):
    """Autoriza lo facturado de más del pedido (`compras.facturado_de_mas`). Quien no tiene el
    permiso en su obra recibe un 403; el autor sin dirección, el rechazo con su razón."""
    elegido = get_object_or_404(Pedido.objects.select_related("obra"), pk=pk)
    if not tiene(request.user, Accion.AUTORIZAR_PEDIDOS, elegido.obra):
        raise PermissionDenied
    try:
        facturado_de_mas.autorizar(request.user, elegido, request.POST.get("huella", ""))
    except facturado_de_mas.FacturadoDeMasRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Se autorizó lo facturado de más del {elegido}.")
    return redirect("compras:pedido", pk=elegido.pk)


@require_POST
def autorizar_pedido(request, pk):
    elegido = get_object_or_404(Pedido, pk=pk)
    if not _autoriza(request.user, elegido):
        raise PermissionDenied
    try:
        pedidos.autorizar(request.user, elegido)
    except pedidos.PedidoRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Pedido {elegido.folio} autorizado y emitido.")
    return redirect("compras:pedido", pk=elegido.pk)


@require_POST
def rechazar_pedido(request, pk):
    elegido = get_object_or_404(Pedido, pk=pk)
    if not _autoriza(request.user, elegido):
        raise PermissionDenied
    try:
        regresos = pedidos.rechazar(
            request.user, elegido, enviados.texto(request.POST.get("motivo"))
        )
    except pedidos.PedidoRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(request, lo_que_volvio.mensaje(lo_que_volvio.RECHAZAR, regresos))
    return redirect("compras:pedido", pk=elegido.pk)


@require_POST
def cancelar_pedido(request, pk):
    elegido = get_object_or_404(Pedido, pk=pk)
    PEDIDOS.exigir(request.user, elegido.obra, envia=True)
    try:
        cancelado = pedidos.cancelar(
            request.user, elegido, enviados.texto(request.POST.get("motivo"))
        )
    except pedidos.PedidoRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            lo_que_volvio.mensaje(lo_que_volvio.CANCELAR, cancelado.regresos)
            + _volvieron_a_por_ligar([f.folio_mostrado for f in cancelado.por_ligar]),
        )
    return redirect("compras:pedido", pk=elegido.pk)


@require_POST
def corregir_sku(request, pk):
    """Corrige el SKU de un insumo del pedido (el campo `insumo`: su `InsumoDelPedido.clave`)
    desde la pantalla del pedido; quién, como cancelar (`EDITAR_PEDIDOS`)."""
    elegido = get_object_or_404(Pedido.objects.select_related("obra"), pk=pk)
    PEDIDOS.exigir(request.user, elegido.obra, envia=True)
    try:
        correccion = pedidos.corregir_sku(
            request.user,
            elegido,
            enviados.texto(request.POST.get("insumo")),
            enviados.texto(request.POST.get("sku")),
        )
    except pedidos.PedidoRechazado as error:
        messages.error(request, str(error))
    else:
        if correccion.cambio:
            messages.success(
                request,
                f"SKU de «{correccion.descripcion}» corregido: "
                f"{correccion.nuevo or pedidos.SIN_SKU}.",
            )
        else:
            messages.info(request, f"El SKU de «{correccion.descripcion}» no cambió.")
    return redirect("compras:pedido", pk=elegido.pk)


def _volvieron_a_por_ligar(folios: list[str]) -> str:
    """« La factura A101 volvió a Por ligar.», o con varias, todas; "" sin ninguna."""
    if not folios:
        return ""
    if len(folios) == 1:
        return f" La factura {folios[0]} volvió a Por ligar."
    return f" Las facturas {', '.join(folios[:-1])} y {folios[-1]} volvieron a Por ligar."


def pdf_del_pedido(request, pk):
    elegido = get_object_or_404(Pedido.objects.select_related("obra", "empresa"), pk=pk)
    PEDIDOS.exigir(request.user, elegido.obra)
    exigir(request.user, Accion.VER_COSTOS, elegido.obra)
    if elegido.numero is None:
        raise Http404("El pedido no se ha emitido.")
    try:
        contenido = pedidos.pdf(elegido)
    except pedidos.PedidoRechazado as error:
        messages.error(request, str(error))
        return redirect("compras:pedido", pk=elegido.pk)
    respuesta = HttpResponse(contenido, content_type="application/pdf")
    respuesta["Content-Disposition"] = f'attachment; filename="pedido-{elegido.folio}.pdf"'
    return respuesta


# Apoyo.


def _importes(pedido: Pedido) -> _Importes:
    return _Importes(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)


def _pagos(usuario, pedido: Pedido, ve_costos: bool) -> dict:
    """El enlace a sus pagos (#41) para quien puede verlos, con el saldo si ve montos."""
    obra = pedido.obra
    ve_pagos = pedido.numero is not None and PAGOS.abre(usuario, obra)
    return {
        "ve_pagos": ve_pagos,
        "saldo_por_pagar": pagos.saldo_por_pagar(pedido) if ve_pagos and ve_costos else None,
    }


def _autoriza(usuario, pedido: Pedido) -> bool:
    """¿Puede autorizar (o rechazar) este pedido ahora?"""
    return pedido.estado == EstadoDePedido.POR_AUTORIZAR and puede(
        usuario, Accion.AUTORIZAR_PEDIDOS, pedido.obra, autor=pedido.creado_por
    )


@dataclass(frozen=True)
class _Sumas:
    """Lo de uno o varios renglones de un insumo del pedido, sumado: todos comparten unidad.

    pedido      # lo que sigue pedido (`comprometida`), en la unidad del pedido
    en_opus     # lo mismo en la unidad de Opus, si es una unidad de compra; si no, None
    dejo_de_contar   # lo que ya no sigue pedido (`regresada`): lo emitido menos `pedido`
    regresado   # de eso, lo que volvió a quedar por pedir (`vuelta_al_origen`): lo que consumió
                # el excedente del pedido dejó de contar, pero no volvió
    recibido    # menos lo devuelto al proveedor
    devuelto
    """

    pedido: Decimal
    en_opus: Decimal | None
    dejo_de_contar: Decimal
    regresado: Decimal
    recibido: Decimal
    devuelto: Decimal

    @property
    def corto(self) -> bool:
        """¿Falta recibir algo de lo que sigue pedido? El color de «Recibido»."""
        return self.recibido < self.pedido


@dataclass(frozen=True)
class _RenglonEnPantalla:
    """Un renglón del pedido con lo suyo: el de un artículo de la bolsa, que se lee solo, sin lote
    ni partida."""

    renglon: object  # el RenglonDePedido
    sumas: _Sumas


@dataclass(frozen=True)
class _PartidaEnPantalla:
    """Una partida de control en un lote (`insumo_del_pedido.PartidaDelPedido`), con lo de sus
    renglones de todas sus requisiciones sumado."""

    partida: object  # la PartidaDelPedido: su nombre en dos partes
    sumas: _Sumas


@dataclass(frozen=True)
class _LoteEnPantalla:
    """Un lote del insumo (`insumo_del_pedido.LoteDelPedido`: su clave, su nombre y su banda) con
    sus partidas y lo de todas sumado."""

    lote: object  # el LoteDelPedido
    partidas: list[_PartidaEnPantalla]
    sumas: _Sumas


@dataclass(frozen=True)
class _InsumoEnPantalla:
    """Un insumo del pedido en su pantalla (spec #667): sus totales y, como al armarlo (spec
    #745), sus lotes en el orden del árbol con sus partidas, cada una con lo de sus renglones
    sumado; un artículo de la bolsa, en lugar de lotes, su renglón (`renglones`, vacío fuera de
    la bolsa). `importe` y `precio`, solo para quien ve costos; `comparativo`, solo para quien
    autoriza: uno por insumo del pedido, con el item de su primer renglón (todos comparten); dos
    insumos del pedido del mismo item comparten el suyo, leído con los de los demás de una vez.

    En `sumas`, `pedido` es lo que sigue pedido (spec #722): la suma de `comprometida` de sus
    renglones; lo emitido sigue en `insumo.cantidad`, `dejo_de_contar` es la diferencia y
    `regresado`, lo que de ella volvió a quedar por pedir (todo, salvo lo que consumió el
    excedente del pedido). Su excedente del pedido (spec #78) y su motivo los da `insumo`: no son
    montos, así que los ve quien abre el pedido."""

    insumo: InsumoDelPedido
    renglones: list[_RenglonEnPantalla]
    lotes: list[_LoteEnPantalla]
    sumas: _Sumas  # lo de todos sus renglones: su encabezado, su línea y «Todos los lotes»
    precio: Decimal | None
    importe: Decimal | None
    comparativo: object
    url_del_comparativo: str


def _sumas(renglones, llegado: dict, devuelto: dict) -> _Sumas:
    """Lo de `renglones` (los `RenglonDePedido` de un insumo del pedido), sumado."""
    en_opus = [
        Cantidad(r.comprometida, r.su_unidad).en_opus if r.unidad_de_compra_id else None
        for r in renglones
    ]
    return _Sumas(
        pedido=sum((r.comprometida for r in renglones), recepciones.CERO),
        en_opus=None if None in en_opus else sum(en_opus, recepciones.CERO),
        dejo_de_contar=sum((r.regresada for r in renglones), recepciones.CERO),
        regresado=sum((r.vuelta_al_origen for r in renglones), recepciones.CERO),
        recibido=sum((llegado.get(r.pk, recepciones.CERO) for r in renglones), recepciones.CERO),
        devuelto=sum((devuelto.get(r.pk, recepciones.CERO) for r in renglones), recepciones.CERO),
    )


def _insumo_en_pantalla(
    insumo: InsumoDelPedido,
    llegado: dict,
    devuelto: dict,
    *,
    ve_costos: bool,
    comparativo_del_item: comparativo.Comparativo | None,
) -> _InsumoEnPantalla:
    """`comparativo_del_item`, el de su item, solo para quien autoriza; si no, None."""

    def sumas(renglones) -> _Sumas:
        return _sumas(renglones, llegado, devuelto)

    lotes = [
        _LoteEnPantalla(
            lote=lote,
            partidas=[_PartidaEnPantalla(p, sumas(p.renglones)) for p in lote.partidas],
            sumas=sumas(lote.renglones),
        )
        for lote in insumo.lotes or ()
    ]
    return _InsumoEnPantalla(
        insumo=insumo,
        renglones=[_RenglonEnPantalla(r, sumas([r])) for r in insumo.renglones]
        if insumo.es_de_la_bolsa
        else [],
        lotes=lotes,
        sumas=sumas(insumo.renglones),
        precio=insumo.precio if ve_costos else None,
        importe=sum((r.subtotal for r in insumo.renglones), recepciones.CERO)
        if ve_costos
        else None,
        comparativo=_vista(comparativo_del_item, ve_costos)
        if comparativo_del_item is not None
        else None,
        url_del_comparativo=url_del_comparativo(insumo.item),
    )
