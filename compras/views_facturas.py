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
cada una repetida por factura; las que no son candidatas se ignoran. A quien liga, cada línea trae
los conceptos de las ligadas y de las marcadas que caen en ella (`comparacion_por_linea`) y sus
«Tomar <número> como SKU», y al pie van los conceptos «no está en el pedido», cada uno con la lista
de las líneas sin SKU. Pulsar «Tomar» repinta la pantalla con `?tomar=<concepto>&en=<línea>`,
que pide confirmarlo con su aviso; confirmar es otra petición (`tomar_sku`: `tomar_el_sku.tomar`,
que toma el candado del pedido) y vuelve con la selección.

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
    comparacion_por_linea,
    cuadre,
    facturas,
    pedidos,
    proveedores,
    skus,
    token_del_script,
    tomar_el_sku,
)
from compras import bandeja as bandeja_de_facturas
from compras.comparacion_por_linea import ConceptoComparado, Pareja, PorQue
from compras.insumo_del_pedido import InsumoDelPedido, lineas_de_varios
from compras.models import (
    TOPE_DEL_SKU,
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
    # Con las marcadas, a quien liga: sus conceptos de la factura y sus «Tomar … como SKU».
    comparada: "_LineaConTomar | None" = None


def _en_pantalla(
    linea: InsumoDelPedido, *, tuvo_recepciones: bool, ve_costos: bool, comparada=None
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
    recibido, sus candidatas (`facturas.candidatas`), plegadas salvo las desplegadas (a quien ve
    costos, con su leyenda «Con esta factura» y por cercanía), y todas sus ligadas, también las que
    ya no cuentan. Con `?marcada=` y `?desplegada=`, la selección."""
    quien = request.user
    pedido = _el_pedido_para_ligar(quien, pk)
    obra = pedido.obra
    liga = acceso.LIGAR_AL_PEDIDO.exigir(quien, obra)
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
    del_pedido = lineas_de_varios([pedido])[pedido.pk]
    # «Tomar <número> como SKU», solo a quien liga: la comparación de las marcadas.
    tomar = (
        _tomar_en_pantalla(pedido, candidatas, marcadas, desplegadas, request.GET) if liga else None
    )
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
            )
            for f in candidatas
        ],
        "desplegadas": [f.pk for f in candidatas if f.pk in desplegadas],
        # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
        "tuvo_recepciones": del_pedido.tuvo_recepciones,
        "lineas": [
            _en_pantalla(
                linea,
                tuvo_recepciones=del_pedido.tuvo_recepciones,
                ve_costos=ve_costos,
                comparada=tomar.lineas.get(linea.clave) if tomar else None,
            )
            for linea in del_pedido.lineas
        ],
        "tomar": tomar,
        "pie": _Pie(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)
        if ve_costos
        else None,
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(quien, pedido),
    }
    return render(request, "compras/ligar_facturas.html", contexto)


def _el_pedido_para_ligar(quien, pk) -> Pedido:
    """El pedido emitido o cerrado de la pantalla de ligar. 404 si no hay o si `quien` no la abre
    y no tiene rol en su obra: como si no existiera."""
    pedido = get_object_or_404(
        Pedido.objects.select_related("obra", "proveedor", "empresa")
        .prefetch_related("renglones")
        .filter(estado__in=facturas.PEDIDOS_QUE_SE_LIGAN),
        pk=pk,
    )
    obra = pedido.obra
    if not acceso.LIGAR_AL_PEDIDO.abre(quien, obra) and not puede(quien, Accion.VER_OBRA, obra):
        raise Http404
    return pedido


def _con_la_seleccion(
    pedido: Pedido, candidatas: list[Comprobante], marcadas: set[int], desplegadas: set[int]
) -> str:
    """La pantalla de ligar de `pedido` con esta selección, en el orden de las candidatas."""
    return _en_la_pantalla(pedido, _seleccion(candidatas, marcadas, desplegadas))


def _seleccion(
    candidatas: list[Comprobante], marcadas: set[int], desplegadas: set[int]
) -> list[tuple[str, int]]:
    """Los pares de la dirección de la selección, en el orden de las candidatas."""
    return [("marcada", f.pk) for f in candidatas if f.pk in marcadas] + [
        ("desplegada", f.pk) for f in candidatas if f.pk in desplegadas
    ]


def _en_la_pantalla(pedido: Pedido, pares: list[tuple[str, object]]) -> str:
    """La pantalla de ligar de `pedido` con esos pares en la dirección."""
    url = reverse("compras:ligar_facturas", args=[pedido.pk])
    return f"{url}?{urlencode(pares)}" if pares else url


# «Tomar <número> como SKU» (ticket #145).

# Lo que dice la pantalla cuando, al repintarse, sus cifras ya no son las que se leyeron: la
# comparación, las leyendas y el orden de las candidatas se recalcularon.
CIFRAS_CAMBIARON = "las cifras cambiaron: se reordenaron las candidatas"

# Por qué no se ofrece «Tomar».
_PASA_DEL_TOPE = (
    f"El número de identificación pasa de {TOPE_DEL_SKU} caracteres, el tope del SKU: no se toma."
)
_YA_TIENE_SKU = "La línea ya tiene SKU: no se toma otro."
_TODAS_CON_SKU = "Todas las líneas del pedido ya tienen SKU: no se toma."


@dataclass(frozen=True)
class _Tomar:
    """Un «Tomar <número> como SKU» de una línea: la pantalla con la selección que lo confirma."""

    numero: str
    url: str


@dataclass(frozen=True)
class _LineaConTomar:
    """Una línea en la comparación de las marcadas: los conceptos que caen en ella (de las
    ligadas y de las marcadas, en orden), lo ya facturado sin IVA, cuántos le traen las marcadas,
    un «Tomar» por cada número de identificación distinto de los que le traen por otra regla que
    el SKU, y por qué no se ofrece alguno ("" si no hay por qué)."""

    conceptos: tuple[ConceptoComparado, ...]
    ya_facturado: Decimal
    de_las_marcadas: int
    tomar: tuple[_Tomar, ...]
    motivo: str


@dataclass(frozen=True)
class _NoEstaConTomar:
    """Un concepto de una marcada que no está en el pedido, con el número que se ofrece tomar como
    SKU de una línea sin SKU ("" si no se ofrece) y por qué no ("" si no hay por qué)."""

    concepto: ConceptoComparado
    numero: str
    motivo: str


@dataclass(frozen=True)
class _PorConfirmar:
    """El «Tomar» que se pulsó, antes de confirmarlo: el número, la línea y si es de la bolsa (el
    aviso cambia: ahí no se recuerda)."""

    numero: str
    clave: str
    descripcion: str
    de_la_bolsa: bool
    cancelar: str


@dataclass(frozen=True)
class _TomarEnPantalla:
    lineas: dict[str, _LineaConTomar]  # por la clave de la línea
    no_estan: tuple[_NoEstaConTomar, ...]
    sin_sku: tuple[tuple[str, str], ...]  # las líneas sin SKU: (clave, descripción)
    seleccion: list[tuple[str, int]]  # los pares de la dirección, para los formularios
    por_confirmar: _PorConfirmar | None


def _tomar_en_pantalla(
    pedido: Pedido, candidatas: list[Comprobante], marcadas: set[int], desplegadas: set[int], get
) -> _TomarEnPantalla:
    """La comparación de las marcadas (`comparacion_por_linea`) con sus «Tomar … como SKU»: en la
    línea sin SKU que recibe un concepto por otra regla que el SKU, uno por número distinto, y en
    cada concepto «no está en el pedido», con la lista de las líneas sin SKU. No se ofrece con un
    número de más de `TOPE_DEL_SKU` caracteres ni en una línea con SKU, y se dice por qué. Con
    `?tomar=<concepto>&en=<línea>` de uno que se ofrece, el que se va a confirmar."""
    seleccion = _seleccion(candidatas, marcadas, desplegadas)
    comparacion = comparacion_por_linea.de(pedido, [f.pk for f in candidatas if f.pk in marcadas])
    ofrecidos: dict[tuple[int, str], str] = {}  # (concepto, línea): el número

    def confirmar(concepto: ConceptoComparado, clave: str) -> str:
        pares = [*seleccion, ("tomar", concepto.concepto.pk), ("en", clave)]
        return f"{_en_la_pantalla(pedido, pares)}#tomar-sku"

    lineas = {}
    for linea in comparacion.lineas:
        clave = linea.linea.clave
        de_otra_regla = [
            c
            for c in linea.conceptos_de_esta_factura
            if c.pareja == Pareja.LINEA and c.por_que != PorQue.SKU and skus.limpio(c.numero)
        ]
        tomar: dict[str, _Tomar] = {}
        motivo = _YA_TIENE_SKU if de_otra_regla and linea.sku else ""
        for concepto in de_otra_regla if not linea.sku else ():
            numero = skus.limpio(concepto.numero)
            if len(numero) > TOPE_DEL_SKU:
                motivo = _PASA_DEL_TOPE
            elif numero not in tomar:
                tomar[numero] = _Tomar(numero, confirmar(concepto, clave))
                ofrecidos[(concepto.concepto.pk, clave)] = numero
        lineas[clave] = _LineaConTomar(
            conceptos=linea.conceptos,
            ya_facturado=linea.ya_facturado.importe,
            de_las_marcadas=len(linea.conceptos_de_esta_factura),
            tomar=tuple(tomar.values()),
            motivo=motivo,
        )
    sin_sku = tuple((x.linea.clave, x.descripcion) for x in comparacion.lineas if not x.sku)
    no_estan = []
    for concepto in comparacion.no_estan_en_el_pedido:
        numero, motivo = skus.limpio(concepto.numero), ""
        if len(numero) > TOPE_DEL_SKU:
            numero, motivo = "", _PASA_DEL_TOPE
        elif numero and not sin_sku:
            numero, motivo = "", _TODAS_CON_SKU
        for clave, _ in sin_sku if numero else ():
            ofrecidos[(concepto.concepto.pk, clave)] = numero
        no_estan.append(_NoEstaConTomar(concepto, numero, motivo))
    return _TomarEnPantalla(
        lineas=lineas,
        no_estan=tuple(no_estan),
        sin_sku=sin_sku,
        seleccion=seleccion,
        por_confirmar=_por_confirmar(pedido, comparacion, ofrecidos, seleccion, get),
    )


def _por_confirmar(pedido, comparacion, ofrecidos, seleccion, get) -> _PorConfirmar | None:
    """El «Tomar» de `?tomar=` y `?en=`, si es uno de los que se ofrecen; si no, ninguno."""
    clave = get.get("en", "")
    numero = ofrecidos.get((enviados.entero(get.get("tomar")), clave))
    if not numero:
        return None
    linea = next(x.linea for x in comparacion.lineas if x.linea.clave == clave)
    return _PorConfirmar(
        numero, clave, linea.descripcion, linea.es_de_la_bolsa, _en_la_pantalla(pedido, seleccion)
    )


@require_POST
def tomar_sku(request, pk):
    """Toma como SKU de una línea del pedido (`insumo`: su clave) el número de identificación de
    un concepto de la factura (`sku`), con `tomar_el_sku.tomar`, y vuelve a la pantalla de
    ligar con la selección (`marcada` y `desplegada`). Lo toma quien liga en la obra del pedido:
    a quien solo la abre, 403; a quien no la abre ni tiene rol en la obra, 404, como la pantalla.
    El mensaje es el de la corrección de SKU de hoy; si cambió la pareja de un concepto de una
    ligada, lo avisa."""
    quien = request.user
    pedido = _el_pedido_para_ligar(quien, pk)
    acceso.LIGAR_AL_PEDIDO.exigir(quien, pedido.obra, envia=True)
    pares = [("marcada", m) for m in enviados.enteros(request.POST.getlist("marcada"))] + [
        ("desplegada", d) for d in enviados.enteros(request.POST.getlist("desplegada"))
    ]
    try:
        tomado = tomar_el_sku.tomar(
            quien, pedido, request.POST.get("insumo", ""), request.POST.get("sku", "")
        )
    except pedidos.PedidoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        correccion = tomado.correccion
        messages.success(
            request,
            f"SKU de «{correccion.descripcion}» corregido: {correccion.nuevo or pedidos.SIN_SKU}.",
        )
        if tomado.cambiaron:
            folios = _en_lista([f.folio_mostrado for f in tomado.cambiaron])
            de_la = "la ligada" if len(tomado.cambiaron) == 1 else "las ligadas"
            messages.warning(
                request,
                f"Con el SKU nuevo cambió la pareja de un concepto de {de_la} {folios}: "
                f"{CIFRAS_CAMBIARON}.",
            )
    return redirect(_en_la_pantalla(pedido, pares))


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
