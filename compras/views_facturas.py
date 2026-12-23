"""Pantallas de facturas de los proveedores y la entrada del script de descarga.

«Facturas», la bandeja (General): la abre quien edita las compras previas en alguna obra y el
administrador (`acceso.FACTURAS`). Se liga desde su pestaña «Pedidos por facturar», eligiendo el
pedido; la tabla «Pedidos a {proveedor}» del detalle de una factura por ligar enlaza a cada pedido
en esa pestaña, con esa factura marcada, desplegada y resaltada; seguir el enlace no liga nada.
Marca «no es de pedido» y regresa a por ligar quien liga en alguna obra. «Ligadas» ya no desliga:
enlaza a la pestaña con su pedido elegido, a quien lo abre ahí.
«Saltar» es una liga a la siguiente que espera: no cambia nada.
«Pedidos por facturar» va en dos columnas, como «Por ligar»: la lista de pedidos, por el número
de su folio, y el pedido elegido (`?pedido=`), con su encabezado compacto, sus facturas por ligar
(las candidatas de hoy en el orden de hoy, de corrido, cada una con su casilla y «Ver sus
conceptos») y sus ligadas (`_lado_derecho`). La selección (`marcada`, `desplegada` y
`resaltada`, y `barra=desplegada` con la barra desplegada) va en la dirección; sin JavaScript,
«Comparar las marcadas» vuelve a la pestaña con ella. La barra de lo marcado (`_barra`) lleva,
desplegada, los pares de la comparación por línea de las marcadas juntas
(`tabla_de_la_comparacion.pares`). Lo abre quien abre la bandeja y, en la obra del pedido,
`acceso.LIGAR_AL_PEDIDO`; lo usa completo quien liga ahí, y los demás, para comparar, sin
Desligar. Uno de otra empresa, que no está emitido ni cerrado o que quien mira no ve, 404.
Las acciones del pedido elegido viven bajo el pedido y vuelven a la pestaña con él elegido y el
filtro por proveedor con que se pulsaron: Desligar, con lo que quedó; ligar (el envío de la barra a
`ligar_facturas`), sin la selección y con el mensaje; su rechazo pinta la pestaña sin redirigir,
con la selección, la barra y el motivo de cada factura (`_la_pestana_rechazada`); su segundo
envío, con el aviso; «Revisar estatus» y «Tomar … como SKU», con la selección y la barra plegada o
desplegada (`?barra=`), como estaba. La dirección de la pantalla vieja «Ligar facturas al pedido»
(`/pedidos/<pk>/facturas/`, GET) lleva a la pestaña con el pedido elegido y la selección que
traía (ticket #161).
«Revisar estatus» en el SAT lo pulsa quien ve el detalle: quien abre la bandeja. Cada quien ve en
ella solo sus comprobantes (`bandeja.visibles`), y cada acción busca el suyo entre ellos: uno que
no ve da 404, como uno que no hay, para que la dirección
no sirva de atajo ni delate que existe. Uno que salió de la app mientras la acción esperaba su
candado (su proveedor perdió la validación) también da 404 (`_404_si_salio_de_la_app`: marcar,
regresar y desligar). «Revisar estatus» no toma candado: si sale mientras se consulta el
SAT, la respuesta no se guarda (`facturas.revisar_estatus`) y vuelve a la bandeja, que ya no lo
tiene.
«Sacar de la app» (`sacar_comprobante`), también del administrador: un comprobante que no debió
entrar, con su motivo (`sacar_comprobantes`); se llega desde el detalle de una factura y desde
cada renglón de la pestaña de egresos y complementos de pago.
«Subir facturas», de todas las empresas a la vez: del administrador (`acceso.SUBEN_FACTURAS`),
que no se reparte entre roles; se llega desde la bandeja. Ahí mismo maneja el token del script.
Con esa misma facultad ve, al pie de la bandeja, los proveedores por validar, aunque no edite
pedidos en ninguna obra.

Las acciones del pedido (`acceso.LIGAR_AL_PEDIDO`): las usa quien liga en la obra del pedido; a
quien abre la obra sin ligar ahí, 403; un pedido por autorizar, rechazado o cancelado, o de una
obra donde quien mira no tiene rol (salvo el administrador), 404: la dirección no delata pedidos
de obras ajenas. Quien liga liga las marcadas de un golpe (`facturas.ligar_varias`): el
formulario de las casillas lleva la selección, la huella de las cifras que se leyó al pintar y el
token del registro común de formularios ya enviados (`cuentas.doble_envio`, ADR 0032), así que su
segundo envío no liga nada. El botón de ligar lleva consigo las marcadas con que se pintó
(`del_boton`): si las casillas que llegan no son esas (se marcó o se desmarcó sin que nada lo
repintara: sin JavaScript, o con la respuesta parcial fallida o en camino), no se liga ninguna y
la pestaña se repinta con la selección que llegó; nunca se liga un conjunto distinto del que
decía. Enter en una casilla envía el formulario con su primer botón, que no se ve y compara:
tampoco liga. Desligar no se protege contra el doble envío (ADR 0032): el segundo dice que ya no
está ligada a este pedido. «Revisar estatus de las marcadas» consulta al SAT sin transacción,
candados ni turno. «Tomar … como SKU» (`tomar_sku`: `tomar_el_sku.tomar`, que toma el candado
del pedido) se pide confirmar dentro del par de la barra.

La entrada del script (ADR 0025) sube como «Subir facturas», sin sesión: con el token en la
cabecera `Authorization: Bearer …`, y contesta en JSON. Un envío sin archivos es la pregunta del
script (ADR 0033): lo único que el token lee de la app, sin facturas, nombres ni importes.
"""

