"""Pantallas de facturas de los proveedores y la entrada del script de descarga.

«Facturas», la bandeja (General): la abre quien edita las compras previas en alguna obra y el
administrador (`acceso.FACTURAS`). Liga quien las edita en alguna obra; a qué pedidos, lo decide
`facturas.ligar` por la obra de cada uno. Marca «no es de pedido» y regresa a por ligar quien
liga en alguna obra; desliga solo quien liga en la obra del pedido. «Saltar» es una liga a la
siguiente que espera: no cambia nada. «Revisar estatus» en el SAT lo pulsa quien ve el detalle:
quien abre la bandeja. Cada quien ve en ella solo sus comprobantes (`bandeja.visibles`), y cada
acción busca el suyo entre ellos: uno que no ve da 404, como uno que no hay, para que la dirección
no sirva de atajo ni delate que existe. Uno que salió de la app mientras la acción esperaba su
candado (su proveedor perdió la validación) también da 404 (`_404_si_salio_de_la_app`: ligar,
marcar, regresar y desligar). «Revisar estatus» no toma candado: si sale mientras se consulta el
SAT, la respuesta no se guarda (`facturas.revisar_estatus`) y vuelve a la bandeja, que ya no lo
tiene.
«Subir facturas», de todas las empresas a la vez: del administrador (`acceso.SUBEN_FACTURAS`),
que no se reparte entre roles; se llega desde la bandeja. Ahí mismo maneja el token del script.
Con esa misma facultad ve, al pie de la bandeja, los proveedores por validar, aunque no edite
pedidos en ninguna obra.

«Ligar facturas al pedido», una por pedido emitido o cerrado (`acceso.LIGAR_AL_PEDIDO`): la usa
quien liga en la obra del pedido; la ven en solo lectura, sin casillas ni botones, quien ve su
cuadre y el administrador sin rol en la obra. A quien abre la obra sin estar en esos casos, 403; un
pedido por autorizar, rechazado o cancelado, o de una obra donde quien mira no tiene rol (salvo el
administrador), 404: la dirección no delata pedidos de obras ajenas. Los montos del pedido solo
llegan a quien ve costos en su obra; las facturas, con sus importes y sus conceptos, a todos los que
la abren, como en la bandeja. Las candidatas son las que quien mira ve en la bandeja
(`facturas.candidatas`). A quien ve costos en la obra del pedido, cada candidata en pesos le dice
cómo quedaría la falta por facturar si se ligara sola, con los egresos que empezarían a restar
(«Con esta factura»: `facturas.con_cada_una`), y las candidatas van de la que la deja más cerca de
cero a la más lejana (`facturas.por_cercania`); a los demás, de la más antigua a la más reciente.
Las de otra moneda van al final. La selección viaja en la dirección: `marcada` y `desplegada`,
cada una repetida por factura; las que no son candidatas se ignoran.

La entrada del script (ADR 0025) sube como «Subir facturas», sin sesión: con el token en la
cabecera `Authorization: Bearer …`, y contesta en JSON. Un envío sin archivos es la pregunta del
script (ADR 0033): lo único que el token lee de la app, sin facturas, nombres ni importes.
"""

