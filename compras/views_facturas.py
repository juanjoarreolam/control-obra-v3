"""Pantallas de facturas de los proveedores y la entrada del script de descarga.

«Facturas», la bandeja (General): la abre quien edita las compras previas en alguna obra y el
administrador (`acceso.FACTURAS`). Se liga desde su pestaña «Pedidos por facturar», eligiendo el
pedido; la tabla «Pedidos a {proveedor}» del detalle de una factura por ligar enlaza a cada pedido
en esa pestaña, con esa factura marcada, desplegada y resaltada; seguir el enlace no liga nada.
Marca «no es de pedido» y regresa a por ligar quien liga en alguna obra. «Ligadas» ya no desliga:
enlaza a la pestaña con su pedido elegido, a quien lo abre ahí.
«Saltar» es una liga a la siguiente que espera: no cambia nada.
«Ligadas» y «No son de pedido» van en páginas de 100, la más nueva primero (`bandeja.en_pagina`).
El pie conserva la empresa, la pestaña, el proveedor y la búsqueda, no la factura abierta. «Revisar
estatus» regresa a la misma página porque regresa a la misma factura, que abre la suya; cambiar de
proveedor, «Regresar a por ligar» y «Sacar de la app» regresan a la primera.
Esas dos pestañas llevan además una búsqueda (`?folio=`): en la serie y el folio juntos y, en la
factura que no trae ninguno de los dos, en su UUID (`bandeja.con_folio`), entre lo que ve quien
mira de la empresa y el proveedor elegidos. Se conserva al cambiar de página, al abrir una factura,
al cambiar de proveedor y al volver de «Revisar estatus»; la sueltan cambiar de pestaña o de
empresa, «Regresar a por ligar» y «Sacar de la app». No cambia los números de las pestañas, de las
empresas ni del menú.
«Pedidos por facturar» va en dos columnas, como «Por ligar»: la lista de pedidos, por el número
de su folio, y el pedido elegido (`?pedido=`). Lo que la persona tiene ahí (las marcadas, las
desplegadas, la resaltada, el filtro, la barra y el «Tomar … como SKU» por confirmar) lo lee, lo
vuelve a escribir en la dirección y lo pinta `estado_de_la_pestana`, que dice qué conserva y qué
suelta cada acción; aquí quedan los permisos, los 404 y los mensajes. Sin JavaScript, «Comparar las
marcadas» es lo que lleva lo marcado a la dirección. Lo abre quien abre la bandeja y, en la obra del
pedido, `acceso.LIGAR_AL_PEDIDO`; lo usa completo quien liga ahí, y los demás, para comparar, sin
Desligar. Uno de otra empresa, que no está emitido ni cerrado o que quien mira no ve, 404.
Las acciones del pedido elegido viven bajo el pedido y vuelven a la pestaña con él elegido y su
mensaje; el rechazo de ligar (el envío de la barra a `ligar_facturas`) la pinta sin redirigir, con
el motivo de cada factura (`_la_pestana_rechazada`). La dirección de la pantalla vieja «Ligar
facturas al pedido» (`/pedidos/<pk>/facturas/`, GET) también lleva a la pestaña (ticket #161).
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
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from cfdi.estatus import SatOcupado
from compras import (
    acceso,
    cuadre,
    estado_de_la_pestana,
    facturas,
    pedidos,
    proveedores,
    sacar_comprobantes,
    token_del_script,
    tomar_el_sku,
)
from compras import bandeja as bandeja_de_facturas
from compras.estado_de_la_pestana import (
    AlLigar,
    Estado,
    con_la_factura,
    del_pedido,
    direccion,
    proveedor_del_filtro,
)
from compras.models import (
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
    `bandeja.primera`). 404 si pide una factura que no ve. «Ligadas» y «No son de pedido» van en
    páginas (`?pagina=`), y la factura pedida abre la suya, diga lo que diga `pagina`
    (`bandeja.en_pagina`), y se buscan por folio (`?folio=`: `bandeja.con_folio`); en las otras
    tres, `pagina` y `folio` no cuentan. La de pedidos por facturar lista
    pedidos (`bandeja.pedidos_por_facturar`), no comprobantes, y a su lado el pedido elegido
    (`?pedido=`; sin él, el primero: `_pestana_de_pedidos`), con los mensajes de la petición en
    su lado derecho."""
    return _bandeja(request, request.GET)


