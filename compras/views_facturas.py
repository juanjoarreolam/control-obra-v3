"""Pantallas de facturas de los proveedores y la entrada del script de descarga.

«Facturas», la bandeja (General): la abre quien edita las compras previas en alguna obra y el
administrador (`acceso.FACTURAS`). Liga quien las edita en alguna obra; a qué pedidos, lo decide
`facturas.ligar` por la obra de cada uno. Marca «no es de pedido» y regresa a por ligar quien
liga en alguna obra; desliga solo quien liga en la obra del pedido. «Saltar» es una liga a la
siguiente que espera: no cambia nada. «Revisar estatus» en el SAT lo pulsa quien ve el detalle:
quien abre la bandeja. Cada quien ve en ella solo sus comprobantes (`bandeja.visibles`), y cada
acción busca el suyo entre ellos: uno que no ve da 404, como uno que no hay, para que la dirección
no sirva de atajo ni delate que existe. «Subir facturas», de todas las
empresas a la vez: del
administrador (`acceso.SUBEN_FACTURAS`), que no se reparte entre roles; se llega desde la bandeja.
Ahí mismo maneja el token del script. Con esa misma facultad ve, al pie de la bandeja, los
emisores sin registrar y abre su alta como proveedor («Registrar como proveedor»), aunque no edite
pedidos en ninguna obra.

La entrada del script (ADR 0025) sube como «Subir facturas», sin sesión: con el token en la
cabecera `Authorization: Bearer …`, y contesta en JSON.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from compras import acceso, cuadre, facturas, proveedores, token_del_script
from compras import bandeja as bandeja_de_facturas
from compras.forms import FormularioDeProveedor
from compras.models import (
    Comprobante,
    Empresa,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import enviados


def bandeja(request):
    """La bandeja de una empresa (`?empresa=`; sin ella, la primera), en una pestaña
    (`?pestana=`; sin ella, por ligar), con lo que ve quien mira (`bandeja.visibles`), de un
    proveedor (`?proveedor=`; sin él, o si no es uno del selector de esa empresa, de todos:
    `bandeja.proveedores_de`) y el detalle de una factura (`?factura=`; sin ella o si no está
    en la lista, la primera que espera y, si ninguna espera, la primera: `bandeja.primera`). 404
    si pide una factura que no ve."""
    quien = request.user
    liga = acceso.FACTURAS.exigir_en_alguna(quien)
    pedida = _factura_pedida(quien, request.GET.get("factura"))
    empresa = _empresa_pedida(list(Empresa.objects.all()), request.GET.get("empresa"))
    del_selector = bandeja_de_facturas.proveedores_de(quien, empresa) if empresa else []
    proveedor = _proveedor_pedido(del_selector, request.GET.get("proveedor"))
    pestana = bandeja_de_facturas.PESTANAS.get(request.GET.get("pestana", "por_ligar"))
    if pestana is None:
        raise Http404
    contexto = {
        "empresas": bandeja_de_facturas.empresas(quien, proveedor),
        "empresa": empresa,
        "pestana": pestana,
        "proveedores": del_selector,
        "proveedor": proveedor,
        # Lo que cada liga de la bandeja agrega a su dirección para conservar el filtro.
        "con_el_proveedor": _con_el_proveedor(proveedor),
        "ultima_corrida": token_del_script.ultima_corrida(),
        "sube": acceso.SUBEN_FACTURAS.en_alguna(quien),
        "liga": liga,  # en alguna obra: marca y regresa a por ligar
    }
    if contexto["sube"]:  # al pie, solo para quien sube: los emisores sin registrar
        contexto["sin_registrar"] = bandeja_de_facturas.sin_registrar()
    if contexto["sube"]:  # al pie, solo para el administrador: los proveedores por validar
        contexto["por_validar"] = list(proveedores.por_validar())

    if empresa is None:
        return render(request, "compras/facturas.html", contexto)

    # El aviso para compras: en las cuatro pestañas, aunque no haya comprobantes que mostrar. No
    # sigue el filtro: es de los proveedores de los que no llega nada.
    contexto["sin_comprobantes"] = bandeja_de_facturas.sin_comprobantes(quien, empresa)
    cuentas = bandeja_de_facturas.cuentas(quien, empresa, proveedor)
    contexto["pestanas"] = [(p, cuentas[p.clave]) for p in bandeja_de_facturas.PESTANAS.values()]
    comprobantes = bandeja_de_facturas.de(quien, empresa, pestana, proveedor)
    if not pestana.de_facturas:
        contexto["egresos_y_pagos"] = bandeja_de_facturas.egresos_y_pagos(quien, comprobantes)
        return render(request, "compras/facturas.html", contexto)

    lista = cuadre.con_sustituta(comprobantes)  # cada una, marcada si otra la sustituye
    elegida = next((f for f in lista if f.pk == pedida), bandeja_de_facturas.primera(lista))
    contexto |= {
        "facturas": lista,
        "elegida": elegida,
        "conceptos": list(elegida.conceptos.all()) if elegida else [],
    }
    if elegida is not None and elegida.situacion == SituacionDeLaFactura.POR_LIGAR:
        # Una cancelada en el SAT o sustituida ya no se liga: no se le proponen pedidos.
        contexto["propuestos"] = (
            None if cuadre.ya_no_cuenta(elegida) else facturas.propuestos(quien, elegida)
        )
        contexto["saltar"] = bandeja_de_facturas.siguiente(quien, elegida, proveedor)
    if elegida is not None and elegida.pedido_id:
        contexto["abre_el_pedido"] = acceso.PEDIDOS.abre(quien, elegida.pedido.obra)
        contexto["desliga"] = acceso.FACTURAS.edita(quien, elegida.pedido.obra)
    return render(request, "compras/facturas.html", contexto)


@require_POST
def ligar_factura(request, pk):
    """Liga la factura al pedido elegido (`pedido`) y pasa a la siguiente que espera de su
    empresa (`bandeja.siguiente`); si se rechaza, vuelve a ella con el motivo."""
    acceso.FACTURAS.exigir_en_alguna(request.user, envia=True)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    proveedor = _proveedor_enviado(request, factura)
    a_la_factura = _en_la_bandeja(factura, elegida=factura, proveedor=proveedor)
    pedido = enviados.elegido(Pedido.objects, request.POST.get("pedido"))
    if pedido is None:
        messages.error(request, "Elige el pedido al que se liga la factura.")
        return redirect(a_la_factura)
    try:
        facturas.ligar(request.user, factura, pedido)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect(a_la_factura)
    messages.success(request, f"Ligaste la factura {factura.folio_mostrado} al {pedido}.")
    siguiente = bandeja_de_facturas.siguiente(request.user, factura, proveedor)
    return redirect(_en_la_bandeja(factura, elegida=siguiente, proveedor=proveedor))


@require_POST
def marcar_factura(request, pk):
    """Marca la factura como «no es de pedido», sin motivo, y pasa a la siguiente que espera de su
    empresa (`bandeja.siguiente`); si se rechaza, vuelve a ella con el motivo. La marca quien liga
    en alguna obra."""
    acceso.FACTURAS.exigir_en_alguna(request.user, envia=True)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    proveedor = _proveedor_enviado(request, factura)
    try:
        facturas.marcar(request.user, factura)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
        return redirect(_en_la_bandeja(factura, elegida=factura, proveedor=proveedor))
    messages.success(
        request, f"Marcaste la factura {factura.folio_mostrado} como «no es de pedido»."
    )
    siguiente = bandeja_de_facturas.siguiente(request.user, factura, proveedor)
    return redirect(_en_la_bandeja(factura, elegida=siguiente, proveedor=proveedor))


@require_POST
def regresar_factura(request, pk):
    """Regresa a por ligar una factura marcada y vuelve a las que no son de pedido. La regresa
    quien liga en alguna obra."""
    acceso.FACTURAS.exigir_en_alguna(request.user, envia=True)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    proveedor = _proveedor_enviado(request, factura)
    try:
        facturas.regresar(request.user, factura)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Regresaste la factura {factura.folio_mostrado} a por ligar.")
    return redirect(_en_la_bandeja(factura, "no_son_de_pedido", proveedor=proveedor))


@require_POST
def desligar_factura(request, pk):
    """Desliga una factura de su pedido y vuelve a las ligadas. La desliga quien liga en la obra
    del pedido: 403 a otro."""
    acceso.FACTURAS.exigir_en_alguna(request.user, envia=True)
    factura = get_object_or_404(
        bandeja_de_facturas.visibles(request.user).select_related("pedido__obra"), pk=pk
    )
    if factura.pedido is not None:
        acceso.FACTURAS.exigir(request.user, factura.pedido.obra, envia=True)
    proveedor = _proveedor_enviado(request, factura)
    try:
        facturas.desligar(request.user, factura)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(
            request, f"Desligaste la factura {factura.folio_mostrado} del {factura.pedido}."
        )
    return redirect(_en_la_bandeja(factura, "ligadas", proveedor=proveedor))


@require_POST
def revisar_estatus_de_la_factura(request, pk):
    """Consulta al SAT, al momento, el estatus de la factura del detalle y el de su cadena de
    sustituciones (`facturas.revisar_estatus_con_su_cadena`), y vuelve a ella; el mensaje nombra
    las otras de la cadena («También se revisó A1…», «También se revisaron A1 y A3…»). Lo revisa
    quien abre la bandeja de facturas: quien ve el detalle."""
    acceso.FACTURAS.exigir_en_alguna(request.user)
    factura = get_object_or_404(
        bandeja_de_facturas.visibles(request.user).select_related("empresa"),
        pk=pk,
        tipo=TipoDeComprobante.FACTURA,
    )
    proveedor = _proveedor_enviado(request, factura)
    revision = facturas.revisar_estatus_con_su_cadena(factura)
    folio = factura.folio_mostrado
    if revision.respondidos == revision.comprobantes:
        estatus = f"Estatus de la factura {folio} en el SAT: {factura.estatus}."
        if revision.cadena:
            otras = _en_lista([f.folio_mostrado for f in revision.cadena])
            se_revisaron = "se revisó" if len(revision.cadena) == 1 else "se revisaron"
            estatus += f" También {se_revisaron} {otras}, de su cadena de sustituciones."
        messages.success(request, estatus)
    elif revision.respondidos:
        messages.error(
            request,
            f"El SAT respondió por {revision.respondidos} de las {revision.comprobantes} facturas "
            f"de la cadena de {folio}: las demás siguen como estaban.",
        )
    else:
        de_su_cadena = " y de su cadena" if revision.cadena else ""
        messages.error(
            request,
            f"El SAT no respondió: el estatus de la factura {folio}{de_su_cadena} sigue como "
            f"estaba ({factura.estatus}).",
        )
    return redirect(
        _en_la_bandeja(factura, _PESTANAS[factura.situacion], elegida=factura, proveedor=proveedor)
    )


def _en_lista(nombres: list[str]) -> str:
    """«A1», «A1 y A3», «A1, A3 y A4»."""
    return " y ".join(filter(None, [", ".join(nombres[:-1]), *nombres[-1:]]))


# La pestaña de la bandeja de cada situación (sin ella, por ligar).
_PESTANAS = {
    SituacionDeLaFactura.POR_LIGAR: "",
    SituacionDeLaFactura.LIGADA: "ligadas",
    SituacionDeLaFactura.NO_ES_DE_PEDIDO: "no_son_de_pedido",
}


def _en_la_bandeja(
    factura: Comprobante, pestana: str = "", elegida=None, proveedor: Proveedor | None = None
) -> str:
    """La bandeja de la empresa de `factura`, en `pestana` (sin ella, por ligar), con el filtro
    de `proveedor` (sin él, de todos) y el detalle de `elegida` (sin ella, de la primera que
    espera: `bandeja.primera`)."""
    url = f"{reverse('compras:facturas')}?empresa={factura.empresa_id}"
    if pestana:
        url += f"&pestana={pestana}"
    url += _con_el_proveedor(proveedor)
    if elegida is not None:
        url += f"&factura={elegida.pk}#detalle"
    return url


def _factura_pedida(quien, pedida: str | None) -> int | None:
    """El pk de la factura de `?factura=`; None si no pide ninguna. 404 si pide una que `quien` no
    ve (`bandeja.visibles`), igual que si no hay ninguna con ese pk o no es un número."""
    if not pedida:
        return None
    elegida = enviados.elegido(bandeja_de_facturas.visibles(quien), pedida)
    if elegida is None:
        raise Http404
    return elegida.pk


def _con_el_proveedor(proveedor: Proveedor | None) -> str:
    """Lo que lleva la dirección de la bandeja para conservar el filtro de `proveedor`."""
    return "" if proveedor is None else f"&proveedor={proveedor.pk}"


def _proveedor_pedido(del_selector: list[Proveedor], pedido: str | None) -> Proveedor | None:
    """El proveedor de `?proveedor=` si es uno del selector de la empresa (`del_selector`, de
    `bandeja.proveedores_de`); si no lo pide, si no es un número, si no hay ninguno con ese pk o
    si quien mira no ve nada suyo en esa empresa, None: «Todos», sin error."""
    return next((p for p in del_selector if str(p.pk) == pedido), None)


def _proveedor_enviado(request, factura: Comprobante) -> Proveedor | None:
    """El filtro con que se pulsó una acción del detalle de `factura` (`proveedor` en lo que
    envía), como lo lee la bandeja: para volver a ella con él."""
    del_selector = bandeja_de_facturas.proveedores_de(request.user, factura.empresa_id)
    return _proveedor_pedido(del_selector, request.POST.get("proveedor"))


def _empresa_pedida(empresas, pedida: str | None):
    """La empresa de `?empresa=`: la primera si no la pide; 404 si pide una que no hay."""
    if pedida is None:
        return empresas[0] if empresas else None
    empresa = next((e for e in empresas if str(e.pk) == pedida), None)
    if empresa is None:
        raise Http404
    return empresa


def subir_facturas(request):
    acceso.exigir_que_suba_facturas(request.user)
    resultados, error = None, ""
    if request.method == "POST":
        resultados, error = _subir(request.user, request)
    return _pantalla(request, resultados=resultados, error=error)


@require_POST
@never_cache  # el token nuevo se muestra una sola vez: que el navegador no guarde la página
def generar_token_del_script(request):
    acceso.exigir_que_suba_facturas(request.user)
    return _pantalla(request, token_nuevo=token_del_script.generar(request.user))


@require_POST
def revocar_token_del_script(request):
    acceso.exigir_que_suba_facturas(request.user)
    token_del_script.revocar(request.user)
    return redirect("compras:subir_facturas")


def _pantalla(request, **contexto):
    token = token_del_script.vigente()
    return render(
        request,
        "compras/subir_facturas.html",
        {
            "tope": facturas.COMPROBANTES_POR_SUBIDA,
            "token": token,
            "token_sirve": token is not None and token_del_script.sirve(token),
            **contexto,
        },
    )


def registrar_emisor(request, rfc):
    """El alta como proveedor de un emisor sin registrar, con el RFC y el nombre de su factura
    más reciente ya puestos. Es de quien ve los emisores sin registrar (`acceso.SUBEN_FACTURAS`),
    aunque no edite pedidos en ninguna obra. Si el nombre ya es de un proveedor sin RFC, no se
    rechaza: se le ofrece ponerle el RFC del emisor a ese proveedor (`ponerle_el_rfc` en lo que
    envía), sin dar de alta otro. Al darlo de alta o ponerle el RFC vuelve a la bandeja, donde
    sus facturas ya aparecen."""
    acceso.exigir_que_suba_facturas(request.user)
    emisor = next(iter(bandeja_de_facturas.sin_registrar(rfc)), None)
    if emisor is None:
        raise Http404
    form = FormularioDeProveedor(
        request.POST or None, initial={"nombre": emisor.nombre, "rfc": emisor.rfc}
    )
    sin_rfc = None
    if request.method == "POST" and form.is_valid():
        sin_rfc = proveedores.sin_rfc(form.cleaned_data["nombre"])
        try:
            if sin_rfc is None:
                proveedor = proveedores.dar_de_alta(
                    request.user,
                    form.cleaned_data["nombre"],
                    correo=form.cleaned_data["correo"],
                    rfc=form.cleaned_data["rfc"],
                )
                hecho = f"{proveedor} dado de alta."
            elif "ponerle_el_rfc" in request.POST:
                proveedores.ponerle_el_rfc(request.user, sin_rfc, emisor.rfc)
                hecho = f"{sin_rfc} ya tiene el RFC {emisor.rfc}."
            else:  # se le ofrece ponerle el RFC
                hecho = None
        except proveedores.ProveedorRechazado as error:
            form.add_error(error.campo, str(error))
        else:
            if hecho:
                messages.success(request, hecho)
                return redirect("compras:facturas")
    contexto = {"emisor": emisor, "form": form, "sin_rfc": sin_rfc}
    return render(request, "compras/registrar_emisor.html", contexto)


@csrf_exempt  # sin sesión ni cookie: su defensa es el token
@login_not_required
@require_POST
def entrada_del_script(request):
    """Sube como «Subir facturas», a nombre de quien generó el token. Sin token, o con uno que no
    es el vigente, 401 sin leer nada más. Si el almacenamiento falla, 503 con el motivo y sin
    guardar nada: el script reintenta la noche siguiente lo que no llega con 200. Un envío sin
    archivos es la prueba de «Revisar la instalación»: 400, con los RFC de las empresas de la
    app."""
    token = token_del_script.autenticar(_token_de(request))
    if token is None:
        respuesta = JsonResponse(
            {"error": "Falta el token del script o ya no sirve: no se subió nada."}, status=401
        )
        respuesta["WWW-Authenticate"] = "Bearer"
        return respuesta
    try:
        resultados, error = _subir(token.generado_por, request, por_el_script=True)
    except facturas.SubidaInterrumpida as interrupcion:
        return JsonResponse({"error": str(interrupcion)}, status=503)
    if error == _SIN_ARCHIVOS:
        rfcs = Empresa.objects.order_by("rfc").values_list("rfc", flat=True)
        return JsonResponse({"error": error, "empresas": list(rfcs)}, status=400)
    if error:
        return JsonResponse({"error": error}, status=400)
    return JsonResponse(
        {
            "resultados": [
                {
                    "archivo": r.archivo,
                    "que_paso": r.que_paso,
                    "motivo": r.motivo,
                    "uuid": r.comprobante.uuid if r.comprobante else None,
                }
                for r in resultados
            ]
        }
    )


def _token_de(request) -> str:
    esquema, _, token = request.headers.get("Authorization", "").partition(" ")
    return token.strip() if esquema.lower() == "bearer" else ""


_SIN_ARCHIVOS = "Elige al menos un XML o un ZIP."


def _subir(
    quien, request, *, por_el_script: bool = False
) -> tuple[list[facturas.Resultado] | None, str]:
    """Sube los archivos del campo `xml`: qué pasó con cada uno, o por qué no se subió nada."""
    elegidos = request.FILES.getlist("xml")
    if not elegidos:
        return None, _SIN_ARCHIVOS
    archivos = [(a.name, a) for a in elegidos]
    try:
        return facturas.subir(quien, archivos, por_el_script=por_el_script), ""
    except facturas.SubidaRechazada as rechazo:
        return None, str(rechazo)