import functools
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from cfdi.estatus import SatOcupado
from compras import (
    acceso,
    comparacion_por_linea,
    cuadre,
    facturas,
    lo_marcado,
    lo_que_tiene_el_pedido,
    pedidos,
    proveedores,
    sacar_comprobantes,
    skus,
    tabla_de_la_comparacion,
    token_del_script,
    tomar_el_sku,
)
from compras import bandeja as bandeja_de_facturas
from compras.comparacion_por_linea import Comparacion, Pareja, PorQue
from compras.models import (
    TOPE_DEL_SKU,
    Comprobante,
    Empresa,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from cuentas import doble_envio, enviados
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from cuentas.permisos import puede
from cuentas.pesos import pesos


def bandeja(request):
    """La bandeja de una empresa (`?empresa=`; sin ella, la primera), en una pestaña
    (`?pestana=`; sin ella, la de pedidos por facturar), con lo que ve quien mira
    (`bandeja.visibles`), de un proveedor (`?proveedor=`; sin él, o si no es uno del selector de
    esa empresa, de todos: `bandeja.proveedores_de`) y el detalle de una factura (`?factura=`;
    sin ella o si no está en la lista, la primera que espera y, si ninguna espera, la primera:
    `bandeja.primera`). 404 si pide una factura que no ve. La de pedidos por facturar lista
    pedidos (`bandeja.pedidos_por_facturar`), no comprobantes, y a su lado el pedido elegido
    (`?pedido=`; sin él, el primero: `_pestana_de_pedidos`), con los mensajes de la petición en
    su lado derecho."""
    return _bandeja(request, request.GET)


def _bandeja(request, pedida, *, al_ligar: "_AlLigar | None" = None):
    """La bandeja que pide `pedida` (la dirección, `request.GET`, o lo que la arma desde el envío
    rechazado de ligar: `_la_pestana_rechazada`), con `al_ligar` en el lado derecho del pedido
    elegido, si se rechazó ligar desde su barra."""
    quien = request.user
    liga = acceso.FACTURAS.exigir_en_alguna(quien)
    factura_pedida = _factura_pedida(quien, pedida.get("factura"))
    empresa = _empresa_pedida(list(Empresa.objects.all()), pedida.get("empresa"))
    del_selector = bandeja_de_facturas.proveedores_de(quien, empresa) if empresa else []
    proveedor = _proveedor_pedido(del_selector, pedida.get("proveedor"))
    pestana = bandeja_de_facturas.PESTANAS.get(
        pedida.get("pestana", bandeja_de_facturas.PEDIDOS_POR_FACTURAR.clave)
    )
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

    # El aviso para compras: en las cinco pestañas, aunque no haya comprobantes que mostrar. No
    # sigue el filtro: es de los proveedores de los que no llega nada.
    contexto["sin_comprobantes"] = bandeja_de_facturas.sin_comprobantes(quien, empresa)
    # La pestaña de pedidos y su contador son los mismos pedidos: en ella se leen una vez.
    filas = (
        bandeja_de_facturas.pedidos_por_facturar(quien, empresa, proveedor)
        if pestana.de_pedidos
        else None
    )
    cuentas = bandeja_de_facturas.cuentas(quien, empresa, proveedor, pedidos_por_facturar=filas)
    contexto["pestanas"] = [(p, cuentas[p.clave]) for p in bandeja_de_facturas.PESTANAS.values()]
    if pestana.de_pedidos:
        contexto |= _pestana_de_pedidos(quien, empresa, proveedor, filas, pedida, al_ligar=al_ligar)
        return render(request, "compras/facturas.html", contexto)

    comprobantes = bandeja_de_facturas.de(quien, empresa, pestana, proveedor)
    if not pestana.de_facturas:
        contexto["egresos_y_pagos"] = bandeja_de_facturas.egresos_y_pagos(quien, comprobantes)
        return render(request, "compras/facturas.html", contexto)

    # Cada una, marcada si otra la sustituye, y con lo de los pagos que la nombran: de una que no
    # está ligada, la bandeja dice que ya tiene pagos, y su detalle, dónde cuentan.
    lista = cuadre.con_sus_pagos(cuadre.con_sustituta(comprobantes))
    elegida = next((f for f in lista if f.pk == factura_pedida), bandeja_de_facturas.primera(lista))
    contexto |= {
        "facturas": lista,
        "elegida": elegida,
        "conceptos": list(elegida.conceptos.all()) if elegida else [],
    }
    if elegida is not None and elegida.situacion == SituacionDeLaFactura.POR_LIGAR:
        # Una cancelada en el SAT, sustituida o que el SAT no encuentra no se liga: no se le
        # proponen pedidos.
        propuestos = None if cuadre.ya_no_cuenta(elegida) else facturas.propuestos(quien, elegida)
        contexto["propuestos"] = propuestos
        if propuestos is not None:
            # Cada uno enlaza a la pestaña de pedidos, con él elegido y esta factura a la vista.
            contexto["a_la_pestana"] = [
                (p, _a_la_pestana(p.pedido, elegida, proveedor)) for p in propuestos.pedidos
            ]
        contexto["saltar"] = bandeja_de_facturas.siguiente(quien, elegida, proveedor)
        # La que dice sustituir a una ligada y no se ligó sola, con la razón.
        contexto["no_se_liga_sola"] = facturas.por_que_no_se_liga_sola(quien, elegida)
    if elegida is not None and elegida.pagos_que_la_nombran and not elegida.pedido_id:
        contexto["donde_cuentan_sus_pagos"] = _donde_cuentan_sus_pagos(quien, elegida)
    if elegida is not None and elegida.pedido_id:
        contexto["abre_el_pedido"] = acceso.PEDIDOS.abre(quien, elegida.pedido.obra)
        # Desligar vive en «Pedidos por facturar»: «Ligadas» enlaza a su pedido ahí, con el filtro
        # por proveedor, a quien lo abre.
        contexto["ligada_en_la_pestana"] = (
            en_la_pestana(elegida.pedido, proveedor)
            if acceso.LIGAR_AL_PEDIDO.abre(quien, elegida.pedido.obra)
            else None
        )
    return render(request, "compras/facturas.html", contexto)


def _donde_cuentan_sus_pagos(quien, factura: Comprobante) -> str:
    """Dónde cuentan los pagos que nombran a una factura sin liga (de `cuadre.con_sus_pagos`), para
    su detalle: en el pedido en que se quedaron, si ella ya no cuenta, sin nombrarlo a quien no abre
    los pedidos de su obra; si sí cuenta, en ninguno hasta que se ligue."""
    if factura.sus_pagos_cuentan_en is not None:
        pedido = Pedido.objects.select_related("obra").get(pk=factura.sus_pagos_cuentan_en)
        cual = (
            f"el {pedido}" if acceso.PEDIDOS.abre(quien, pedido.obra) else "un pedido de otra obra"
        )
        return f"cuentan en {cual}, como pago sin factura"
    if factura.situacion == SituacionDeLaFactura.POR_LIGAR:
        return "al ligarla, se van con ella a su pedido"
    return "no cuentan en ningún pedido"


def _pestana_de_pedidos(
    quien,
    empresa: Empresa,
    proveedor: Proveedor | None,
    filas: list[bandeja_de_facturas.PedidoPorFacturar],
    pedida,
    *,
    al_ligar: "_AlLigar | None" = None,
) -> dict:
    """«Pedidos por facturar» en dos columnas: la lista (`filas`, por el número del folio) y el
    pedido elegido (`?pedido=`, en `pedida`; sin él, el primero de la lista), con su lado
    derecho (`_lado_derecho`, con la barra plegada o desplegada como diga `?barra=` y, tras un
    rechazo de ligar, `al_ligar`). Uno que no está en la lista va arriba de ella, elegido, con su
    nota: solo mientras sigue elegido, porque la lista no lo trae. 404 si pide uno que no es de
    esta empresa, que no está emitido ni cerrado o que quien mira no ve (`_pedido_elegido`). Sin
    pedido pedido y con la lista vacía, no hay pedido elegido."""
    contexto: dict = {"pedidos_por_facturar": filas, "pedido_elegido": None}
    if pedida.get("pedido"):
        pk = enviados.entero(pedida["pedido"])
        if pk is None:
            raise Http404
    elif filas:
        pk = filas[0].pedido.pk
    else:
        return contexto
    pedido = _pedido_elegido(quien, pk, empresa)
    lado = _lado_derecho(quien, pedido, proveedor, pedida, al_ligar=al_ligar)
    en_la_lista = any(f.pedido.pk == pedido.pk for f in filas)
    contexto |= lado | {
        "pedido_elegido": pedido,
        # El de arriba de la lista, con la falta que dice su encabezado.
        "fuera_de_la_lista": None
        if en_la_lista
        else bandeja_de_facturas.PedidoPorFacturar(
            pedido, lado["cuadre"].falta_por_facturar if lado["cuadre"] else None
        ),
    }
    return contexto


def _pedido_elegido(quien, pk: int, empresa: Empresa | None = None) -> Pedido:
    """El pedido de `pk`, emitido o cerrado, de `empresa` (la de la pestaña; sin ella, de la
    suya), con lo que pinta el lado derecho precargado. 404 si no lo hay o si quien mira no abre
    su obra en la pestaña (`acceso.LIGAR_AL_PEDIDO`): no lo ve, como
    `?factura=` con una que no ve."""
    pedidos = _pedidos_que_se_ligan()
    if empresa is not None:
        pedidos = pedidos.filter(empresa=empresa)
    pedido = get_object_or_404(pedidos, pk=pk)
    if not acceso.LIGAR_AL_PEDIDO.abre(quien, pedido.obra):
        raise Http404
    return pedido


def _pedidos_que_se_ligan():
    """Los pedidos emitidos o cerrados (`facturas.PEDIDOS_QUE_SE_LIGAN`), con lo que pinta el lado
    derecho precargado: los del pedido elegido y los de sus acciones."""
    return (
        Pedido.objects.select_related("obra", "proveedor", "empresa")
        .prefetch_related("renglones")
        .filter(estado__in=facturas.PEDIDOS_QUE_SE_LIGAN)
    )


def _lado_derecho(
    quien,
    pedido: Pedido,
    proveedor: Proveedor | None,
    pedida: Mapping[str, str],
    *,
    al_ligar: "_AlLigar | None",
) -> dict:
    """Lo que pinta el lado derecho de la pestaña con `pedido` elegido
    (`compras/_pedido_elegido.html`): el lugar del mensaje, el encabezado compacto, lo que tiene
    el pedido (`compras.lo_que_tiene_el_pedido`, que no depende de lo marcado), las facturas
    por ligar (`_facturas_por_ligar`, con la selección, la resaltada y la barra plegada o
    desplegada que dice `pedida`, la dirección) y las ligadas. Lo abre quien abre la bandeja y,
    en la obra del pedido, `acceso.LIGAR_AL_PEDIDO`; desliga (`desliga`) solo quien liga en
    ella. Los montos del pedido (`cuadre`, `se_emitio`) solo llegan a quien ve costos en su
    obra; las ligadas, con sus importes, a todos los que lo abren.
    Las otras ligadas del proveedor enlazan a su pedido en la pestaña, con el filtro de
    `proveedor`. Tras un rechazo de ligar desde la barra (`al_ligar`), el formulario con su
    token y sus errores, y el motivo de cada factura. Con el «Tomar … como SKU» que se pulsó en
    la barra (`tomar` y `en` en `pedida`), su confirmación dentro del par. La comparación por
    línea del pedido se lee una sola vez para lo que tiene el pedido y para la barra
    (`_comparaciones`)."""
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    liga = acceso.LIGAR_AL_PEDIDO.edita(quien, obra)
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    ligadas = del_cuadre.facturas if del_cuadre else cuadre.ligadas(pedido)
    # El aviso de lo que mueve desligar cada una, solo a quien desliga (liga ya incluye ver
    # costos): «con lo pagado al» momento en que se pinta.
    al_desligar = facturas.al_desligar(pedido, ligadas) if liga else {}
    seleccion = _Seleccion.enviada(pedida)
    candidatas = facturas.en_el_orden_del_pedido(
        pedido, facturas.candidatas(quien, pedido, seleccion.marcadas), con_la_falta=ve_costos
    )
    en_pantalla = _SeleccionEnPantalla.de(candidatas, seleccion)
    del_pedido, de_las_marcadas = _comparaciones(pedido, en_pantalla.se_ligan, ve_costos=ve_costos)
    return {
        "pedido": pedido,
        "desliga": liga,
        # Los montos del pedido ni siquiera llegan a la plantilla de quien no ve costos.
        "cuadre": del_cuadre,
        # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
        "tuvo_recepciones": del_pedido.tuvo_recepciones if ve_costos else False,
        # Ligar, desde la barra (ticket #155), envía a `ligar_facturas`, con el token del registro
        # común y la huella de las cifras al pintar: solo a quien liga. Tras un rechazo, el mismo
        # formulario, con el token que llegó y sus errores.
        "form": (al_ligar.form if al_ligar else doble_envio.ConToken()) if liga else None,
        "no_se_ligo": [m.texto for m in al_ligar.rechazo.motivos]
        if al_ligar and al_ligar.rechazo
        else [],
        "huella": facturas.huella(del_cuadre) if liga else "",
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(quien, pedido, proveedor),
        # Sus líneas con lo que les trajeron las ligadas; el precio, solo a quien ve costos.
        "lo_que_tiene": lo_que_tiene_el_pedido.de(del_pedido, ve_costos=ve_costos),
        "ligadas": ligadas,
        "con_su_aviso": [(f, al_desligar.get(f.pk)) for f in ligadas],
        "ahora": timezone.now(),
    } | _facturas_por_ligar(
        quien,
        pedido,
        proveedor,
        en_pantalla,
        resaltada=enviados.entero(pedida.get("resaltada")),
        del_cuadre=del_cuadre,
        comparacion=de_las_marcadas,
        liga=liga,
        pedida=pedida,
    )


def _comparaciones(
    pedido: Pedido, se_ligan: list[Comprobante], *, ve_costos: bool
) -> tuple[Comparacion, Comparacion | None]:
    """De una sola lectura (`comparacion_por_linea.de_varios`), la comparación por línea de
    `pedido` con sus ligadas, sin ninguna que se sume (la de lo que tiene el pedido), y la de las
    marcadas que se ligan (`se_ligan`) juntas (la de la barra; None sin ninguna: no sale)."""
    if not se_ligan:
        return comparacion_por_linea.de(pedido, ve_costos=ve_costos), None
    del_pedido, de_las_marcadas = comparacion_por_linea.de_varios(
        [(pedido, ()), (pedido, se_ligan)], ve_costos=ve_costos
    )
    return del_pedido, de_las_marcadas


@dataclass(frozen=True)
class _AlLigar:
    """Un envío de ligar desde la barra que no ligó: el formulario, con el token que llegó y sus
    errores (`form`), y, si `facturas.ligar_varias` lo rechazó, por qué (`rechazo`)."""

    form: doble_envio.ConToken
    rechazo: facturas.NoSeLigoNinguna | None


@dataclass(frozen=True)
class _PorLigar:
    """Una factura por ligar del pedido elegido en la pestaña: si va marcada, desplegada y
    resaltada, la dirección que la despliega o la pliega sin tocar lo demás de la selección
    (`alternar`) y, si va marcada y ya no se liga, por qué (`facturas.ya_no_se_liga`, o "").
    Marcar no la despliega. `con_pagos`: lo de los pagos que la nombran, que se van con ella al
    pedido al que se ligue (cero, sin ellos)."""

    factura: Comprobante
    marcada: bool
    desplegada: bool
    resaltada: bool
    alternar: str
    ya_no_se_liga: str
    con_pagos: Decimal


def _facturas_por_ligar(
    quien,
    pedido: Pedido,
    proveedor: Proveedor | None,
    en_pantalla: "_SeleccionEnPantalla",
    *,
    resaltada: int | None,
    del_cuadre: cuadre.Cuadre | None,
    comparacion: Comparacion | None,
    liga: bool,
    pedida: Mapping[str, str],
) -> dict:
    """Las facturas por ligar del lado derecho (`por_ligar`): las candidatas de `en_pantalla`,
    las de hoy (`facturas.candidatas`, con las marcadas aunque ya no cuenten), en el orden de hoy,
    de corrido (`facturas.en_el_orden_del_pedido`; la cercanía a la falta por facturar entra al
    orden solo a quien ve costos). Con lo de la selección que el formulario de las casillas lleva
    en campos ocultos (`desplegadas` y `resaltada`, solo de las candidatas) y la barra de lo
    marcado (`_barra`, con la comparación de las marcadas que se ligan, `comparacion`; plegada o
    desplegada como diga `?barra=` en `pedida`; a quien liga, con sus «Tomar … como SKU» y, si
    se pulsó uno, `tomar` y `en` en `pedida`, su confirmación). Consultas fijas, sean cuantas
    sean las candidatas, las marcadas y las desplegadas."""
    candidatas, seleccion = en_pantalla.candidatas, en_pantalla.seleccion
    resaltada = _resaltada_entre(candidatas, resaltada)
    barra = _barra(
        quien,
        pedido,
        en_pantalla,
        del_cuadre,
        comparacion,
        liga=liga,
        desplegada=_barra_desplegada(pedida),
        al_tomar=_al_tomar(pedido, proveedor, candidatas, seleccion, resaltada, pedida)
        if liga
        else None,
    )
    va_desplegada = _va_desplegada(barra)
    con_pagos = cuadre.pagado_a_las_facturas([f.pk for f in candidatas])
    return {
        "por_ligar": [
            _PorLigar(
                factura=f,
                marcada=f.pk in seleccion.marcadas,
                desplegada=f.pk in seleccion.desplegadas,
                resaltada=f.pk == resaltada,
                alternar=_alternar(
                    pedido, proveedor, candidatas, seleccion, resaltada, f, va_desplegada
                ),
                ya_no_se_liga=en_pantalla.ya_no_se_ligan.get(f.pk, ""),
                con_pagos=con_pagos.get(f.pk, Decimal(0)),
            )
            for f in candidatas
        ],
        "desplegadas": [f.pk for f in candidatas if f.pk in seleccion.desplegadas],
        "resaltada": resaltada,
        "barra": barra,
    }


def _resaltada_entre(candidatas: Iterable[Comprobante], resaltada: int | None) -> int | None:
    """La resaltada que llegó, si es una de `candidatas`; si no, ninguna."""
    return resaltada if resaltada in {f.pk for f in candidatas} else None


def _alternar(
    pedido: Pedido,
    proveedor: Proveedor | None,
    candidatas: list[Comprobante],
    seleccion: "_Seleccion",
    resaltada: int | None,
    factura: Comprobante,
    barra_desplegada: bool,
) -> str:
    """La dirección de «Ver sus conceptos» (u «Ocultar sus conceptos») de `factura` en la
    pestaña: la selección con ella desplegada o plegada, la barra desplegada si así va
    (`barra_desplegada`: sale y va desplegada) y su ancla."""
    pares = _pares_en_la_pestana(
        candidatas,
        seleccion.alternando(factura.pk),
        resaltada,
        barra_desplegada=barra_desplegada,
    )
    return en_la_pestana(pedido, proveedor, pares, ancla=f"candidata-{factura.pk}")


@dataclass(frozen=True)
class _Barra:
    """La barra de la pestaña (tickets #155 y #157), con al menos una marcada que se liga: cuántas
    son y, a quien ve costos en la obra del pedido, cómo dejarían el pedido (`marcado`,
    `lo_marcado.LoMarcado`; None a los demás) y lo que se avisa de cada ligada que dejaría de
    contar y de la que ya no contaba y tiene pagos en otro pedido (`dejan_de_contar`, con su
    factura: `facturas.dejan_de_contar`). A quien liga (`liga`), Ligar, con las marcadas con que se
    pintó (`del_boton`), y Revisar estatus.
    Desplegada (`desplegada`, plegada o desplegada como estaba: viaja en el formulario de las
    casillas, `estado`, y en la dirección, `?barra=`, para que las acciones vuelvan con ella así,
    `_barra_desplegada`), los pares de la comparación de las marcadas que se ligan, juntas
    (`tabla_de_la_comparacion.Pares`; a quien liga, con sus «Tomar … como SKU», ticket #159), y el
    pie del pedido, solo a quien ve costos (`pie`)."""

    cuantas: int
    marcado: lo_marcado.LoMarcado | None
    liga: bool
    del_boton: str
    pares: tabla_de_la_comparacion.Pares
    pie: "_Pie | None"
    dejan_de_contar: list[tuple[Comprobante, str]]
    desplegada: bool = False

    @property
    def estado(self) -> str:
        """Lo que lleva su campo `barra` en el formulario de las casillas."""
        return _DESPLEGADA if self.desplegada else "plegada"


# Lo que dice `?barra=` (y el campo `barra` del formulario de las casillas) de la barra desplegada.
_DESPLEGADA = "desplegada"


def _barra_desplegada(enviado) -> bool:
    """Si lo que llegó (la dirección o un envío) dice que la barra iba desplegada."""
    return enviado.get("barra") == _DESPLEGADA


def _va_desplegada(barra: _Barra | None) -> bool:
    """Si la barra sale y va desplegada: así la llevan cada «Ver sus conceptos», en la pestaña y en
    la respuesta parcial, y la dirección que deja la respuesta parcial. Sin barra, nada la lleva."""
    return barra is not None and barra.desplegada


def _barra(
    quien,
    pedido: Pedido,
    en_pantalla: "_SeleccionEnPantalla",
    del_cuadre: cuadre.Cuadre | None,
    comparacion: Comparacion | None,
    *,
    liga: bool,
    desplegada: bool,
    al_tomar: "_AlTomar | None",
) -> _Barra | None:
    """La barra de lo marcado en `en_pantalla`, con `comparacion`, la comparación por línea de
    las marcadas que se ligan, juntas (None si ninguna marcada se liga: la barra no sale). Con el
    cuadre (`del_cuadre`, solo de quien ve costos en la obra del pedido: None a los demás), cómo
    dejarían el pedido (`lo_marcado.de`, con lo recibido del cuadre y si el pedido tuvo
    recepciones), lo que dejaría de contar, también en otro pedido, que se le nombra a `quien` solo
    si lo lee (`facturas.dejan_de_contar`), los montos de los pares y el pie. La marcada que ya no
    se liga no cuenta (`_SeleccionEnPantalla.se_ligan`): ni en la suma ni en los pares. Con
    `al_tomar` (a quien liga), los pares llevan sus «Tomar … como SKU» (`_pares_con_tomar`). Las
    consultas de `lo_marcado.de` y de `facturas.dejan_de_contar`, sean cuantas sean las
    marcadas."""
    if comparacion is None:
        return None
    se_ligan = en_pantalla.se_ligan
    ve_costos = del_cuadre is not None
    pares = tabla_de_la_comparacion.pares(comparacion, ve_costos=ve_costos)
    if al_tomar is not None:
        pares = _pares_con_tomar(pares, comparacion, al_tomar)
    marcado = (
        lo_marcado.de(
            pedido,
            se_ligan,
            recibido=del_cuadre.recibido,
            tuvo_recepciones=comparacion.tuvo_recepciones,
        )
        if del_cuadre is not None
        else None
    )
    return _Barra(
        cuantas=len(se_ligan),
        marcado=marcado,
        dejan_de_contar=facturas.dejan_de_contar(quien, marcado.dejan_de_contar) if marcado else [],
        liga=liga,
        del_boton=en_pantalla.del_boton,
        desplegada=desplegada,
        pares=pares,
        pie=_Pie(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)
        if ve_costos
        else None,
    )


@dataclass(frozen=True)
class _AlTomar:
    """Lo que el «Tomar … como SKU» de la barra necesita de la pestaña (ticket #159), solo a quien
    liga: la dirección de la pestaña con la selección, la barra desplegada y los pares de más que
    se le den (`direccion`), y lo que llegó en la suya (`pedida`: `tomar` y `en`, el que se
    pulsó y está por confirmarse)."""

    direccion: Callable[[list[tuple[str, object]]], str]
    pedida: Mapping[str, str]


def _al_tomar(
    pedido: Pedido,
    proveedor: Proveedor | None,
    candidatas: list[Comprobante],
    seleccion: "_Seleccion",
    resaltada: int | None,
    pedida: Mapping[str, str],
) -> _AlTomar:
    """El `_AlTomar` de la pestaña con `pedido` elegido, el filtro de `proveedor` y esta
    selección: «Tomar» solo se pulsa con la barra desplegada, y así vuelve, con el ancla en la
    confirmación."""

    def direccion(mas: list[tuple[str, object]]) -> str:
        pares = _pares_en_la_pestana(candidatas, seleccion, resaltada, barra_desplegada=True)
        return en_la_pestana(pedido, proveedor, [*pares, *mas], ancla="tomar-sku")

    return _AlTomar(direccion, pedida)


@dataclass(frozen=True)
class _TomarEnElPar:
    """El «Tomar <número> como SKU» de un par de la barra (ticket #159): el número; en el par de una
    línea, la pestaña que lo pide confirmar (`url`); en uno que no está en el pedido, las líneas
    sin SKU para elegir (`sin_sku`: su clave y «5. Pegamento PVC 1 L»), que lo piden con
    «Comparar las marcadas»; si es el que se pulsó, su confirmación (`por_confirmar`); o, si no
    se ofrece, por qué (`motivo`)."""

    numero: str = ""
    url: str = ""
    sin_sku: tuple[tuple[str, str], ...] = ()
    por_confirmar: "_PorConfirmar | None" = None
    motivo: str = ""


def _pares_con_tomar(
    pares: tabla_de_la_comparacion.Pares,
    comparacion: Comparacion,
    al_tomar: _AlTomar,
) -> tabla_de_la_comparacion.Pares:
    """`pares` con el «Tomar … como SKU» de cada par que lo ofrece (`_que_se_toma`, sobre la
    misma `comparacion`): en una línea sin SKU, el del primer
    concepto de cada número que llegó por otra regla; en cada concepto que no está en el pedido,
    con la lista de las líneas sin SKU. El que se pulsó lleva su confirmación."""
    tomar = _que_se_toma(comparacion, al_tomar.pedida)
    pulsado = tomar.por_confirmar
    sin_sku = tuple(
        (x.linea.clave, f"{x.numero}. {x.descripcion}") for x in comparacion.lineas if not x.sku
    )

    def en_la_linea(par: tabla_de_la_comparacion.Par, clave: str) -> _TomarEnElPar | None:
        llave = (par.concepto, clave)
        if numero := tomar.ofrecidos.get(llave):
            return _TomarEnElPar(
                numero=numero,
                url=al_tomar.direccion([("tomar", par.concepto), ("en", clave)]),
                por_confirmar=pulsado
                if pulsado and (pulsado.concepto, pulsado.clave) == llave
                else None,
            )
        return _TomarEnElPar(motivo=_PASA_DEL_TOPE) if llave in tomar.del_tope else None

    def del_pie(par: tabla_de_la_comparacion.Par, no_esta: _NoEstaConTomar) -> _TomarEnElPar | None:
        if no_esta.numero:
            return _TomarEnElPar(
                numero=no_esta.numero,
                sin_sku=sin_sku,
                por_confirmar=pulsado if pulsado and pulsado.concepto == par.concepto else None,
            )
        return _TomarEnElPar(motivo=no_esta.motivo) if no_esta.motivo else None

    return replace(
        pares,
        lineas=tuple(
            replace(
                linea,
                pares=tuple(
                    replace(par, tomar=en_la_linea(par, linea.clave)) for par in linea.pares
                ),
            )
            for linea in pares.lineas
        ),
        no_estan=tuple(
            replace(par, tomar=del_pie(par, no_esta))
            for par, no_esta in zip(pares.no_estan, tomar.no_estan, strict=True)
        ),
    )


def _pares_en_la_pestana(
    candidatas: Iterable[Comprobante],
    seleccion: "_Seleccion",
    resaltada: int | None,
    *,
    barra_desplegada: bool = False,
) -> list[tuple[str, object]]:
    """Los pares de la selección en la dirección de la pestaña: las marcadas y las desplegadas
    (solo de `candidatas`, en su orden), la resaltada y, si iba desplegada, la barra."""
    pares = seleccion.pares(candidatas)
    if resaltada is not None:
        pares.append(("resaltada", resaltada))
    if barra_desplegada:
        pares.append(("barra", _DESPLEGADA))
    return pares


def _a_la_pestana(pedido: Pedido, factura: Comprobante, proveedor: Proveedor | None) -> str:
    """Adónde lleva `pedido` en la tabla «Pedidos a {proveedor}» del detalle de `factura`: a
    «Pedidos por facturar» con él elegido y `factura` marcada, desplegada y resaltada, con el ancla
    en su renglón. Conserva el filtro de `proveedor`, que si lo hay es el del pedido: la factura
    del detalle sale de la lista de ese filtro (las del RFC del proveedor), la tabla trae los
    pedidos a ese RFC (`facturas.propuestos`) y un RFC es de un solo proveedor
    (`proveedor_unico_por_rfc`)."""
    pares = [("marcada", factura.pk), ("desplegada", factura.pk), ("resaltada", factura.pk)]
    return en_la_pestana(pedido, proveedor, pares, ancla=f"candidata-{factura.pk}")


def en_la_pestana(
    pedido: Pedido,
    proveedor: Proveedor | None = None,
    pares: Iterable[tuple[str, object]] = (),
    *,
    ancla: str = "detalle",
) -> str:
    """«Pedidos por facturar» de la empresa de `pedido`, con él elegido, el filtro de
    `proveedor` (sin él, de todos), la selección de `pares` y su `ancla`."""
    url = (
        f"{reverse('compras:facturas')}?empresa={pedido.empresa_id}"
        f"&pestana={bandeja_de_facturas.PEDIDOS_POR_FACTURAR.clave}&pedido={pedido.pk}"
    )
    seleccion = urlencode(list(pares))
    return url + _con_el_proveedor(proveedor) + (f"&{seleccion}" if seleccion else "") + f"#{ancla}"


@dataclass(frozen=True)
class _Seleccion:
    """La selección del pedido elegido, como viaja en la dirección y en el formulario de las
    casillas: las marcadas y las desplegadas (`marcada` y `desplegada`, cada una repetida por
    factura: sus pk). La resaltada y si la barra va desplegada no son de la selección: viajan
    aparte (`resaltada`, `barra`, `_barra_desplegada`)."""

    marcadas: frozenset[int] = frozenset()
    desplegadas: frozenset[int] = frozenset()

    @classmethod
    def enviada(cls, enviado) -> "_Seleccion":
        """La que llegó en la dirección (`request.GET`) o en el formulario de las casillas
        (`request.POST`), que la lleva consigo."""
        return cls(
            frozenset(enviados.enteros(enviado.getlist("marcada"))),
            frozenset(enviados.enteros(enviado.getlist("desplegada"))),
        )

    def alternando(self, pk: int) -> "_Seleccion":
        """La misma, con esa candidata desplegada si estaba plegada y plegada si no."""
        return replace(self, desplegadas=self.desplegadas ^ {pk})

    def pares(self, candidatas: Iterable[Comprobante]) -> list[tuple[str, object]]:
        """Los pares de su dirección, solo de `candidatas` y en su orden."""
        candidatas = list(candidatas)
        return [("marcada", f.pk) for f in candidatas if f.pk in self.marcadas] + [
            ("desplegada", f.pk) for f in candidatas if f.pk in self.desplegadas
        ]


@dataclass(frozen=True)
class _SeleccionEnPantalla:
    """La selección puesta sobre las candidatas de un pintado (la pestaña o la respuesta parcial
    de las casillas). Aquí se pregunta, una sola vez por pintado, cuáles ya no se ligan
    (`facturas.ya_no_se_liga`: la marcada que el SAT reportó cancelada o no encuentra, o que otra
    sustituye): se quedan con su casilla y su motivo, y no entran a la barra: ni a su suma, ni a su
    botón, ni a la comparación por línea."""

    candidatas: list[Comprobante]
    seleccion: _Seleccion
    ya_no_se_ligan: dict[int, str]  # por su pk, por qué ya no se liga cada una que no

    @classmethod
    def de(cls, candidatas: list[Comprobante], seleccion: _Seleccion) -> "_SeleccionEnPantalla":
        motivos = {f.pk: motivo for f in candidatas if (motivo := facturas.ya_no_se_liga(f))}
        return cls(candidatas, seleccion, motivos)

    @property
    def marcadas(self) -> list[Comprobante]:
        """Las candidatas con la casilla marcada, también la que ya no se liga."""
        return [f for f in self.candidatas if f.pk in self.seleccion.marcadas]

    @property
    def se_ligan(self) -> list[Comprobante]:
        """Las marcadas que se ligan: las de la suma, el botón y la comparación por línea."""
        return [f for f in self.marcadas if f.pk not in self.ya_no_se_ligan]

    @property
    def del_boton(self) -> str:
        """Lo que lleva consigo el botón de ligar que sale de este pintado (`del_boton`): los pk
        de las casillas marcadas, separados por comas. También el de la que ya no se liga, que no
        entra a su suma: su casilla viaja marcada, y al pulsarlo se rechaza con su motivo."""
        return ",".join(str(f.pk) for f in self.marcadas)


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
    folio y la dirección de su pedido en la pestaña las de las obras donde quien mira lo abre
    (`a_la_vista`), y cuántas más en las obras donde no (`fuera`)."""

    cuantas: int
    a_la_vista: list[tuple[Comprobante, str]]
    fuera: int


def _otras_ligadas(quien, pedido: Pedido, proveedor: Proveedor | None) -> _OtrasLigadas | None:
    """None si no hay ninguna: el renglón no sale. Cada una a la vista enlaza a su pedido en la
    pestaña, con el filtro de `proveedor`."""
    otras = facturas.ligadas_a_otros_pedidos(pedido)
    if not otras:
        return None
    donde_abre = set(
        acceso.LIGAR_AL_PEDIDO.obras_donde_abre(quien)
        .filter(pk__in={f.pedido.obra_id for f in otras})
        .values_list("pk", flat=True)
    )
    a_la_vista = [
        (f, en_la_pestana(f.pedido, proveedor)) for f in otras if f.pedido.obra_id in donde_abre
    ]
    return _OtrasLigadas(len(otras), a_la_vista, len(otras) - len(a_la_vista))


def _se_emitio(pedido: Pedido) -> Decimal | None:
    """El total con IVA de lo emitido, si lo que sigue pedido vale menos."""
    emitido = pedido.total_al_emitirlo
    return emitido if pedido.total < emitido else None


# Lo que dice la pestaña cuando se repinta porque cambiaron las cifras del pedido elegido: todo (el
# orden y la barra) se recalcula en cada repintado.
LAS_CIFRAS_CAMBIARON = "Las cifras cambiaron: se reordenaron las candidatas."

# El envío de ligar trae unas casillas y el botón que se pulsó decía otras.
LO_MARCADO_CAMBIO = (
    "Lo marcado no era lo que decía el botón: no se ligó ninguna. "
    "Revisa la suma y vuelve a pulsar el botón."
)

# El resto del mensaje del segundo envío del formulario de ligar (`doble_envio.informar`).
_OTRAS_FACTURAS = "no se ligaron otras facturas. Para ligar otras, abre la pantalla de nuevo."


def ligar_facturas(request, pk):
    """La dirección de la pantalla vieja «Ligar facturas al pedido» (ticket #161) y el envío de
    ligar de la barra de «Pedidos por facturar».

    GET: lleva a la pestaña con el pedido elegido y la selección que traía (`marcada`,
    `desplegada` y `resaltada`, solo de sus candidatas), con el ancla en la resaltada. A quien no
    abre la bandeja le contesta como ella (403); un pedido que quien mira no ve en la pestaña,
    404, como ella (`_pedido_elegido`).

    POST: liga las marcadas de un golpe (`_ligar_las_marcadas`), de quien liga en la obra del
    pedido."""
    quien = request.user
    if request.method == "POST":
        pedido = _pedido_que_se_liga(quien, pk)
        return _ligar_las_marcadas(request, pedido)
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    seleccion = _Seleccion.enviada(request.GET)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.GET.get("resaltada")))
    pares = _pares_en_la_pestana(candidatas, seleccion, resaltada)
    ancla = "detalle" if resaltada is None else f"candidata-{resaltada}"
    return redirect(en_la_pestana(pedido, None, pares, ancla=ancla))


def _ligar_las_marcadas(request, pedido: Pedido):
    """El envío de ligar de la barra: las casillas marcadas al pulsar el botón, con la huella de
    las cifras que se leyó al pintar y el token del registro común del doble envío. Después del
    permiso, y antes de nada más, pregunta si su formulario ya se envió; si sí, lo dice y vuelve a
    la pestaña. Si liga, vuelve a ella con el mensaje de cómo quedó la falta por facturar, sin la
    selección. Si no, pinta la pestaña con las cifras de ahora, la selección y el motivo de cada
    factura, y lo dice si las cifras cambiaron; antes de mostrar el rechazo vuelve a preguntar.

    Solo liga el conjunto que decía el botón que se pulsó (`del_boton`, las marcadas con que se
    pintó): si las casillas que llegan son otras, o el envío no trae el botón, no llama a
    `ligar_varias`, lo dice (`LO_MARCADO_CAMBIO`) y pinta la pestaña con la selección que
    llegó, sin gastar el formulario."""
    if isinstance(enviado := _preguntar(request, pedido), doble_envio.YaSeEnvio):
        return _ya_se_habian_ligado(request, pedido)
    form = doble_envio.ConToken(request.POST)
    marcadas = enviados.enteros(request.POST.getlist("marcada"))
    rechazo = None
    decia_otra_cosa = False
    if isinstance(enviado, doble_envio.Caduco):
        form.add_error(None, str(enviado))  # el token es de otro formulario: no se liga nada
    elif set(marcadas) != _las_del_boton(request.POST):
        decia_otra_cosa = True  # no se liga un conjunto distinto del que decía el botón
    elif form.is_valid():
        try:
            ligadas = facturas.ligar_varias(
                request.user,
                pedido,
                marcadas,
                request.POST.get("huella"),
                token=form.cleaned_data["token"],
            )
        except doble_envio.YaSeEnvio:
            return _ya_se_habian_ligado(request, pedido)
        except facturas.NoSeLigoNinguna as no_se_ligo:
            rechazo = no_se_ligo
        except (doble_envio.Caduco, facturas.FacturaRechazada) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, _ligaste(ligadas, pedido))
            return redirect(_al_volver_de_ligar(request, pedido))
    # No ligó: antes del rechazo, otra vez la pregunta.
    if isinstance(_preguntar(request, pedido), doble_envio.YaSeEnvio):
        return _ya_se_habian_ligado(request, pedido)
    if rechazo is not None and rechazo.cifras_cambiaron:
        messages.warning(request, LAS_CIFRAS_CAMBIARON)
    if decia_otra_cosa:
        messages.warning(request, LO_MARCADO_CAMBIO)
    return _la_pestana_rechazada(request, pedido, _AlLigar(form, rechazo))


def _las_del_boton(enviado) -> set[int]:
    """Las marcadas con que se pintó el botón de ligar que se pulsó (`del_boton`, que escribe
    `_SeleccionEnPantalla.del_boton`): las que su texto y su suma decían. Vacío si el envío no
    trae el botón: no lo pulsó nadie (Enter en una casilla, por ejemplo)."""
    return set(enviados.enteros(enviado.get("del_boton", "").split(",")))


def _preguntar(request, pedido: Pedido):
    """Lo que el registro común contesta del token que llegó en el envío de ligar a `pedido`
    (`doble_envio.preguntar`)."""
    return doble_envio.preguntar(request.POST.get("token"), facturas.formulario_de_ligar(pedido))


def _ya_se_habian_ligado(request, pedido: Pedido):
    """El segundo envío del formulario de ligar: el mensaje, informativo, y la pestaña con el
    pedido elegido."""
    doble_envio.informar(request, _OTRAS_FACTURAS)
    return redirect(_al_volver_de_ligar(request, pedido))


def _al_volver_de_ligar(request, pedido: Pedido) -> str:
    """Adónde vuelve el envío de ligar que ligó, o el segundo envío (ticket #156): a la pestaña
    con `pedido` elegido y el filtro por proveedor con que se pulsó, sin la selección (lo
    marcado ya se ligó: la barra se va)."""
    return en_la_pestana(pedido, _proveedor_enviado(request, pedido))


def _la_pestana_rechazada(request, pedido: Pedido, al_ligar: _AlLigar):
    """La pestaña, pintada sin redirigir, tras un envío de ligar desde la barra que no ligó: con
    `pedido` elegido, el filtro por proveedor y la selección que llegaron (`marcada`,
    `desplegada`, `resaltada` y la barra plegada o desplegada), la barra con las cifras de ahora,
    el formulario con el mismo token y el motivo de cada factura (`al_ligar`)."""
    enviado = request.POST
    pedida = QueryDict(mutable=True)
    pedida["empresa"] = str(pedido.empresa_id)
    pedida["pestana"] = bandeja_de_facturas.PEDIDOS_POR_FACTURAR.clave
    pedida["pedido"] = str(pedido.pk)
    for clave in ("proveedor", "resaltada", "barra"):
        if clave in enviado:
            pedida[clave] = enviado[clave]
    for clave in ("marcada", "desplegada"):
        pedida.setlist(clave, enviado.getlist(clave))
    return _bandeja(request, pedida, al_ligar=al_ligar)


def _ligaste(ligadas: facturas.Ligadas, pedido: Pedido) -> str:
    """«Ligaste 3 facturas al PE-412: falta por facturar $2,320.00», «…: igual» o «…: rebasa por
    $X», con el peso del cuadre hacia los dos lados (`cuadre.como_queda`), la regla del botón. Le
    sigue lo que se avisa de otros pedidos (`facturas.Ligadas.en_otros_pedidos`), si algo."""
    cuantas = len(ligadas.facturas)
    falta = ligadas.falta_por_facturar
    match cuadre.como_queda(falta):
        case cuadre.Queda.IGUAL:
            queda = "igual"
        case cuadre.Queda.FALTA:
            queda = f"falta por facturar {pesos(falta)}"
        case _:
            queda = f"rebasa por {pesos(-falta)}"
    de_facturas = "1 factura" if cuantas == 1 else f"{cuantas} facturas"
    ligaste = f"Ligaste {de_facturas} al {pedido.folio}: {queda}"
    return ". ".join([ligaste, *ligadas.en_otros_pedidos])


def marcadas_al_ligar(request, pk):
    """La respuesta parcial de las casillas de «Pedidos por facturar» (ticket #155), que la pestaña
    pide con htmx al marcar o desmarcar: la barra de lo marcado (`_barra`, la misma que se pinta
    con la pestaña), calculada en el servidor con todas las marcadas juntas, y, fuera de su lugar
    (`hx-swap-oob`), la liga «Ver sus conceptos» de cada factura con la selección de ahora y la
    barra como va. Sin marcadas que se liguen, la barra no viene y su lugar queda vacío. Deja la
    selección en la dirección de la pestaña (`HX-Replace-Url`), con el filtro por proveedor que
    trae. La pide quien abre el lado derecho del pedido, también quien solo compara: 403 a quien no
    abre la bandeja, 404 si no ve el pedido (`_pedido_elegido`)."""
    quien = request.user
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    seleccion = _Seleccion.enviada(request.GET)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    en_pantalla = _SeleccionEnPantalla.de(candidatas, seleccion)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.GET.get("resaltada")))
    proveedor = _proveedor_enviado(request, pedido)
    liga = acceso.LIGAR_AL_PEDIDO.edita(quien, obra)
    se_ligan = en_pantalla.se_ligan
    barra = _barra(
        quien,
        pedido,
        en_pantalla,
        cuadre.de(pedido) if ve_costos else None,
        comparacion_por_linea.de(pedido, se_ligan, ve_costos=ve_costos) if se_ligan else None,
        liga=liga,
        desplegada=_barra_desplegada(request.GET),
        # Los «Tomar» de los pares, con la selección de ahora; ninguno por confirmar.
        al_tomar=_al_tomar(pedido, proveedor, candidatas, seleccion, resaltada, {})
        if liga
        else None,
    )
    va_desplegada = _va_desplegada(barra)
    respuesta = render(
        request,
        "compras/_barra_al_marcar.html",
        {
            "pedido": pedido,
            "barra": barra,
            "desplegar": [
                (
                    f.pk,
                    f.pk in seleccion.desplegadas,
                    _alternar(
                        pedido, proveedor, candidatas, seleccion, resaltada, f, va_desplegada
                    ),
                )
                for f in candidatas
            ],
        },
    )
    respuesta["HX-Replace-Url"] = en_la_pestana(
        pedido,
        proveedor,
        _pares_en_la_pestana(candidatas, seleccion, resaltada, barra_desplegada=va_desplegada),
    )
    return respuesta


def _pedido_que_se_liga(quien, pk) -> Pedido:
    """El pedido emitido o cerrado de una acción del pedido elegido, que pide `quien`: solo quien
    liga en su obra. 404 si no lo hay, o si quien mira no lo abre (`acceso.LIGAR_AL_PEDIDO`) y no
    tiene rol en la obra; 403 a quien tiene rol y no lo abre o no liga ahí."""
    pedido = get_object_or_404(_pedidos_que_se_ligan(), pk=pk)
    obra = pedido.obra
    if not acceso.LIGAR_AL_PEDIDO.abre(quien, obra) and not puede(quien, Accion.VER_OBRA, obra):
        raise Http404  # sin rol en la obra: como si no existiera
    acceso.LIGAR_AL_PEDIDO.exigir(quien, obra, envia=True)
    return pedido


@require_POST
def comparar_las_marcadas(request, pk):
    """«Comparar las marcadas» de «Pedidos por facturar»: vuelve a la pestaña con el pedido
    elegido, el filtro por proveedor con que se pulsó (`proveedor`) y la selección que envió el
    formulario de las casillas (`marcada`, `desplegada` y `resaltada`, solo de las
    candidatas). Sin JavaScript, es lo que lleva lo marcado a la dirección. Va por POST porque el
    formulario de las casillas lleva sus tokens, que no viajan en una dirección. La pulsa quien
    abre el lado derecho del pedido, también quien solo compara: 403 a quien no abre la bandeja,
    404 si no ve el pedido (`_pedido_elegido`). No registra ni consulta nada.

    También lo envía el «Tomar … como SKU» de un concepto que no está en el pedido, en la barra
    (ticket #159): su botón lleva el concepto (`tomar`) y su lista, la línea sin SKU que se
    eligió (`en-<concepto>`). Vuelve con los dos (`tomar` y `en`) y la barra desplegada, y la
    pestaña pide confirmarlo dentro del concepto, si se ofrece a quien mira."""
    quien = request.user
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    seleccion = _Seleccion.enviada(request.POST)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
    proveedor = _proveedor_enviado(request, pedido)
    tomar = enviados.entero(request.POST.get("tomar"))
    pares = _pares_en_la_pestana(
        candidatas,
        seleccion,
        resaltada,
        barra_desplegada=tomar is not None or _barra_desplegada(request.POST),
    )
    if tomar is None:
        return redirect(en_la_pestana(pedido, proveedor, pares))
    pulsado = [("tomar", tomar), ("en", request.POST.get(f"en-{tomar}", ""))]
    return redirect(en_la_pestana(pedido, proveedor, [*pares, *pulsado], ancla="tomar-sku"))


@require_POST
def revisar_estatus_de_las_marcadas(request, pk):
    """«Revisar estatus de las marcadas» de la barra de «Pedidos por facturar» (ticket #156):
    consulta al SAT, al momento, las marcadas (`marcada`, de las candidatas) con su cadena y los
    egresos que nombran sus filas o su suma (`facturas.revisar_estatus_de_las_marcadas`), y
    vuelve a la pestaña con el pedido elegido, el filtro por proveedor, la selección (`marcada`,
    `desplegada` y `resaltada`) y la barra plegada o desplegada, como estaba, que se repinta con
    todo recalculado. Solo arma la lista, consulta, guarda y redirige: la espera al SAT tiene su
    tope (25 s) dentro del minuto de la petición. Sin transacción, sin candados y sin el turno de
    los trabajos pesados: esperar al SAT no pesa en memoria. Si el SAT está ocupado
    (`estatus.SatOcupado`), lo dice y no consulta nada. La pulsa quien liga en la obra del
    pedido; a quien solo lo abre, 403."""
    quien = request.user
    pedido = _pedido_que_se_liga(quien, pk)
    seleccion = _Seleccion.enviada(request.POST)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    revision = preguntar_al_sat(
        request,
        lambda: facturas.revisar_estatus_de_las_marcadas(
            pedido, [f for f in candidatas if f.pk in seleccion.marcadas]
        ),
    )
    if revision is not None:
        _lo_que_respondio_el_sat_de_las_marcadas(request, revision)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
    pares = _pares_en_la_pestana(
        candidatas, seleccion, resaltada, barra_desplegada=_barra_desplegada(request.POST)
    )
    return redirect(en_la_pestana(pedido, _proveedor_enviado(request, pedido), pares))


def preguntar_al_sat[R: facturas.Revision](request, consulta: Callable[[], R]) -> R | None:
    """Lo que responde `consulta`, una revisión de estatus de `compras.facturas` que espera al
    SAT; si el SAT está ocupado (`estatus.SatOcupado`), None, con su mensaje: no se consultó
    nada. La usan los tres «Revisar estatus»: el de las marcadas, el del detalle de una factura y
    el del cuadre del pedido (`views_pagos`)."""
    try:
        return consulta()
    except SatOcupado:
        messages.error(request, SatOcupado.MENSAJE)
        return None


def _lo_que_respondio_el_sat_de_las_marcadas(
    request, revision: facturas.RevisionDeLasMarcadas
) -> None:
    """El mensaje de «Revisar estatus de las marcadas», con lo que respondió el SAT, y el aviso si
    con eso cambiaron las cifras."""
    if revision.comprobantes == 0:
        messages.info(request, "Marca las facturas cuyo estatus quieres revisar.")
    elif revision.respondidos == revision.comprobantes:
        de_cuantos = (
            "el comprobante"
            if revision.comprobantes == 1
            else f"los {revision.comprobantes} comprobantes"
        )
        messages.success(request, f"El SAT respondió por {de_cuantos}.")
    else:
        messages.error(
            request,
            f"El SAT respondió por {revision.respondidos} de los {revision.comprobantes} "
            "comprobantes: los demás siguen como estaban.",
        )
    if revision.cambiaron_las_cifras:
        messages.warning(request, LAS_CIFRAS_CAMBIARON)


# «Tomar <número> como SKU» (ticket #145), en los pares de la barra (ticket #159).

# Por qué no se ofrece «Tomar».
_PASA_DEL_TOPE = (
    f"El número de identificación pasa de {TOPE_DEL_SKU} caracteres, el tope del SKU: no se toma."
)
_TODAS_CON_SKU = "Todas las líneas del pedido ya tienen SKU: no se toma."


@dataclass(frozen=True)
class _NoEstaConTomar:
    """Un concepto de una marcada que no está en el pedido: el número que se ofrece tomar como SKU
    de una línea sin SKU ("" si no se ofrece) y por qué no ("" si no hay por qué)."""

    numero: str
    motivo: str


@dataclass(frozen=True)
class _PorConfirmar:
    """El «Tomar» que se pulsó, antes de confirmarlo: el concepto (su pk), el número, la línea y si
    es de la bolsa (el aviso cambia: ahí no se recuerda)."""

    concepto: int
    numero: str
    clave: str
    descripcion: str
    de_la_bolsa: bool


@dataclass(frozen=True)
class _QueSeToma:
    """Lo que se ofrece tomar como SKU en la comparación de las marcadas."""

    no_estan: tuple[_NoEstaConTomar, ...]  # en el orden de `Comparacion.no_estan_en_el_pedido`
    por_confirmar: _PorConfirmar | None
    # (concepto, línea): el número que se ofrece tomar; en una línea, el primer concepto de cada
    # número; de uno que no está en el pedido, en cada línea sin SKU.
    ofrecidos: dict[tuple[int, str], str]
    # (concepto, línea) de los que no se ofrecen porque su número pasa del tope del SKU.
    del_tope: frozenset[tuple[int, str]]


def _que_se_toma(comparacion: Comparacion, pedida) -> _QueSeToma:
    """Los «Tomar … como SKU» de la comparación de las marcadas que se ligan (`comparacion`, la
    misma de los pares): en la línea sin SKU que recibe un concepto por otra regla que el SKU, uno
    por número distinto, y en cada concepto «no está en el pedido», en cada línea sin SKU. No se
    ofrece con un número de más de `TOPE_DEL_SKU` caracteres ni en una línea con SKU. Con
    `?tomar=<concepto>&en=<línea>` (en `pedida`) de uno que se ofrece, el que se va a
    confirmar."""
    ofrecidos: dict[tuple[int, str], str] = {}  # (concepto, línea): el número
    del_tope: set[tuple[int, str]] = set()
    for linea in comparacion.lineas:
        if linea.sku:
            continue
        clave = linea.linea.clave
        tomados: set[str] = set()
        for concepto in linea.conceptos_de_esta_factura:
            numero = skus.limpio(concepto.numero)
            if concepto.pareja != Pareja.LINEA or concepto.por_que == PorQue.SKU or not numero:
                continue
            if len(numero) > TOPE_DEL_SKU:
                del_tope.add((concepto.concepto.pk, clave))
            elif numero not in tomados:
                tomados.add(numero)
                ofrecidos[(concepto.concepto.pk, clave)] = numero
    sin_sku = [x.linea.clave for x in comparacion.lineas if not x.sku]
    no_estan = []
    for concepto in comparacion.no_estan_en_el_pedido:
        numero, motivo = skus.limpio(concepto.numero), ""
        if len(numero) > TOPE_DEL_SKU:
            numero, motivo = "", _PASA_DEL_TOPE
        elif numero and not sin_sku:
            numero, motivo = "", _TODAS_CON_SKU
        for clave in sin_sku if numero else ():
            ofrecidos[(concepto.concepto.pk, clave)] = numero
        no_estan.append(_NoEstaConTomar(numero, motivo))
    return _QueSeToma(
        no_estan=tuple(no_estan),
        por_confirmar=_por_confirmar(comparacion, ofrecidos, pedida),
        ofrecidos=ofrecidos,
        del_tope=frozenset(del_tope),
    )


def _por_confirmar(
    comparacion: Comparacion, ofrecidos: dict[tuple[int, str], str], pedida: Mapping[str, str]
) -> _PorConfirmar | None:
    """El «Tomar» de `?tomar=` y `?en=` (en `pedida`, la dirección), si es uno de los que se
    ofrecen; si no, ninguno."""
    clave = pedida.get("en", "")
    concepto = enviados.entero(pedida.get("tomar"))
    numero = ofrecidos.get((concepto, clave))
    if not numero:
        return None
    linea = next(x.linea for x in comparacion.lineas if x.linea.clave == clave)
    return _PorConfirmar(concepto, numero, clave, linea.descripcion, linea.es_de_la_bolsa)


@require_POST
def tomar_sku(request, pk):
    """Toma como SKU de una línea del pedido (`insumo`: su clave) el número de identificación de
    un concepto de la factura (`sku`), con `tomar_el_sku.tomar`, y vuelve a la pestaña
    «Pedidos por facturar» (ticket #159) con el pedido elegido, el filtro por proveedor, la
    selección (`marcada`, `desplegada` y `resaltada`) y la barra desplegada, donde se pulsó,
    también si se rechazó; los mensajes salen en su lado derecho. Lo toma quien liga en la obra del
    pedido: a quien solo lo abre, 403; a quien no lo abre ni tiene rol en la obra, 404. El mensaje
    es el de la corrección de SKU de hoy; si cambió la pareja de un concepto de una ligada, lo
    avisa."""
    quien = request.user
    pedido = _pedido_que_se_liga(quien, pk)
    seleccion = _Seleccion.enviada(request.POST)
    try:
        tomado = tomar_el_sku.tomar(
            quien,
            pedido,
            enviados.texto(request.POST.get("insumo")),
            enviados.texto(request.POST.get("sku")),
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
            folios = en_lista([f.folio_mostrado for f in tomado.cambiaron])
            de_la = "la ligada" if len(tomado.cambiaron) == 1 else "las ligadas"
            messages.warning(
                request,
                f"Con el SKU nuevo cambió la pareja de un concepto de {de_la} {folios}. "
                f"{LAS_CIFRAS_CAMBIARON}",
            )
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
    pares = _pares_en_la_pestana(candidatas, seleccion, resaltada, barra_desplegada=True)
    return redirect(en_la_pestana(pedido, _proveedor_enviado(request, pedido), pares))


def _404_si_salio_de_la_app(accion):
    """La acción sobre un comprobante que salió de la app mientras esperaba su candado
    (`facturas` ya no lo encuentra al tomarlo: su proveedor perdió la validación) contesta 404,
    como uno que no hay, y no 500. Para las que lo toman: marcar, regresar y desligar."""

    @functools.wraps(accion)
    def envuelta(request, pk):
        try:
            return accion(request, pk)
        except Comprobante.DoesNotExist:
            raise Http404 from None

    return envuelta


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
        return redirect(_en_la_bandeja(factura, "por_ligar", elegida=factura, proveedor=proveedor))
    messages.success(
        request, f"Marcaste la factura {factura.folio_mostrado} como «no es de pedido»."
    )
    siguiente = bandeja_de_facturas.siguiente(request.user, factura, proveedor)
    return redirect(_en_la_bandeja(factura, "por_ligar", elegida=siguiente, proveedor=proveedor))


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
    """Desliga una factura del pedido elegido en «Pedidos por facturar» (`pedido`, su pk) y vuelve
    a la pestaña, con el pedido elegido, el filtro por proveedor con que se pulsó (`proveedor`) y
    lo que quedó pagado (`facturas.lo_que_quedo`). La desliga quien liga en la obra de ese
    pedido: 403 a quien lo abre sin ligar ahí (y al administrador sin rol), 404 a quien no lo abre
    ni tiene rol en la obra y si el pedido no se liga. La factura, entre las que ve en la bandeja
    (404 si no). Si ya no está ligada a ese pedido, lo dice sin tocar nada (`facturas.desligar`):
    también el segundo envío, que no se protege contra el doble envío (ADR 0032)."""
    # Sin un pk que se lea no hay pedido que buscar: `_pedido_que_se_liga` contesta 404.
    del_pedido = enviados.entero(request.POST.get("pedido"))
    pedido = _pedido_que_se_liga(request.user, del_pedido)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    folio = factura.folio_mostrado
    try:
        facturas.desligar(request.user, factura, pedido)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Desligaste {folio}: {facturas.lo_que_quedo(pedido)}")
    return redirect(en_la_pestana(pedido, _proveedor_enviado(request, pedido)))


@require_POST
def revisar_estatus_de_la_factura(request, pk):
    """Consulta al SAT, al momento, el estatus de la factura del detalle y el de su cadena de
    sustituciones (`facturas.revisar_estatus_con_su_cadena`), y vuelve a ella; el mensaje nombra
    las otras de la cadena («También se revisó A1…», «También se revisaron A1 y A3…»). Si el SAT
    está ocupado (`estatus.SatOcupado`), lo dice y no consulta nada. Lo revisa quien abre la
    bandeja de facturas: quien ve el detalle."""
    acceso.FACTURAS.exigir_en_alguna(request.user)
    factura = get_object_or_404(
        bandeja_de_facturas.visibles(request.user).select_related("empresa"),
        pk=pk,
        tipo=TipoDeComprobante.FACTURA,
    )
    proveedor = _proveedor_enviado(request, factura)
    revision = preguntar_al_sat(request, lambda: facturas.revisar_estatus_con_su_cadena(factura))
    if revision is not None:
        _lo_que_respondio_el_sat(request, factura, revision)
    return redirect(
        _en_la_bandeja(factura, _PESTANAS[factura.situacion], elegida=factura, proveedor=proveedor)
    )


def _lo_que_respondio_el_sat(request, factura: Comprobante, revision) -> None:
    """El mensaje de «Revisar estatus» del detalle de `factura`, con lo que respondió el SAT."""
    folio = factura.folio_mostrado
    if revision.respondidos == revision.comprobantes:
        estatus = f"Estatus de la factura {folio} en el SAT: {factura.estatus}."
        if revision.cadena:
            otras = en_lista([f.folio_mostrado for f in revision.cadena])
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


def sacar_comprobante(request, pk):
    """«Sacar de la app» un comprobante que no debió entrar (`sacar_comprobantes.sacar`): solo el
    administrador (`acceso.exigir_que_suba_facturas`; a los demás, 403). Abrirla muestra sus datos
    y el campo del motivo; uno que no está, 404. Enviarla lo saca y vuelve a la bandeja de su
    empresa, en su pestaña, con el mensaje; si se rechaza (sin motivo, ligada, que algún pago
    nombra, o porque cambiaría lo facturado o lo pagado de un pedido), pinta otra vez la pantalla
    con el motivo escrito y el rechazo, sin cambiar nada. Si ya no está (el segundo envío, u otro lo
    sacó), vuelve a la bandeja con «Ese comprobante ya salió de la app.»: no se protege contra el
    doble envío (ADR 0032)."""
    acceso.exigir_que_suba_facturas(request.user)
    suyos = bandeja_de_facturas.visibles(request.user).select_related("empresa")
    if request.method != "POST":
        return _pantalla_de_sacar(request, get_object_or_404(suyos, pk=pk))
    comprobante = suyos.filter(pk=pk).first()
    motivo = enviados.texto(request.POST.get("motivo"))
    try:
        if comprobante is None:
            raise sacar_comprobantes.YaSalio
        sacar_comprobantes.sacar(request.user, comprobante, motivo)
    except sacar_comprobantes.YaSalio as ya_salio:
        messages.info(request, str(ya_salio))
        if comprobante is None:
            return redirect("compras:facturas")
        return redirect(_en_la_bandeja(comprobante, _pestana_de(comprobante)))
    except sacar_comprobantes.SacarRechazado as rechazo:
        return _pantalla_de_sacar(request, comprobante, motivo=motivo, error=str(rechazo))
    messages.success(request, f"Sacaste de la app {sacar_comprobantes.cual(comprobante)}.")
    return redirect(_en_la_bandeja(comprobante, _pestana_de(comprobante)))


def _pantalla_de_sacar(request, comprobante: Comprobante, *, motivo: str = "", error: str = ""):
    return render(
        request,
        "compras/sacar_comprobante.html",
        {
            "comprobante": comprobante,
            "emisor": Proveedor.objects.filter(rfc=comprobante.rfc_emisor).first(),
            "pestana": _pestana_de(comprobante),
            "motivo": motivo,
            "tope": sacar_comprobantes.TOPE_DEL_MOTIVO,
            "error": error,
        },
    )


def _pestana_de(comprobante: Comprobante) -> str:
    """La pestaña de la bandeja donde está `comprobante`: la de su situación, si es factura; la
    de egresos y complementos de pago, si no."""
    return _PESTANAS.get(comprobante.situacion, "egresos_y_pagos")


# La pestaña de la bandeja de cada situación: cada regreso la nombra, porque sin ella la bandeja
# abre en la de pedidos por facturar.
_PESTANAS = {
    SituacionDeLaFactura.POR_LIGAR: "por_ligar",
    SituacionDeLaFactura.LIGADA: "ligadas",
    SituacionDeLaFactura.NO_ES_DE_PEDIDO: "no_son_de_pedido",
}


def _en_la_bandeja(
    factura: Comprobante, pestana: str, elegida=None, proveedor: Proveedor | None = None
) -> str:
    """La bandeja de la empresa de `factura`, en `pestana` (por su clave), con el filtro de
    `proveedor` (sin él, de todos) y el detalle de `elegida` (sin ella, de la primera que
    espera: `bandeja.primera`)."""
    url = f"{reverse('compras:facturas')}?empresa={factura.empresa_id}&pestana={pestana}"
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


def _proveedor_enviado(request, de: Comprobante | Pedido) -> Proveedor | None:
    """El filtro con que se pulsó una acción del detalle de una factura o del pedido elegido, o
    con que se marcó una casilla (`de`; `proveedor` en lo que envía: el formulario o, en la
    respuesta parcial de las casillas, la dirección), como lo lee la bandeja de su empresa: para
    volver a ella con él."""
    enviado = request.GET if request.method == "GET" else request.POST
    del_selector = bandeja_de_facturas.proveedores_de(request.user, de.empresa)
    return _proveedor_pedido(del_selector, enviado.get("proveedor"))


def _empresa_pedida(empresas, pedida: str | None):
    """La empresa de `?empresa=`: la primera si no la pide; 404 si pide una que no hay."""
    if pedida is None:
        return empresas[0] if empresas else None
    empresa = next((e for e in empresas if str(e.pk) == pedida), None)
    if empresa is None:
        raise Http404
    return empresa


# Lo que dice «Subir facturas» si el SAT estaba ocupado: lo subido se guardó sin consultar.
SAT_OCUPADO_AL_SUBIR = (
    "El SAT está ocupado: el estatus de lo que subiste quedó sin consultar; revísalo en un momento."
)


def subir_facturas(request):
    """«Subir facturas»: sube los XML y dice qué pasó con cada uno; si el SAT estaba ocupado
    (`facturas.Subida.sat_ocupado`), lo avisa."""
    acceso.exigir_que_suba_facturas(request.user)
    resultados, error = None, ""
    if request.method == "POST":
        resultados, error = _subir(request.user, request)
    sat_ocupado = resultados is not None and resultados.sat_ocupado
    return _pantalla(
        request,
        resultados=resultados,
        error=error,
        sat_ocupado=SAT_OCUPADO_AL_SUBIR if sat_ocupado else "",
    )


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
                    "codigo": r.codigo,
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


def _subir(quien, request, *, por_el_script: bool = False) -> tuple[facturas.Subida | None, str]:
    """Sube los archivos del campo `xml`: qué pasó con cada uno, o por qué no se subió nada."""
    elegidos = request.FILES.getlist("xml")
    if not elegidos:
        return None, _SIN_ARCHIVOS
    archivos = [(a.name, a) for a in elegidos]
    try:
        return facturas.subir(quien, archivos, por_el_script=por_el_script), ""
    except facturas.SubidaRechazada as rechazo:
        return None, str(rechazo)