def _bandeja(request, pedida, *, al_ligar: AlLigar | None = None):
    """La bandeja que pide `pedida` (la dirección, `request.GET`, o lo que la arma desde el envío
    rechazado de ligar: `_la_pestana_rechazada`), con `al_ligar` en el lado derecho del pedido
    elegido, si se rechazó ligar desde su barra."""
    quien = request.user
    liga = acceso.FACTURAS.exigir_en_alguna(quien)
    factura_pedida = _factura_pedida(quien, pedida.get("factura"))
    empresa = _empresa_pedida(list(Empresa.objects.all()), pedida.get("empresa"))
    del_selector = bandeja_de_facturas.proveedores_de(quien, empresa) if empresa else []
    proveedor = proveedor_del_filtro(pedida, del_selector)
    pestana = bandeja_de_facturas.PESTANAS.get(
        pedida.get("pestana", bandeja_de_facturas.PEDIDOS_POR_FACTURAR.clave)
    )
    if pestana is None:
        raise Http404
    buscado = _folio_buscado(pedida) if pestana.en_paginas else ""
    contexto = {
        "empresas": bandeja_de_facturas.empresas(quien, proveedor),
        "empresa": empresa,
        "pestana": pestana,
        "proveedores": del_selector,
        "proveedor": proveedor,
        # Lo que cada liga de la bandeja agrega a su dirección para conservar el filtro.
        "con_el_proveedor": _con_el_proveedor(proveedor),
        "buscado": buscado,
        # La búsqueda la conservan las ligas de la lista, no las de la empresa ni las pestañas.
        "con_la_busqueda": _con_la_busqueda(buscado),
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
        estado = estado_de_la_pestana.leer(pedida, del_selector)
        if pedida.get("pedido") and estado.pedido is None:
            raise Http404  # pide un pedido que no se lee
        contexto |= _pestana_de_pedidos(quien, empresa, filas, estado, al_ligar=al_ligar)
        return render(request, "compras/facturas.html", contexto)

    comprobantes = bandeja_de_facturas.de(quien, empresa, pestana, proveedor)
    if not pestana.de_facturas:
        contexto["egresos_y_pagos"] = bandeja_de_facturas.egresos_y_pagos(quien, comprobantes)
        return render(request, "compras/facturas.html", contexto)

    if pestana.en_paginas:
        contexto["pagina"] = pagina = bandeja_de_facturas.en_pagina(
            bandeja_de_facturas.con_folio(comprobantes, buscado),
            pedida.get("pagina"),
            factura_pedida,
        )
        # Lo que lleva el pie; la factura abierta no, porque abriría su propia página.
        contexto["conserva"] = urlencode(
            {"empresa": empresa.pk, "pestana": pestana.clave}
            | ({"proveedor": proveedor.pk} if proveedor else {})
            | ({"folio": buscado} if buscado else {})
        )
        comprobantes = pagina.object_list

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
            # Los que ya no tienen nada por facturar van aparte, plegados.
            enlazados = [
                (p, con_la_factura(p.pedido, elegida, proveedor)) for p in propuestos.pedidos
            ]
            contexto["esperan_factura"] = [par for par in enlazados if par[0].espera_factura]
            contexto["sin_nada_por_facturar"] = [
                par for par in enlazados if not par[0].espera_factura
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
            del_pedido(elegida.pedido, proveedor)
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
    filas: list[bandeja_de_facturas.PedidoPorFacturar],
    estado: Estado,
    *,
    al_ligar: AlLigar | None = None,
) -> dict:
    """«Pedidos por facturar» en dos columnas: la lista (`filas`, por el número del folio) y el
    pedido elegido (el de `estado`; sin él, el primero de la lista), con su lado derecho
    (`estado_de_la_pestana.pestana`, con lo demás de `estado` y, tras un rechazo de ligar,
    `al_ligar`). Uno que no está en la lista va arriba de ella, elegido, con su nota: solo
    mientras sigue elegido, porque la lista no lo trae. 404 si pide uno que no es de esta empresa,
    que no está emitido ni cerrado o que quien mira no ve (`_pedido_elegido`). Sin pedido pedido y
    con la lista vacía, no hay pedido elegido."""
    contexto: dict = {"pedidos_por_facturar": filas, "pedido_elegido": None}
    if estado.pedido is not None:
        pk = estado.pedido
    elif filas:
        pk = filas[0].pedido.pk
    else:
        return contexto
    pedido = _pedido_elegido(quien, pk, empresa)
    lado = estado_de_la_pestana.pestana(
        quien,
        pedido,
        estado,
        ve_costos=puede(quien, Accion.VER_COSTOS, pedido.obra),
        liga=acceso.LIGAR_AL_PEDIDO.edita(quien, pedido.obra),
        al_ligar=al_ligar,
    )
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
    estado = estado_de_la_pestana.leer(request.GET, ()).solo_la_seleccion()
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    resaltada = any(f.pk == estado.resaltada for f in candidatas)
    ancla = f"candidata-{estado.resaltada}" if resaltada else "detalle"
    return redirect(direccion(pedido, estado, candidatas, ancla=ancla))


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
    marcadas = estado_de_la_pestana.leer(request.POST, ()).marcadas
    rechazo = None
    decia_otra_cosa = False
    if isinstance(enviado, doble_envio.Caduco):
        form.add_error(None, str(enviado))  # el token es de otro formulario: no se liga nada
    elif marcadas != _las_del_boton(request.POST):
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
    return _la_pestana_rechazada(request, pedido, AlLigar(form, rechazo))


def _las_del_boton(enviado) -> set[int]:
    """Las marcadas con que se pintó el botón de ligar que se pulsó (`del_boton`, que escribe
    `estado_de_la_pestana`): las que su texto y su suma decían. Vacío si el envío no trae el
    botón: no lo pulsó nadie (Enter en una casilla, por ejemplo)."""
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
    return del_pedido(pedido, _proveedor_enviado(request, pedido))


def _la_pestana_rechazada(request, pedido: Pedido, al_ligar: AlLigar):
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
    pide con htmx al marcar o desmarcar: la barra de lo marcado, calculada en el servidor
    con todas las marcadas juntas (`estado_de_la_pestana.barra_al_marcar`), y, fuera de su lugar
    (`hx-swap-oob`), la liga «Ver sus conceptos» de cada factura con la selección de ahora y la
    barra como va. Sin marcadas que se liguen, la barra no viene y su lugar queda vacío. Deja la
    selección en la dirección de la pestaña (`HX-Replace-Url`), con el filtro por proveedor que
    trae. La pide quien abre el lado derecho del pedido, también quien solo compara: 403 a quien no
    abre la bandeja, 404 si no ve el pedido (`_pedido_elegido`)."""
    quien = request.user
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    barra = estado_de_la_pestana.barra_al_marcar(
        quien,
        pedido,
        _estado_enviado(request, pedido),
        ve_costos=puede(quien, Accion.VER_COSTOS, pedido.obra),
        liga=acceso.LIGAR_AL_PEDIDO.edita(quien, pedido.obra),
    )
    respuesta = render(request, "compras/_barra_al_marcar.html", barra.contexto)
    respuesta["HX-Replace-Url"] = barra.direccion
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
    estado = _estado_enviado(request, pedido)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    ancla = "detalle" if estado.tomar is None else "tomar-sku"
    return redirect(direccion(pedido, estado, candidatas, ancla=ancla))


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
    estado = replace(_estado_enviado(request, pedido), tomar=None)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    revision = preguntar_al_sat(
        request,
        lambda: facturas.revisar_estatus_de_las_marcadas(
            pedido, [f for f in candidatas if f.pk in estado.marcadas]
        ),
    )
    if revision is not None:
        _lo_que_respondio_el_sat_de_las_marcadas(request, revision)
    return redirect(direccion(pedido, estado, candidatas))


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
    estado = _estado_enviado(request, pedido).tras_tomar()
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, estado.marcadas)
    return redirect(direccion(pedido, estado, candidatas))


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
    pk_del_pedido = enviados.entero(request.POST.get("pedido"))
    pedido = _pedido_que_se_liga(request.user, pk_del_pedido)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    folio = factura.folio_mostrado
    try:
        facturas.desligar(request.user, factura, pedido)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Desligaste {folio}: {facturas.lo_que_quedo(pedido)}")
    return redirect(del_pedido(pedido, _proveedor_enviado(request, pedido)))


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
        _en_la_bandeja(
            factura,
            _PESTANAS[factura.situacion],
            elegida=factura,
            proveedor=proveedor,
            buscado=_folio_buscado(request.POST),
        )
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
    factura: Comprobante,
    pestana: str,
    elegida=None,
    proveedor: Proveedor | None = None,
    buscado: str = "",
) -> str:
    """La bandeja de la empresa de `factura`, en `pestana` (por su clave), con el filtro de
    `proveedor` (sin él, de todos), la búsqueda de `buscado` (vacío, ninguna) y el detalle de
    `elegida` (sin ella, de la primera que espera: `bandeja.primera`)."""
    url = f"{reverse('compras:facturas')}?empresa={factura.empresa_id}&pestana={pestana}"
    url += _con_el_proveedor(proveedor) + _con_la_busqueda(buscado)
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


def _folio_buscado(enviado) -> str:
    """Lo que se busca en «Ligadas» y «No son de pedido» (`folio` en `enviado`, la dirección o un
    formulario), sin los espacios de las orillas; vacío si no se busca nada."""
    return enviados.texto(enviado.get("folio")).strip()


def _con_la_busqueda(buscado: str) -> str:
    """Lo que lleva la dirección de la bandeja para conservar la búsqueda de `buscado`."""
    return f"&{urlencode({'folio': buscado})}" if buscado else ""


def _con_el_proveedor(proveedor: Proveedor | None) -> str:
    """Lo que lleva la dirección de la bandeja para conservar el filtro de `proveedor`."""
    return "" if proveedor is None else f"&proveedor={proveedor.pk}"


def _proveedor_enviado(request, de: Comprobante | Pedido) -> Proveedor | None:
    """El filtro con que se pulsó una acción del detalle de una factura o del pedido elegido, o
    con que se marcó una casilla (`de`; `proveedor` en lo que envía: el formulario o, en la
    respuesta parcial de las casillas, la dirección), como lo lee la bandeja de su empresa: para
    volver a ella con él."""
    enviado, del_selector = _lo_enviado(request, de)
    return proveedor_del_filtro(enviado, del_selector)


def _estado_enviado(request, pedido: Pedido) -> Estado:
    """El estado de «Pedidos por facturar» con que se pulsó una acción de `pedido`, el elegido, o
    con que se marcó una casilla: para volver a la pestaña con él."""
    return estado_de_la_pestana.leer(*_lo_enviado(request, pedido))


def _lo_enviado(request, de: Comprobante | Pedido) -> tuple[QueryDict, list[Proveedor]]:
    """Lo que envía una acción de `de` (el formulario o, en un GET, la dirección) y los proveedores
    del selector de su empresa, entre los que se busca el del filtro."""
    enviado = request.GET if request.method == "GET" else request.POST
    return enviado, bandeja_de_facturas.proveedores_de(request.user, de.empresa)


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