import functools
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from compras import (
    acceso,
    cuadre,
    facturas,
    insumo_del_pedido,
    lo_marcado,
    proveedores,
    tabla_de_la_comparacion,
    token_del_script,
)
from compras import bandeja as bandeja_de_facturas
from compras.insumo_del_pedido import InsumoDelPedido
from compras.models import (
    Comprobante,
    Empresa,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.permisos import puede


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


@dataclass(frozen=True)
class _Candidata:
    """Una candidata en la pantalla de ligar: si va marcada y desplegada, y la dirección que la
    despliega o la pliega sin tocar lo demás de la selección (`alternar`)."""

    factura: Comprobante
    marcada: bool
    desplegada: bool
    alternar: str
    # Su leyenda «Con esta factura», solo en pesos y a quien ve costos en la obra del pedido.
    con_esta: facturas.ConEstaFactura | None
    # Desplegada sin marcar (y en pesos), su comparación sola contra las ligadas, para su cuerpo.
    sola: tabla_de_la_comparacion.Sola | None = None


@dataclass(frozen=True)
class _LineaEnPantalla:
    """Una línea del pedido en la pantalla de ligar: lo que sigue pedido y lo emitido, en su
    unidad, y lo recibido neto (None si el pedido no tuvo recepciones); su precio y su importe sin
    IVA de lo que sigue pedido, solo a quien ve costos (None a los demás)."""

    clave: str
    sku: str
    descripcion: str
    unidad: str
    sigue_pedido: Decimal
    emitido: Decimal
    recibido: Decimal | None
    precio: Decimal | None
    importe: Decimal | None
    # Lo que dice de ella la comparación por línea (`tabla_de_la_comparacion`).
    comparada: tabla_de_la_comparacion.LineaEnLaTabla


def _en_pantalla(
    linea: InsumoDelPedido,
    *,
    tuvo_recepciones: bool,
    ve_costos: bool,
    comparada: tabla_de_la_comparacion.LineaEnLaTabla,
):
    return _LineaEnPantalla(
        clave=linea.clave,
        sku=linea.sku,
        descripcion=linea.descripcion,
        unidad=linea.unidad,
        sigue_pedido=linea.sigue_pedido,
        emitido=linea.emitido,
        recibido=linea.recibido_neto if tuvo_recepciones else None,
        precio=linea.precio if ve_costos else None,
        importe=linea.importe_que_sigue_pedido if ve_costos else None,
        comparada=comparada,
    )


@dataclass(frozen=True)
class _Pie:
    """El pie de las líneas: el del pedido entero, de lo que sigue pedido, como su página."""

    subtotal: Decimal
    iva: Decimal  # con el ajuste de IVA que le toca
    total: Decimal
    ajuste_de_iva: Decimal  # el que le toca a lo que sigue pedido (cero: no se dice)


@dataclass(frozen=True)
class _OtrasLigadas:
    """Las facturas del proveedor a la empresa ligadas a otros pedidos: `cuantas` en total, con
    folio y la dirección de la pantalla de su pedido las de las obras donde quien mira la abre
    (`a_la_vista`), y cuántas más en las obras donde no (`fuera`)."""

    cuantas: int
    a_la_vista: list[tuple[Comprobante, str]]
    fuera: int


def _otras_ligadas(quien, pedido: Pedido) -> _OtrasLigadas | None:
    """None si no hay ninguna: el renglón no sale."""
    otras = facturas.ligadas_a_otros_pedidos(pedido)
    if not otras:
        return None
    donde_abre = set(
        acceso.LIGAR_AL_PEDIDO.obras_donde_abre(quien)
        .filter(pk__in={f.pedido.obra_id for f in otras})
        .values_list("pk", flat=True)
    )
    a_la_vista = [
        (f, reverse("compras:ligar_facturas", args=[f.pedido_id]))
        for f in otras
        if f.pedido.obra_id in donde_abre
    ]
    return _OtrasLigadas(len(otras), a_la_vista, len(otras) - len(a_la_vista))


def _se_emitio(pedido: Pedido) -> Decimal | None:
    """El total con IVA de lo emitido, si lo que sigue pedido vale menos."""
    emitido = pedido.total_al_emitirlo
    return emitido if pedido.total < emitido else None


def ligar_facturas(request, pk):
    """«Ligar facturas al pedido»: su encabezado (con los montos, solo a quien ve costos en su
    obra), sus líneas (`insumo_del_pedido.lineas_de_varios`) con lo que sigue pedido y lo
    recibido y la comparación por línea de las marcadas (`tabla_de_la_comparacion`), sus
    candidatas (`facturas.candidatas`), plegadas salvo las desplegadas (a quien ve costos, con su
    leyenda «Con esta factura» y por cercanía; la desplegada sin marcar, con su comparación sola), y
    todas sus ligadas, también las que ya no cuentan. Con `?marcada=` y `?desplegada=`, la
    selección; con `?lineas=todas`, todas las líneas a la vista."""
    quien = request.user
    pedido, liga = _pedido_que_se_liga(quien, pk)
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    candidatas = facturas.candidatas(quien, pedido)
    # La leyenda y la cercanía salen de la falta por facturar, un monto del pedido: solo a quien
    # ve costos en su obra. A los demás, por antigüedad.
    con_cada_una = facturas.con_cada_una(pedido, candidatas) if ve_costos else {}
    if ve_costos:
        candidatas = facturas.por_cercania(candidatas, con_cada_una)
    # Las que no son candidatas no se pintan ni viajan en las ligas: solo se recorren candidatas.
    marcadas = set(enviados.enteros(request.GET.getlist("marcada")))
    desplegadas = set(enviados.enteros(request.GET.getlist("desplegada")))
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    lineas = _lineas_del_pedido(
        pedido, candidatas, marcadas, desplegadas, todas=_todas(request), ve_costos=ve_costos
    )
    solas = lineas["tabla"].solas
    contexto = {
        "pedido": pedido,
        "obra": obra,
        "liga": liga,
        "en_la_obra": puede(quien, Accion.VER_OBRA, obra),
        "abre_el_pedido": acceso.PEDIDOS.abre(quien, obra),
        # Los montos del pedido ni siquiera llegan a la plantilla de quien no ve costos.
        "cuadre": del_cuadre,
        "ligadas": del_cuadre.facturas if del_cuadre else cuadre.ligadas(pedido),
        "candidatas": [
            _Candidata(
                factura=f,
                marcada=f.pk in marcadas,
                desplegada=f.pk in desplegadas,
                alternar=_con_la_seleccion(
                    pedido, candidatas, marcadas, desplegadas.symmetric_difference({f.pk})
                ),
                con_esta=con_cada_una.get(f.pk),
                sola=solas.get(f.pk),
            )
            for f in candidatas
        ],
        "desplegadas": [f.pk for f in candidatas if f.pk in desplegadas],
        **lineas,
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(quien, pedido),
        # La suma de lo marcado y el botón, solo a quien liga (que ve costos en la obra).
        "lo_marcado": _lo_marcado(pedido, candidatas, marcadas, del_cuadre) if liga else None,
    }
    return render(request, "compras/ligar_facturas.html", contexto)


def marcadas_al_ligar(request, pk):
    """La respuesta parcial de las casillas de «Ligar facturas al pedido», que la pantalla pide
    con htmx al marcar o desmarcar: la suma de lo marcado y el texto del botón (`lo_marcado.de`)
    y la tabla de líneas con la comparación por línea (`tabla_de_la_comparacion`), calculadas con
    todas las marcadas juntas; el navegador solo las pinta. La tabla y las ligas que despliegan
    cada candidata (que llevan la selección) llegan fuera de su lugar (`hx-swap-oob`). Deja la
    selección en la dirección (`HX-Replace-Url`). Solo a quien liga en la obra del pedido: 403 a
    quien solo la ve, como a las demás acciones de la pantalla."""
    quien = request.user
    pedido, _ = _pedido_que_se_liga(quien, pk, envia=True)
    ve_costos = puede(quien, Accion.VER_COSTOS, pedido.obra)
    candidatas = facturas.candidatas(quien, pedido)
    marcadas = set(enviados.enteros(request.GET.getlist("marcada")))
    desplegadas = set(enviados.enteros(request.GET.getlist("desplegada")))
    todas = _todas(request)
    respuesta = render(
        request,
        "compras/_marcadas_al_ligar.html",
        {
            "pedido": pedido,
            "lo_marcado": _lo_marcado(pedido, candidatas, marcadas),
            **_lineas_del_pedido(
                pedido, candidatas, marcadas, desplegadas, todas=todas, ve_costos=ve_costos
            ),
            "desplegar": [
                (
                    f.pk,
                    f.pk in desplegadas,
                    _con_la_seleccion(
                        pedido, candidatas, marcadas, desplegadas.symmetric_difference({f.pk})
                    ),
                )
                for f in candidatas
            ],
        },
    )
    respuesta["HX-Replace-Url"] = _con_la_seleccion(
        pedido, candidatas, marcadas, desplegadas, todas=todas
    )
    return respuesta


def _todas(request) -> bool:
    """Si se pidieron todas las líneas a la vista («Ver las N líneas del pedido»)."""
    return request.GET.get("lineas") == "todas"


def _lineas_del_pedido(
    pedido: Pedido,
    candidatas: list[Comprobante],
    marcadas: set[int],
    desplegadas: set[int],
    *,
    todas: bool,
    ve_costos: bool,
) -> dict:
    """Lo que pinta la tabla de líneas (`compras/_lineas_del_pedido.html`): cada línea con lo que
    dice de ella la comparación por línea, el pie del pedido entero, si tuvo recepciones y la
    liga «Ver las N líneas del pedido»."""
    conjunto, solas = tabla_de_la_comparacion.comparar(pedido, candidatas, marcadas, desplegadas)
    tabla = tabla_de_la_comparacion.de(conjunto, solas, todas=todas, ve_costos=ve_costos)
    # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
    tuvo_recepciones = conjunto.tuvo_recepciones
    return {
        "tabla": tabla,
        "tuvo_recepciones": tuvo_recepciones,
        "lineas": [
            _en_pantalla(
                linea.linea,
                tuvo_recepciones=tuvo_recepciones,
                ve_costos=ve_costos,
                comparada=comparada,
            )
            for linea, comparada in zip(conjunto.lineas, tabla.lineas, strict=True)
        ],
        "pie": _Pie(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)
        if ve_costos
        else None,
        "ver_todas": None
        if tabla.todas
        else _con_la_seleccion(pedido, candidatas, marcadas, desplegadas, todas=True),
    }


def _pedido_que_se_liga(quien, pk, *, envia: bool = False) -> tuple[Pedido, bool]:
    """El pedido emitido o cerrado de «Ligar facturas al pedido» y si `quien` liga en su obra. 404
    si no lo hay, o si quien mira no abre la pantalla y no tiene rol en la obra; 403 a quien tiene
    rol y no la abre, y, con `envia` (las acciones), a quien no liga (`acceso.LIGAR_AL_PEDIDO`)."""
    pedido = get_object_or_404(
        Pedido.objects.select_related("obra", "proveedor", "empresa")
        .prefetch_related("renglones")
        .filter(estado__in=facturas.PEDIDOS_QUE_SE_LIGAN),
        pk=pk,
    )
    obra = pedido.obra
    if not acceso.LIGAR_AL_PEDIDO.abre(quien, obra) and not puede(quien, Accion.VER_OBRA, obra):
        raise Http404  # sin rol en la obra: como si no existiera
    return pedido, acceso.LIGAR_AL_PEDIDO.exigir(quien, obra, envia=envia)


def _lo_marcado(
    pedido: Pedido,
    candidatas: list[Comprobante],
    marcadas: set[int],
    del_cuadre: cuadre.Cuadre | None = None,
) -> lo_marcado.LoMarcado | None:
    """Cómo quedaría `pedido` con las candidatas marcadas (None si no hay ninguna), con lo
    recibido de su cuadre (el de `del_cuadre`, si ya se leyó) y si tuvo recepciones."""
    elegidas = [f for f in candidatas if f.pk in marcadas]
    if not elegidas:
        return None
    del_cuadre = del_cuadre or cuadre.de(pedido)
    return lo_marcado.de(
        pedido,
        elegidas,
        recibido=del_cuadre.recibido,
        tuvo_recepciones=insumo_del_pedido.lineas_de_varios([pedido])[pedido.pk].tuvo_recepciones,
    )


def _con_la_seleccion(
    pedido: Pedido,
    candidatas: list[Comprobante],
    marcadas: set[int],
    desplegadas: set[int],
    *,
    todas: bool = False,
) -> str:
    """La pantalla de ligar de `pedido` con esta selección, en el orden de las candidatas; con
    `todas`, con todas las líneas a la vista."""
    pares = [("marcada", f.pk) for f in candidatas if f.pk in marcadas] + [
        ("desplegada", f.pk) for f in candidatas if f.pk in desplegadas
    ]
    if todas:
        pares.append(("lineas", "todas"))
    url = reverse("compras:ligar_facturas", args=[pedido.pk])
    return f"{url}?{urlencode(pares)}" if pares else url


def _404_si_salio_de_la_app(accion):
    """La acción sobre un comprobante que salió de la app mientras esperaba su candado
    (`facturas` ya no lo encuentra al tomarlo: su proveedor perdió la validación) contesta 404,
    como uno que no hay, y no 500. Para las que lo toman: ligar, marcar, regresar y desligar."""

    @functools.wraps(accion)
    def envuelta(request, pk):
        try:
            return accion(request, pk)
        except Comprobante.DoesNotExist:
            raise Http404 from None

    return envuelta


@require_POST
@_404_si_salio_de_la_app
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
@_404_si_salio_de_la_app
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
@_404_si_salio_de_la_app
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
@_404_si_salio_de_la_app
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
    del_selector = bandeja_de_facturas.proveedores_de(request.user, factura.empresa)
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


@csrf_exempt  # sin sesión ni cookie: su defensa es el token
@login_not_required
@require_POST
def entrada_del_script(request):
    """Sube como «Subir facturas», a nombre de quien generó el token. Sin token, o con uno que no
    es el vigente, 401 sin leer nada más. Si el almacenamiento falla o no alcanza turno
    (`archivos.turno`), 503 con el motivo y sin guardar nada: el script reintenta la noche siguiente
    lo que no llega con 200. Una petición cortada por tardada (`config.cortes`) también es 503, y lo
    ya confirmado se queda: al reintentarlo sale como repetido. Un envío sin
    archivos es la pregunta con que el script empieza cada subida, y la prueba de «Revisar la
    instalación»: 400, con lo que el script puede leer de la app (`_lo_que_lee_el_script`), sin
    guardar ni anotar nada más que el uso del token."""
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
        return JsonResponse({"error": error, **_lo_que_lee_el_script()}, status=400)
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


def _lo_que_lee_el_script() -> dict[str, list]:
    """Los RFC de las empresas de la app; los pares (RFC de la empresa, RFC del proveedor) de los
    que el script sube comprobantes (`proveedores.pares_permitidos`), y los UUID de los
    comprobantes que la app guarda, para que vuelva a evaluar lo que dio por entregado y la app ya
    no tiene (ADR 0033). Cada lista en orden."""
    return {
        "empresas": sorted(Empresa.objects.values_list("rfc", flat=True)),
        "pares": [list(par) for par in proveedores.pares_permitidos()],
        # En mayúsculas, como el lector los lee del timbre.
        "uuids": sorted(Comprobante.objects.values_list("uuid", flat=True)),
    }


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
