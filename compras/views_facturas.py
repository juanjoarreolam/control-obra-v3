"""Pantallas de facturas de los proveedores y la entrada del script de descarga.

«Facturas», la bandeja (General): la abre quien edita las compras previas en alguna obra y el
administrador (`acceso.FACTURAS`). Ya no liga: se liga desde la pantalla «Ligar facturas al
pedido» de cada pedido, y la tabla «Pedidos a {proveedor}» del detalle de una factura por ligar
enlaza a la de cada uno, con esa factura marcada, desplegada y resaltada; seguir el enlace no
liga nada. Marca «no es de pedido» y regresa a por ligar quien liga en alguna obra. «Ligadas» ya
no desliga: enlaza a la pantalla «Ligar facturas al pedido» de su pedido, a quien la abre.
«Saltar» es una liga a la siguiente que espera: no cambia nada.
«Pedidos por facturar» va en dos columnas, como «Por ligar»: la lista de pedidos, por el número
de su folio, y el pedido elegido (`?pedido=`), con su encabezado compacto, sus facturas por ligar
(las candidatas de hoy en el orden de hoy, de corrido, cada una con su casilla y «Ver sus
conceptos») y sus ligadas (`_lado_derecho`). La selección (`marcada`, `desplegada` y
`resaltada`, y `barra=desplegada` con la barra desplegada) va en la dirección; sin JavaScript,
«Comparar las marcadas» vuelve a la pestaña con ella. La barra de lo marcado (`_barra`) lleva,
desplegada, los pares de la comparación por línea de las marcadas juntas
(`tabla_de_la_comparacion.pares`). Lo abre quien abre la bandeja y «Ligar facturas al pedido» en la
obra del pedido; lo usa completo quien liga ahí, y los demás, para comparar, sin Desligar. Uno de
otra empresa, que no está emitido ni cerrado o que quien mira no ve, 404. Desligar desde ahí
vuelve a la pestaña, con el pedido elegido. Ligar y «Revisar estatus» desde su barra
(`volver=bandeja`) conservan sus acciones bajo el pedido y vuelven a la pestaña con el pedido
elegido: ligar, sin la selección y con el mensaje; su rechazo pinta la pestaña sin redirigir, con
la selección, la barra y el motivo de cada factura (`_la_pestana_rechazada`); su segundo envío,
con el aviso; «Revisar estatus», con la selección y la barra plegada o desplegada (`?barra=`),
como estaba.
«Revisar estatus» en el SAT lo pulsa quien ve el detalle: quien abre la bandeja. Cada quien ve en
ella solo sus comprobantes (`bandeja.visibles`), y cada acción busca el suyo entre ellos: uno que
no ve da 404, como uno que no hay, para que la dirección
no sirva de atajo ni delate que existe. Uno que salió de la app mientras la acción esperaba su
candado (su proveedor perdió la validación) también da 404 (`_404_si_salio_de_la_app`: marcar,
regresar y desligar). «Revisar estatus» no toma candado: si sale mientras se consulta el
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
(«Con esta factura»: `facturas.con_cada_una`). Las candidatas van en tres tramos
(`facturas.en_tres_tramos`): las en pesos que se parecen a alguna línea, por sus pesos emparejados
y, a quien ve costos, por cercanía a la falta por facturar; el grupo plegado «No se parecen a
ninguna línea», abierto si trae una marcada o desplegada; y las de otra moneda. Cada candidata en
pesos dice el resumen de su comparación sola contra las ligadas, también al administrador sin rol
en la obra: no lleva cifras del pedido. Una marcada sale desplegada. A quien ve la leyenda, la fila
de una candidata, también dentro del grupo, dice si otro pedido del proveedor, en las obras donde
liga, le queda mejor («También encaja en…»: `facturas.tambien_encaja`), sin moverla de su lugar.
Con `resaltada` (la factura que llega del enlace de «Por ligar»), su fila sale resaltada; cada fila
lleva su ancla (`candidata-<pk>`). La selección viaja en la dirección: `marcada` y `desplegada`,
cada una repetida por factura; las
que no son candidatas se ignoran, salvo la marcada que ya no se liga (el SAT la reportó cancelada),
que se queda con su motivo y sin leyenda. Quien liga liga las marcadas de un golpe
(`facturas.ligar_varias`): el formulario lleva la selección, la huella de las cifras que se leyó al
pintar y el token del registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032), así que su segundo envío no liga nada y vuelve a la pantalla con
el mensaje. Si no se liga ninguna, la pantalla se repinta, con las cifras de ahora, la selección y
el motivo de cada factura; una marcada que ya no está disponible no dice cuál era. Desligar vive
aquí: cada ligada, también la que ya no cuenta, lleva su Desligar a quien liga, con el aviso de lo
que movería (`facturas.al_desligar`, «con lo pagado al» momento en que se pintó), y vuelve aquí con
lo que quedó; no se protege contra el doble envío (ADR 0032): el segundo dice que ya no está ligada
a este pedido. «Revisar estatus de las marcadas» lo pulsa quien liga en la obra del pedido: consulta
al SAT sin transacción, candados ni turno, y vuelve a la pantalla con la selección.
Las casillas van en un solo formulario, que envía por POST las marcadas en ese momento con el botón
que se pulse: el de ligar (el de la suma de lo marcado, el único de la pantalla), «Revisar estatus
de las marcadas» o «Comparar las marcadas» (`comparar_las_marcadas`), que solo vuelve con la
selección en la dirección: es lo que da la suma sin JavaScript. El botón de ligar lleva consigo las
marcadas con que se pintó (`del_boton`): si las casillas que llegan no son esas (se marcó o se
desmarcó sin que nada lo repintara: sin JavaScript, o con la respuesta parcial fallida o en
camino), no se liga ninguna y la pantalla se repinta con la selección que llegó, su suma y su
botón; nunca se liga un conjunto distinto del que decía. Enter en una casilla envía el formulario
con su primer botón, que no se ve y compara: tampoco liga. Con «Ver las N líneas del pedido»
abierto, la selección que viaja lleva `lineas=todas`.
A quien liga, cada línea de la tabla de la comparación lleva sus «Tomar <número> como SKU», y
cada concepto «no está en el pedido», la lista de las líneas sin SKU. Pulsar «Tomar» repinta la
pantalla con `?tomar=<concepto>&en=<línea>`, que pide confirmarlo con su aviso; confirmar es otra
petición (`tomar_sku`: `tomar_el_sku.tomar`, que toma el candado del pedido) y vuelve con la
selección. «Confirmar» y «Cancelar» son botones del formulario de las casillas: llevan las marcadas
en ese momento, no las de cuando se pulsó «Tomar». La respuesta parcial de las casillas repinta
los «Tomar» con la tabla.

La entrada del script (ADR 0025) sube como «Subir facturas», sin sesión: con el token en la
cabecera `Authorization: Bearer …`, y contesta en JSON. Un envío sin archivos es la pregunta del
script (ADR 0033): lo único que el token lee de la app, sin facturas, nombres ni importes.
"""

import functools
from collections.abc import Callable, Iterable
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

from compras import (
    acceso,
    comparacion_por_linea,
    cuadre,
    facturas,
    lo_marcado,
    lo_que_tiene_el_pedido,
    pedidos,
    proveedores,
    skus,
    tabla_de_la_comparacion,
    token_del_script,
    tomar_el_sku,
)
from compras import bandeja as bandeja_de_facturas
from compras.comparacion_por_linea import Comparacion, ConceptoComparado, Pareja, PorQue
from compras.insumo_del_pedido import InsumoDelPedido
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

    lista = cuadre.con_sustituta(comprobantes)  # cada una, marcada si otra la sustituye
    elegida = next((f for f in lista if f.pk == factura_pedida), bandeja_de_facturas.primera(lista))
    contexto |= {
        "facturas": lista,
        "elegida": elegida,
        "conceptos": list(elegida.conceptos.all()) if elegida else [],
    }
    if elegida is not None and elegida.situacion == SituacionDeLaFactura.POR_LIGAR:
        # Una cancelada en el SAT o sustituida ya no se liga: no se le proponen pedidos.
        propuestos = None if cuadre.ya_no_cuenta(elegida) else facturas.propuestos(quien, elegida)
        contexto["propuestos"] = propuestos
        if propuestos is not None:
            # Cada uno enlaza a la pestaña de pedidos, con él elegido y esta factura a la vista.
            contexto["a_la_pestana"] = [
                (p, _a_la_pestana(p.pedido, elegida, proveedor)) for p in propuestos.pedidos
            ]
        contexto["saltar"] = bandeja_de_facturas.siguiente(quien, elegida, proveedor)
    if elegida is not None and elegida.pedido_id:
        contexto["abre_el_pedido"] = acceso.PEDIDOS.abre(quien, elegida.pedido.obra)
        # Desligar vive en «Ligar facturas al pedido»: «Ligadas» enlaza a ella, a quien la abre.
        contexto["abre_la_pantalla"] = acceso.LIGAR_AL_PEDIDO.abre(quien, elegida.pedido.obra)
    return render(request, "compras/facturas.html", contexto)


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
    lado = _lado_derecho(
        quien,
        pedido,
        proveedor,
        _Seleccion.enviada(pedida).sin_todas(),
        resaltada=enviados.entero(pedida.get("resaltada")),
        barra_desplegada=_barra_desplegada(pedida),
        al_ligar=al_ligar,
        pedida=pedida,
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
    «Ligar facturas al pedido» en su obra (`acceso.LIGAR_AL_PEDIDO`): no lo ve, como
    `?factura=` con una que no ve."""
    pedidos = Pedido.objects.select_related("obra", "proveedor", "empresa").prefetch_related(
        "renglones"
    )
    if empresa is not None:
        pedidos = pedidos.filter(empresa=empresa)
    pedido = get_object_or_404(pedidos.filter(estado__in=facturas.PEDIDOS_QUE_SE_LIGAN), pk=pk)
    if not acceso.LIGAR_AL_PEDIDO.abre(quien, pedido.obra):
        raise Http404
    return pedido


def _lado_derecho(
    quien,
    pedido: Pedido,
    proveedor: Proveedor | None,
    seleccion: "_Seleccion | None" = None,
    *,
    resaltada: int | None = None,
    barra_desplegada: bool = False,
    al_ligar: "_AlLigar | None" = None,
    pedida=None,
) -> dict:
    """Lo que pinta el lado derecho de la pestaña con `pedido` elegido
    (`compras/_pedido_elegido.html`): el lugar del mensaje, el encabezado compacto, lo que tiene
    el pedido (`compras.lo_que_tiene_el_pedido`, que no depende de lo marcado), las facturas
    por ligar (`_facturas_por_ligar`, con `seleccion` y `resaltada`) y las ligadas. Lo abre
    quien abre la bandeja y «Ligar facturas al pedido» en la obra del pedido; desliga
    (`desliga`) solo quien liga en ella. Los montos del pedido (`cuadre`, `se_emitio`) solo
    llegan a quien ve costos en su obra; las ligadas, con sus importes, a todos los que lo abren.
    Las otras ligadas del proveedor enlazan a su pedido en la pestaña, con el filtro de
    `proveedor`. Tras un rechazo de ligar desde la barra (`al_ligar`), el formulario con su
    token y sus errores, y el motivo de cada factura, como los pintaba «Ligar facturas al
    pedido». Con el «Tomar … como SKU» que se pulsó en la barra (`tomar` y `en` en `pedida`, la
    dirección), su confirmación dentro del par."""
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    desliga = acceso.LIGAR_AL_PEDIDO.edita(quien, obra)
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    ligadas = del_cuadre.facturas if del_cuadre else cuadre.ligadas(pedido)
    # El aviso de lo que mueve desligar cada una, solo a quien desliga (liga ya incluye ver
    # costos): «con lo pagado al» momento en que se pinta.
    al_desligar = facturas.al_desligar(pedido, ligadas) if desliga else {}
    # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
    tuvo_recepciones = pedido.recepciones.exists() if ve_costos else False
    return {
        "pedido": pedido,
        "desliga": desliga,
        # Los montos del pedido ni siquiera llegan a la plantilla de quien no ve costos.
        "cuadre": del_cuadre,
        "tuvo_recepciones": tuvo_recepciones,
        # Ligar, desde la barra (ticket #155), envía a la acción de hoy (`ligar_facturas`), con el
        # token del registro común y la huella de las cifras al pintar: solo a quien liga. Tras un
        # rechazo, el mismo formulario, con el token que llegó y sus errores.
        "form": (al_ligar.form if al_ligar else doble_envio.ConToken()) if desliga else None,
        "no_se_ligo": [m.texto for m in al_ligar.rechazo.motivos]
        if al_ligar and al_ligar.rechazo
        else [],
        "huella": facturas.huella(del_cuadre) if desliga else "",
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(
            quien, pedido, a=lambda otro: _en_la_pestana(otro, proveedor)
        ),
        # Sus líneas con lo que les trajeron las ligadas; el precio, solo a quien ve costos.
        "lo_que_tiene": lo_que_tiene_el_pedido.de(pedido, ve_costos=ve_costos),
        "ligadas": ligadas,
        "con_su_aviso": [(f, al_desligar.get(f.pk)) for f in ligadas],
        "ahora": timezone.now(),
    } | _facturas_por_ligar(
        quien,
        pedido,
        proveedor,
        seleccion or _Seleccion(),
        resaltada=resaltada,
        del_cuadre=del_cuadre,
        tuvo_recepciones=tuvo_recepciones,
        liga=desliga,
        barra_desplegada=barra_desplegada,
        pedida=pedida or {},
    )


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
    Marcar no la despliega."""

    factura: Comprobante
    marcada: bool
    desplegada: bool
    resaltada: bool
    alternar: str
    ya_no_se_liga: str


def _facturas_por_ligar(
    quien,
    pedido: Pedido,
    proveedor: Proveedor | None,
    seleccion: "_Seleccion",
    *,
    resaltada: int | None,
    del_cuadre: cuadre.Cuadre | None,
    tuvo_recepciones: bool,
    liga: bool,
    barra_desplegada: bool = False,
    pedida=None,
) -> dict:
    """Las facturas por ligar del lado derecho (`por_ligar`): las candidatas de hoy
    (`facturas.candidatas`, con las marcadas aunque ya no cuenten), en el orden de hoy, de
    corrido (`facturas.en_tres_tramos`, sin los rótulos de sus tramos). La cercanía a la falta
    por facturar entra al orden solo con el cuadre (`del_cuadre`, el de quien ve costos). Con lo
    de la selección que el formulario de las casillas lleva en campos ocultos (`desplegadas` y
    `resaltada`, solo de las candidatas) y la barra de lo marcado (`_barra`, plegada o
    desplegada: `barra_desplegada`; a quien liga, con sus «Tomar … como SKU» y, si se pulsó uno,
    `tomar` y `en` en `pedida`, su confirmación). Consultas fijas, sean cuantas sean las
    candidatas, las marcadas y las desplegadas."""
    tramos = facturas.en_tres_tramos(
        pedido,
        facturas.candidatas(quien, pedido, seleccion.marcadas),
        con_la_falta=del_cuadre is not None,
    )
    candidatas = [c.factura for c in tramos.todas]
    en_pantalla = _SeleccionEnPantalla.de(candidatas, seleccion)
    resaltada = _resaltada_entre(candidatas, resaltada)
    return {
        "por_ligar": [
            _PorLigar(
                factura=f,
                marcada=f.pk in seleccion.marcadas,
                desplegada=f.pk in seleccion.desplegadas,
                resaltada=f.pk == resaltada,
                alternar=_alternar(pedido, proveedor, candidatas, seleccion, resaltada, f),
                ya_no_se_liga=en_pantalla.ya_no_se_ligan.get(f.pk, ""),
            )
            for f in candidatas
        ],
        "desplegadas": [f.pk for f in candidatas if f.pk in seleccion.desplegadas],
        "resaltada": resaltada,
        "barra": _barra(
            pedido,
            en_pantalla,
            del_cuadre,
            tuvo_recepciones=tuvo_recepciones,
            liga=liga,
            desplegada=barra_desplegada,
            ve_costos=del_cuadre is not None,
            al_tomar=_al_tomar(pedido, proveedor, candidatas, seleccion, resaltada, pedida or {})
            if liga
            else None,
        ),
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
) -> str:
    """La dirección de «Ver sus conceptos» (u «Ocultar sus conceptos») de `factura` en la
    pestaña: la selección con ella desplegada o plegada, y su ancla."""
    pares = _pares_en_la_pestana(candidatas, seleccion.alternando(factura.pk), resaltada)
    return _en_la_pestana(pedido, proveedor, pares, ancla=f"candidata-{factura.pk}")


@dataclass(frozen=True)
class _Barra:
    """La barra de la pestaña (tickets #155 y #157), con al menos una marcada que se liga: cuántas
    son y, a quien ve costos en la obra del pedido, cómo dejarían el pedido (`marcado`,
    `lo_marcado.LoMarcado`; None a los demás). A quien liga (`liga`), Ligar, con las marcadas
    con que se pintó (`del_boton`), y Revisar estatus. Desplegada (`desplegada`, plegada o
    desplegada como estaba: viaja en el formulario de las casillas, `estado`, y en la dirección,
    `?barra=`, para que las acciones vuelvan con ella así, `_barra_desplegada`), los pares de la
    comparación de las marcadas que se ligan, juntas (`tabla_de_la_comparacion.Pares`; a quien
    liga, con sus «Tomar … como SKU», ticket #159), y el pie del pedido, solo a quien ve costos
    (`pie`)."""

    cuantas: int
    marcado: lo_marcado.LoMarcado | None
    liga: bool
    del_boton: str
    pares: tabla_de_la_comparacion.Pares
    pie: "_Pie | None"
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


def _barra(
    pedido: Pedido,
    en_pantalla: "_SeleccionEnPantalla",
    del_cuadre: cuadre.Cuadre | None,
    *,
    tuvo_recepciones: bool,
    liga: bool,
    desplegada: bool = False,
    ve_costos: bool,
    al_tomar: "_AlTomar | None" = None,
) -> _Barra | None:
    """La barra de lo marcado en `en_pantalla` (None si ninguna marcada se liga: no sale), con lo
    recibido del cuadre (`del_cuadre`, solo de quien ve costos) y si el pedido tuvo recepciones,
    y los pares de la comparación de las marcadas juntas, para quien ve costos en la obra del
    pedido (`ve_costos`) o no. La marcada que ya no se liga no cuenta
    (`_SeleccionEnPantalla.se_ligan`): ni en la suma ni en los pares. Con `al_tomar` (a quien
    liga), los pares llevan sus «Tomar … como SKU» (`_pares_con_tomar`). Las consultas de
    `lo_marcado.de` y de `comparacion_por_linea.de`, sean cuantas sean las marcadas."""
    se_ligan = en_pantalla.se_ligan
    if not se_ligan:
        return None
    comparacion = comparacion_por_linea.de(pedido, se_ligan, ve_costos=ve_costos)
    pares = tabla_de_la_comparacion.pares(comparacion, ve_costos=ve_costos)
    if al_tomar is not None:
        pares = _pares_con_tomar(pedido, pares, comparacion, al_tomar)
    return _Barra(
        cuantas=len(se_ligan),
        marcado=_lo_marcado(pedido, en_pantalla, del_cuadre, tuvo_recepciones=tuvo_recepciones)
        if del_cuadre is not None
        else None,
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
    pedida: object


def _al_tomar(
    pedido: Pedido,
    proveedor: Proveedor | None,
    candidatas: list[Comprobante],
    seleccion: "_Seleccion",
    resaltada: int | None,
    pedida,
) -> _AlTomar:
    """El `_AlTomar` de la pestaña con `pedido` elegido, el filtro de `proveedor` y esta
    selección: «Tomar» solo se pulsa con la barra desplegada, y así vuelve, con el ancla en la
    confirmación."""

    def direccion(mas: list[tuple[str, object]]) -> str:
        pares = _pares_en_la_pestana(candidatas, seleccion, resaltada, barra_desplegada=True)
        return _en_la_pestana(pedido, proveedor, [*pares, *mas], ancla="tomar-sku")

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
    pedido: Pedido,
    pares: tabla_de_la_comparacion.Pares,
    comparacion: Comparacion,
    al_tomar: _AlTomar,
) -> tabla_de_la_comparacion.Pares:
    """`pares` con el «Tomar … como SKU» de cada par que lo ofrece, con las reglas de hoy
    (`_tomar_en_pantalla`, sobre la misma `comparacion`): en una línea sin SKU, el del primer
    concepto de cada número que llegó por otra regla; en cada concepto que no está en el pedido,
    con la lista de las líneas sin SKU. El que se pulsó lleva su confirmación."""
    tomar = _tomar_en_pantalla(
        pedido,
        comparacion,
        [],
        al_tomar.pedida,
        confirmar=lambda concepto, clave: al_tomar.direccion([("tomar", concepto), ("en", clave)]),
    )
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
    en su renglón. Conserva el filtro de `proveedor` cuando es el del pedido."""
    del_pedido = (
        proveedor if proveedor is not None and proveedor.pk == pedido.proveedor_id else None
    )
    pares = [("marcada", factura.pk), ("desplegada", factura.pk), ("resaltada", factura.pk)]
    return _en_la_pestana(pedido, del_pedido, pares, ancla=f"candidata-{factura.pk}")


def _en_la_pestana(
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
    """La selección de la pantalla de ligar, como viaja en la dirección y en el formulario de las
    casillas: las marcadas y las desplegadas (`marcada` y `desplegada`, cada una repetida por
    factura: sus pk) y si se pidieron todas las líneas a la vista (`lineas=todas`, «Ver las N
    líneas del pedido»). Si la barra va desplegada no es de la selección: viaja aparte (`barra`,
    `_barra_desplegada`)."""

    marcadas: frozenset[int] = frozenset()
    desplegadas: frozenset[int] = frozenset()
    todas: bool = False

    @classmethod
    def enviada(cls, enviado) -> "_Seleccion":
        """La que llegó en la dirección (`request.GET`) o en el formulario de las casillas
        (`request.POST`), que la lleva consigo."""
        return cls(
            frozenset(enviados.enteros(enviado.getlist("marcada"))),
            frozenset(enviados.enteros(enviado.getlist("desplegada"))),
            enviado.get("lineas") == "todas",
        )

    def alternando(self, pk: int) -> "_Seleccion":
        """La misma, con esa candidata desplegada si estaba plegada y plegada si no."""
        return replace(self, desplegadas=self.desplegadas ^ {pk})

    def con_todas(self) -> "_Seleccion":
        """La misma, con todas las líneas a la vista."""
        return replace(self, todas=True)

    def sin_todas(self) -> "_Seleccion":
        """La misma, sin `lineas=todas`: la pestaña no la lleva."""
        return replace(self, todas=False)

    def pares(self, candidatas: Iterable[Comprobante]) -> list[tuple[str, object]]:
        """Los pares de su dirección, solo de `candidatas` y en su orden; con `todas`, también
        `lineas=todas`."""
        candidatas = list(candidatas)
        pares: list[tuple[str, object]] = [
            ("marcada", f.pk) for f in candidatas if f.pk in self.marcadas
        ] + [("desplegada", f.pk) for f in candidatas if f.pk in self.desplegadas]
        if self.todas:
            pares.append(("lineas", "todas"))
        return pares


@dataclass(frozen=True)
class _SeleccionEnPantalla:
    """La selección puesta sobre las candidatas de un pintado (la pantalla o la respuesta parcial
    de las casillas). Aquí se pregunta, una sola vez por pintado, cuáles ya no se ligan
    (`facturas.ya_no_se_liga`: la marcada que el SAT reportó cancelada o que otra sustituye): se
    quedan con su casilla y su motivo, y no entran a la suma ni al botón, a la comparación por
    línea, a la leyenda «Con esta factura» ni a «También encaja en…»."""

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

    def pares(self) -> list[tuple[str, object]]:
        """Los pares de la dirección de la selección, para los formularios que la llevan."""
        return self.seleccion.pares(self.candidatas)

    def direccion(self, pedido: Pedido, seleccion: _Seleccion | None = None) -> str:
        """La pantalla de ligar de `pedido` con la selección (o con `seleccion`, otra sobre las
        mismas candidatas)."""
        return _con_la_seleccion(pedido, self.candidatas, seleccion or self.seleccion)


@dataclass(frozen=True)
class _Candidata:
    """Una candidata en la pantalla de ligar: si va marcada y desplegada, la dirección que la
    despliega o la pliega sin tocar lo demás de la selección (`alternar`; None en una marcada, que
    no se pliega) y, tras un rechazo de ligar, las marcadas a las que sustituye (`sustituye`: sus
    folios, o "").

    Una marcada sale desplegada cuando la pantalla se pinta. La que se marca después con su
    casilla se queda como estaba, con su liga «Ver sus conceptos», hasta el siguiente pintado: la
    respuesta parcial de las casillas no trae filas (#136), solo la suma, la tabla de líneas y la
    liga de cada candidata."""

    factura: Comprobante
    marcada: bool
    desplegada: bool
    alternar: str | None
    # Su leyenda «Con esta factura», solo en pesos y a quien ve costos en la obra del pedido.
    con_esta: facturas.ConEstaFactura | None
    # El resumen de su comparación sola contra las ligadas; None en otra moneda.
    resumen: str | None
    ya_no_se_liga: str  # por qué la marcada ya no se liga (`facturas.ya_no_se_liga`), o ""
    # «También encaja en…», si otro pedido del proveedor le queda mejor; con la leyenda.
    tambien_encaja: facturas.TambienEncaja | None
    sustituye: str = ""
    # La que llega del enlace de la tabla «Pedidos a {proveedor}» de «Por ligar».
    resaltada: bool = False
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
    # A quien liga: sus «Tomar … como SKU» (None a los demás).
    tomar: "_TomarEnLaLinea | None" = None


def _en_pantalla(
    linea: InsumoDelPedido,
    *,
    tuvo_recepciones: bool,
    ve_costos: bool,
    comparada: tabla_de_la_comparacion.LineaEnLaTabla,
    tomar: "_TomarEnLaLinea | None" = None,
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
        tomar=tomar,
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


def _otras_ligadas(quien, pedido: Pedido, a=None) -> _OtrasLigadas | None:
    """None si no hay ninguna: el renglón no sale. Cada una a la vista enlaza a `a(su pedido)`;
    sin `a`, a la pantalla «Ligar facturas al pedido» de su pedido."""
    otras = facturas.ligadas_a_otros_pedidos(pedido)
    if not otras:
        return None
    donde_abre = set(
        acceso.LIGAR_AL_PEDIDO.obras_donde_abre(quien)
        .filter(pk__in={f.pedido.obra_id for f in otras})
        .values_list("pk", flat=True)
    )
    a = a or (lambda otro: reverse("compras:ligar_facturas", args=[otro.pk]))
    a_la_vista = [(f, a(f.pedido)) for f in otras if f.pedido.obra_id in donde_abre]
    return _OtrasLigadas(len(otras), a_la_vista, len(otras) - len(a_la_vista))


def _se_emitio(pedido: Pedido) -> Decimal | None:
    """El total con IVA de lo emitido, si lo que sigue pedido vale menos."""
    emitido = pedido.total_al_emitirlo
    return emitido if pedido.total < emitido else None


# Lo que dice la pantalla de ligar cuando se repinta porque cambiaron sus cifras: todo (el orden,
# las leyendas y los resúmenes) se recalcula en cada repintado.
LAS_CIFRAS_CAMBIARON = "Las cifras cambiaron: se reordenaron las candidatas."

# El envío de ligar trae unas casillas y el botón que se pulsó decía otras.
LO_MARCADO_CAMBIO = (
    "Lo marcado no era lo que decía el botón: no se ligó ninguna. "
    "Revisa la suma y vuelve a pulsar el botón."
)

# El resto del mensaje del segundo envío del formulario de ligar (`doble_envio.informar`).
_OTRAS_FACTURAS = "no se ligaron otras facturas. Para ligar otras, abre la pantalla de nuevo."


def ligar_facturas(request, pk):
    """«Ligar facturas al pedido»: su encabezado (con los montos, solo a quien ve costos en su
    obra), sus líneas (`insumo_del_pedido.lineas_de_varios`) con lo que sigue pedido y lo
    recibido y la comparación por línea de las marcadas (`tabla_de_la_comparacion`), sus candidatas
    (`facturas.candidatas`) en sus tres tramos (`facturas.en_tres_tramos`), plegadas salvo las
    marcadas y las desplegadas, cada una con el resumen de su comparación (a quien ve costos,
    también con su leyenda «Con esta factura»; la desplegada sin marcar, con su comparación sola),
    y todas sus ligadas, también las que ya no cuentan. Con `?marcada=` y `?desplegada=`, la
    selección; marcar no mueve ninguna fila; con `?lineas=todas`, todas las líneas a la vista; con
    `?resaltada=`, la candidata que llega del enlace de «Por ligar», resaltada.

    El envío liga las marcadas de un golpe (`facturas.ligar_varias`): las casillas marcadas al
    pulsar el botón, con la huella de las cifras que se leyó al pintar y el token del registro
    común del doble envío. Después del permiso, y antes de nada más, pregunta si su formulario ya
    se envió; si sí, lo dice y vuelve a la pantalla del pedido. Si liga, vuelve a ella con el
    mensaje de cómo quedó la falta por facturar. Si no, se repinta con las cifras de ahora, la
    selección y el motivo de cada factura, y lo dice si las cifras cambiaron; antes de mostrar el
    rechazo vuelve a preguntar.

    Solo liga el conjunto que decía el botón que se pulsó (`del_boton`, las marcadas con que se
    pintó): si las casillas que llegan son otras, o el envío no trae el botón, no llama a
    `ligar_varias`, lo dice (`LO_MARCADO_CAMBIO`) y repinta la pantalla con la selección que
    llegó, sin gastar el formulario."""
    quien = request.user
    envia = request.method == "POST"
    pedido, liga = _pedido_que_se_liga(quien, pk, envia=envia)
    if envia:
        return _ligar_las_marcadas(request, pedido)
    return _pantalla_de_ligar(
        request,
        pedido,
        liga=liga,
        seleccion=_Seleccion.enviada(request.GET),
        form=doble_envio.ConToken() if liga else None,
        resaltada=enviados.entero(request.GET.get("resaltada")),
    )


def _ligar_las_marcadas(request, pedido: Pedido):
    """El envío de la pantalla de ligar, de quien liga en la obra del pedido."""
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
    if _desde_la_bandeja(request):
        return _la_pestana_rechazada(request, pedido, _AlLigar(form, rechazo))
    return _pantalla_de_ligar(
        request,
        pedido,
        liga=True,
        seleccion=_Seleccion.enviada(request.POST),
        form=form,
        rechazo=rechazo,
    )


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
    """El segundo envío del formulario de ligar: el mensaje, informativo, y la pantalla del
    pedido, o la pestaña con él elegido si se envió desde su barra."""
    doble_envio.informar(request, _OTRAS_FACTURAS)
    return redirect(_al_volver_de_ligar(request, pedido))


def _desde_la_bandeja(request) -> bool:
    """Si la acción se pulsó en «Pedidos por facturar» (su formulario de las casillas lleva
    `volver=bandeja`), y no en «Ligar facturas al pedido»."""
    return request.POST.get("volver") == "bandeja"


def _al_volver_de_ligar(request, pedido: Pedido) -> str:
    """Adónde vuelve el envío de ligar que ligó, o el segundo envío: desde la barra (ticket #156),
    a la pestaña con `pedido` elegido y el filtro por proveedor con que se pulsó, sin la
    selección (lo marcado ya se ligó: la barra se va); desde la pantalla vieja, a ella."""
    if _desde_la_bandeja(request):
        return _en_la_pestana(pedido, _proveedor_enviado(request, pedido))
    return reverse("compras:ligar_facturas", args=[pedido.pk])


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
    $X», con el peso del cuadre hacia los dos lados (`cuadre.como_queda`), la regla del botón."""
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
    return f"Ligaste {de_facturas} al {pedido.folio}: {queda}"


def _pantalla_de_ligar(
    request,
    pedido: Pedido,
    *,
    liga: bool,
    seleccion: _Seleccion,
    form: doble_envio.ConToken | None,
    rechazo: facturas.NoSeLigoNinguna | None = None,
    resaltada: int | None = None,
):
    """La pantalla de ligar de `pedido` con esta selección, pintada con las cifras de ahora. Tras
    un rechazo de ligar (`rechazo`), con el motivo de cada factura y, en la sustituta de una
    marcada, su aviso."""
    quien = request.user
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    # Las que no son candidatas no se pintan ni viajan en las ligas: solo se recorren candidatas.
    # La marcada que ya no se liga (el SAT la reportó cancelada) se queda, con su motivo.
    # Tras un rechazo de ligar, la marcada que ya no está disponible se va sin decir cuál era.
    # La leyenda y la cercanía salen de la falta por facturar, un monto del pedido: solo a quien
    # ve costos en su obra. A los demás, por pesos emparejados y antigüedad.
    tramos = facturas.en_tres_tramos(
        pedido,
        facturas.candidatas(quien, pedido, seleccion.marcadas if rechazo is None else ()),
        con_la_falta=ve_costos,
    )
    candidatas = [c.factura for c in tramos.todas]
    en_pantalla = _SeleccionEnPantalla.de(candidatas, seleccion)
    # Solo de las que llevan leyenda (sin costos, ninguna) y se ligan: la que ya no se liga no dice
    # cómo quedaría si se ligara, ni este pedido ni otro; dice por qué no. Después de ordenar: el
    # aviso no mueve el orden.
    con_cada_una = {
        c.factura.pk: c.con_esta
        for c in tramos.todas
        if c.con_esta and c.factura.pk not in en_pantalla.ya_no_se_ligan
    }
    tambien = facturas.tambien_encaja(quien, pedido, candidatas, con_cada_una)
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    lineas = _lineas_del_pedido(
        pedido,
        en_pantalla,
        ve_costos=ve_costos,
        # «Tomar <número> como SKU», solo a quien liga.
        con_tomar=request.GET if liga else None,
    )
    solas = lineas["tabla"].solas
    ligadas = del_cuadre.facturas if del_cuadre else cuadre.ligadas(pedido)
    # El aviso de lo que mueve desligar cada una, solo a quien desliga (liga ya incluye ver
    # costos): «con lo pagado al» momento en que se pinta.
    al_desligar = facturas.al_desligar(pedido, ligadas) if liga else {}
    motivos = rechazo.motivos if rechazo else []
    sustituye: dict[int, list[str]] = {}
    for motivo in motivos:
        if motivo.sustituta is not None:
            sustituye.setdefault(motivo.sustituta.pk, []).append(motivo.factura.folio_mostrado)

    def en_la_pantalla(c: facturas.EnSuTramo) -> _Candidata:
        f = c.factura
        marcada = f.pk in seleccion.marcadas
        return _Candidata(
            factura=f,
            marcada=marcada,
            desplegada=marcada or f.pk in seleccion.desplegadas,
            alternar=None if marcada else en_pantalla.direccion(pedido, seleccion.alternando(f.pk)),
            con_esta=con_cada_una.get(f.pk),
            resumen=c.comparada.resumen.texto if c.comparada else None,
            ya_no_se_liga=en_pantalla.ya_no_se_ligan.get(f.pk, ""),
            tambien_encaja=tambien.get(f.pk),
            sustituye=en_lista(sustituye.get(f.pk, [])),
            resaltada=f.pk == resaltada,
            sola=solas.get(f.pk),
        )

    no_se_parecen = [en_la_pantalla(c) for c in tramos.no_se_parecen]
    contexto = {
        "pedido": pedido,
        "obra": obra,
        "liga": liga,
        "en_la_obra": puede(quien, Accion.VER_OBRA, obra),
        "abre_el_pedido": acceso.PEDIDOS.abre(quien, obra),
        # Los montos del pedido ni siquiera llegan a la plantilla de quien no ve costos.
        "cuadre": del_cuadre,
        "ligadas": ligadas,
        "con_su_aviso": [(f, al_desligar.get(f.pk)) for f in ligadas],
        "ahora": timezone.now(),
        "candidatas": candidatas,
        "se_parecen": [en_la_pantalla(c) for c in tramos.se_parecen],
        "no_se_parecen": no_se_parecen,
        # El grupo sale abierto si trae alguna marcada o desplegada.
        "abre_el_grupo": any(c.desplegada for c in no_se_parecen),
        "otra_moneda": [en_la_pantalla(c) for c in tramos.otra_moneda],
        "desplegadas": [f.pk for f in candidatas if f.pk in seleccion.desplegadas],
        # Si se pidieron todas las líneas: el formulario de las casillas lo lleva consigo.
        "todas": seleccion.todas,
        **lineas,
        "se_emitio": _se_emitio(pedido) if ve_costos else None,
        "otras_ligadas": _otras_ligadas(quien, pedido),
        # La suma de lo marcado y el botón, solo a quien liga (que ve costos en la obra).
        "lo_marcado": _lo_marcado(
            pedido, en_pantalla, del_cuadre, tuvo_recepciones=lineas["tuvo_recepciones"]
        )
        if liga
        else None,
        "del_boton": en_pantalla.del_boton,
        "no_se_ligo": [m.texto for m in motivos],
        "form": form,
        # Lo que se leyó de las cifras al pintar: el envío de ligar la lleva. Solo a quien liga,
        # que ve costos.
        "huella": facturas.huella(del_cuadre) if liga else "",
    }
    return render(request, "compras/ligar_facturas.html", contexto)


def marcadas_al_ligar(request, pk):
    """La respuesta parcial de las casillas de «Ligar facturas al pedido», que la pantalla pide
    con htmx al marcar o desmarcar: la suma de lo marcado y el texto del botón (`lo_marcado.de`)
    y la tabla de líneas con la comparación por línea (`tabla_de_la_comparacion`), calculadas con
    todas las marcadas juntas; el navegador solo las pinta. La tabla y las ligas que despliegan
    cada candidata (que llevan la selección) llegan fuera de su lugar (`hx-swap-oob`). Deja la
    selección en la dirección (`HX-Replace-Url`). La marcada que ya no se liga (el SAT la reportó
    cancelada) sigue en la selección, como en la pantalla, sin entrar a la suma ni a la
    comparación. Solo a quien liga en la obra del pedido: 403 a quien solo la ve, como a las demás
    acciones de la pantalla. Desde «Pedidos por facturar» (`volver=bandeja`), la barra de la
    pestaña (`_barra_en_la_pestana`)."""
    if request.GET.get("volver") == "bandeja":
        return _barra_en_la_pestana(request, pk)
    quien = request.user
    pedido, _ = _pedido_que_se_liga(quien, pk, envia=True)
    ve_costos = puede(quien, Accion.VER_COSTOS, pedido.obra)
    seleccion = _Seleccion.enviada(request.GET)
    en_pantalla = _SeleccionEnPantalla.de(
        facturas.candidatas(quien, pedido, seleccion.marcadas), seleccion
    )
    lineas = _lineas_del_pedido(pedido, en_pantalla, ve_costos=ve_costos, con_tomar=request.GET)
    respuesta = render(
        request,
        "compras/_marcadas_al_ligar.html",
        {
            "pedido": pedido,
            "lo_marcado": _lo_marcado(
                pedido, en_pantalla, tuvo_recepciones=lineas["tuvo_recepciones"]
            ),
            "del_boton": en_pantalla.del_boton,
            **lineas,
            "desplegar": [
                (
                    f.pk,
                    f.pk in seleccion.desplegadas,
                    en_pantalla.direccion(pedido, seleccion.alternando(f.pk)),
                )
                for f in en_pantalla.candidatas
            ],
        },
    )
    respuesta["HX-Replace-Url"] = en_pantalla.direccion(pedido)
    return respuesta


def _barra_en_la_pestana(request, pk):
    """La respuesta parcial de las casillas de «Pedidos por facturar» (ticket #155), que la pestaña
    pide con htmx al marcar o desmarcar: la barra de lo marcado (`_barra`, la misma que se pinta
    con la pestaña), calculada en el servidor con todas las marcadas juntas, y, fuera de su lugar
    (`hx-swap-oob`), la liga «Ver sus conceptos» de cada factura con la selección de ahora. Sin
    marcadas que se liguen, la barra no viene y su lugar queda vacío. Deja la selección en la
    dirección de la pestaña (`HX-Replace-Url`), con el filtro por proveedor que trae. La pide
    quien abre el lado derecho del pedido, también quien solo compara: 403 a quien no abre la
    bandeja, 404 si no ve el pedido (`_pedido_elegido`)."""
    quien = request.user
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    obra = pedido.obra
    ve_costos = puede(quien, Accion.VER_COSTOS, obra)
    seleccion = _Seleccion.enviada(request.GET).sin_todas()
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    en_pantalla = _SeleccionEnPantalla.de(candidatas, seleccion)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.GET.get("resaltada")))
    del_selector = bandeja_de_facturas.proveedores_de(quien, pedido.empresa)
    proveedor = _proveedor_pedido(del_selector, request.GET.get("proveedor"))
    del_cuadre = cuadre.de(pedido) if ve_costos else None
    liga = acceso.LIGAR_AL_PEDIDO.edita(quien, obra)
    barra = _barra(
        pedido,
        en_pantalla,
        del_cuadre,
        tuvo_recepciones=pedido.recepciones.exists() if ve_costos else False,
        liga=liga,
        desplegada=_barra_desplegada(request.GET),
        ve_costos=ve_costos,
        # Los «Tomar» de los pares, con la selección de ahora; ninguno por confirmar.
        al_tomar=_al_tomar(pedido, proveedor, candidatas, seleccion, resaltada, {})
        if liga
        else None,
    )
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
                    _alternar(pedido, proveedor, candidatas, seleccion, resaltada, f),
                )
                for f in candidatas
            ],
        },
    )
    respuesta["HX-Replace-Url"] = _en_la_pestana(
        pedido,
        proveedor,
        _pares_en_la_pestana(
            candidatas,
            seleccion,
            resaltada,
            barra_desplegada=barra is not None and barra.desplegada,
        ),
    )
    return respuesta


def _lineas_del_pedido(
    pedido: Pedido, en_pantalla: _SeleccionEnPantalla, *, ve_costos: bool, con_tomar=None
) -> dict:
    """Lo que pinta la tabla de líneas (`compras/_lineas_del_pedido.html`): cada línea con lo que
    dice de ella la comparación por línea, el pie del pedido entero, si tuvo recepciones y la
    liga «Ver las N líneas del pedido», que lleva la selección entera. Las candidatas que ya no
    se ligan (`_SeleccionEnPantalla.ya_no_se_ligan`) no entran a la comparación, como no entran
    a la suma (`_lo_marcado`). Con `con_tomar` (a quien liga: la dirección de la petición, de
    la que se leen `tomar` y `en`), los «Tomar … como SKU» de cada línea y de cada concepto que
    no está en el pedido (`tomar`), con la selección entera."""
    seleccion = en_pantalla.seleccion
    no_se_comparan = set(en_pantalla.ya_no_se_ligan)
    conjunto, solas = tabla_de_la_comparacion.comparar(
        pedido,
        en_pantalla.candidatas,
        seleccion.marcadas - no_se_comparan,
        seleccion.desplegadas - no_se_comparan,
    )
    todas = seleccion.todas
    tabla = tabla_de_la_comparacion.de(conjunto, solas, todas=todas, ve_costos=ve_costos)
    # Si tuvo recepciones: por su existencia, aunque se haya devuelto todo lo recibido.
    tuvo_recepciones = conjunto.tuvo_recepciones
    tomar = (
        _tomar_en_pantalla(pedido, conjunto, en_pantalla.pares(), con_tomar)
        if con_tomar is not None
        else None
    )
    return {
        "tabla": tabla,
        "tuvo_recepciones": tuvo_recepciones,
        "lineas": [
            _en_pantalla(
                linea.linea,
                tuvo_recepciones=tuvo_recepciones,
                ve_costos=ve_costos,
                comparada=comparada,
                tomar=tomar.lineas[linea.linea.clave] if tomar else None,
            )
            for linea, comparada in zip(conjunto.lineas, tabla.lineas, strict=True)
        ],
        # Cada concepto que no está en el pedido, con sus «Tomar» (None a quien no liga).
        "no_estan": list(
            zip(
                tabla.no_estan,
                tomar.no_estan if tomar else [None] * len(tabla.no_estan),
                strict=True,
            )
        ),
        "tomar": tomar,
        "pie": _Pie(pedido.subtotal, pedido.iva, pedido.total, pedido.ajuste_de_iva_que_le_toca)
        if ve_costos
        else None,
        "ver_todas": None if tabla.todas else en_pantalla.direccion(pedido, seleccion.con_todas()),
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
    en_pantalla: _SeleccionEnPantalla,
    del_cuadre: cuadre.Cuadre | None = None,
    *,
    tuvo_recepciones: bool,
) -> lo_marcado.LoMarcado | None:
    """Cómo quedaría `pedido` con las marcadas que se ligan (None si no hay ninguna), con lo
    recibido de su cuadre (el de `del_cuadre`, si ya se leyó) y si tuvo recepciones (lo que ya
    leyó la tabla de líneas, `_lineas_del_pedido`: no se vuelve a leer). La marcada que ya no se
    liga no entra a la suma ni al botón (`_SeleccionEnPantalla.se_ligan`), ni en la pantalla ni
    en la respuesta parcial de las casillas."""
    elegidas = en_pantalla.se_ligan
    if not elegidas:
        return None
    del_cuadre = del_cuadre or cuadre.de(pedido)
    return lo_marcado.de(
        pedido, elegidas, recibido=del_cuadre.recibido, tuvo_recepciones=tuvo_recepciones
    )


@require_POST
def comparar_las_marcadas(request, pk):
    """«Comparar las marcadas» de la pantalla de ligar: vuelve a ella con la selección que envió
    el formulario de las casillas (`marcada`, `desplegada` y `lineas=todas`, si venía) en la
    dirección, y nada más: ahí se repinta con la suma de lo marcado, el botón y la comparación por
    línea. Es lo que da la suma sin JavaScript. No registra ni consulta nada. Va por POST porque el
    formulario de las casillas lleva sus tokens, que no viajan en una dirección. La pulsa quien
    liga en la obra del pedido; a quien solo la ve, 403. Desde «Pedidos por facturar»
    (`volver=bandeja`), vuelve a la pestaña (`_comparar_en_la_pestana`)."""
    if request.POST.get("volver") == "bandeja":
        return _comparar_en_la_pestana(request, pk)
    quien = request.user
    pedido, _ = _pedido_que_se_liga(quien, pk, envia=True)
    seleccion = _Seleccion.enviada(request.POST)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    return redirect(_con_la_seleccion(pedido, candidatas, seleccion))


def _comparar_en_la_pestana(request, pk):
    """«Comparar las marcadas» de «Pedidos por facturar»: vuelve a la pestaña con el pedido
    elegido, el filtro por proveedor con que se pulsó (`proveedor`) y la selección que envió el
    formulario de las casillas (`marcada`, `desplegada` y `resaltada`, solo de las
    candidatas). Sin JavaScript, es lo que lleva lo marcado a la dirección. La pulsa quien abre
    el lado derecho del pedido, también quien solo compara: 403 a quien no abre la bandeja, 404 si
    no ve el pedido (`_pedido_elegido`). No registra ni consulta nada.

    También lo envía el «Tomar … como SKU» de un concepto que no está en el pedido, en la barra
    (ticket #159): su botón lleva el concepto (`tomar`) y su lista, la línea sin SKU que se
    eligió (`en-<concepto>`). Vuelve con los dos (`tomar` y `en`) y la barra desplegada, y la
    pestaña pide confirmarlo dentro del concepto, si se ofrece a quien mira."""
    quien = request.user
    acceso.FACTURAS.exigir_en_alguna(quien)
    pedido = _pedido_elegido(quien, pk)
    seleccion = _Seleccion.enviada(request.POST).sin_todas()
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
    del_selector = bandeja_de_facturas.proveedores_de(quien, pedido.empresa)
    proveedor = _proveedor_pedido(del_selector, request.POST.get("proveedor"))
    tomar = enviados.entero(request.POST.get("tomar"))
    pares = _pares_en_la_pestana(
        candidatas,
        seleccion,
        resaltada,
        barra_desplegada=tomar is not None or _barra_desplegada(request.POST),
    )
    if tomar is None:
        return redirect(_en_la_pestana(pedido, proveedor, pares))
    pulsado = [("tomar", tomar), ("en", request.POST.get(f"en-{tomar}", ""))]
    return redirect(_en_la_pestana(pedido, proveedor, [*pares, *pulsado], ancla="tomar-sku"))


@require_POST
def revisar_estatus_de_las_marcadas(request, pk):
    """«Revisar estatus de las marcadas» de la pantalla de ligar: consulta al SAT, al momento, las
    marcadas (`marcada`, de las candidatas) con su cadena y los egresos que nombran sus filas o su
    suma (`facturas.revisar_estatus_de_las_marcadas`), y vuelve a la pantalla con la selección
    (`marcada`, `desplegada` y `lineas=todas`, si venía), que se repinta con todo recalculado.
    Solo arma la lista, consulta, guarda y redirige: la espera al SAT tiene su tope (25 s) dentro
    del minuto de la petición. Sin transacción, sin candados y sin el turno de los trabajos
    pesados: esperar al SAT no pesa en memoria. La pulsa quien liga en la obra del pedido; a quien
    solo la ve, 403. Desde la barra de «Pedidos por facturar» (`volver=bandeja`, ticket #156),
    vuelve a la pestaña con el pedido elegido, el filtro por proveedor, la selección (`marcada`,
    `desplegada` y `resaltada`) y la barra plegada o desplegada, como estaba."""
    quien = request.user
    pedido, _ = _pedido_que_se_liga(quien, pk, envia=True)
    seleccion = _Seleccion.enviada(request.POST)
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    revision = facturas.revisar_estatus_de_las_marcadas(
        pedido, [f for f in candidatas if f.pk in seleccion.marcadas]
    )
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
    if _desde_la_bandeja(request):
        resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
        pares = _pares_en_la_pestana(
            candidatas,
            seleccion.sin_todas(),
            resaltada,
            barra_desplegada=_barra_desplegada(request.POST),
        )
        return redirect(_en_la_pestana(pedido, _proveedor_enviado(request, pedido), pares))
    return redirect(_con_la_seleccion(pedido, candidatas, seleccion))


def _con_la_seleccion(
    pedido: Pedido, candidatas: Iterable[Comprobante], seleccion: _Seleccion
) -> str:
    """La pantalla de ligar de `pedido` con esta selección, solo de `candidatas` y en su
    orden."""
    return _en_la_pantalla(pedido, seleccion.pares(candidatas))


def _en_la_pantalla(pedido: Pedido, pares: list[tuple[str, object]]) -> str:
    """La pantalla de ligar de `pedido` con esos pares en la dirección."""
    url = reverse("compras:ligar_facturas", args=[pedido.pk])
    return f"{url}?{urlencode(pares)}" if pares else url


# «Tomar <número> como SKU» (ticket #145).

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
class _TomarEnLaLinea:
    """Los «Tomar» de una línea en la comparación de las marcadas: uno por cada número de
    identificación distinto de los conceptos que le traen por otra regla que el SKU, y por qué no
    se ofrece alguno ("" si no hay por qué)."""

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
    """El «Tomar» que se pulsó, antes de confirmarlo: el concepto (su pk), el número, la línea y si
    es de la bolsa (el aviso cambia: ahí no se recuerda)."""

    concepto: int
    numero: str
    clave: str
    descripcion: str
    de_la_bolsa: bool


@dataclass(frozen=True)
class _TomarEnPantalla:
    lineas: dict[str, _TomarEnLaLinea]  # por la clave de la línea
    no_estan: tuple[_NoEstaConTomar, ...]  # en el orden de `Comparacion.no_estan_en_el_pedido`
    sin_sku: tuple[tuple[str, str], ...]  # las líneas sin SKU: (clave, descripción)
    seleccion: list[tuple[str, object]]  # los pares de la dirección, para los formularios
    por_confirmar: _PorConfirmar | None
    # (concepto, línea): el número que se ofrece tomar; en una línea, el primer concepto de cada
    # número; de uno que no está en el pedido, en cada línea sin SKU.
    ofrecidos: dict[tuple[int, str], str]
    # (concepto, línea) de los que no se ofrecen porque su número pasa del tope del SKU.
    del_tope: frozenset[tuple[int, str]]


def _tomar_en_pantalla(
    pedido: Pedido,
    comparacion: Comparacion,
    seleccion: list[tuple[str, object]],
    get,
    *,
    confirmar: Callable[[int, str], str] | None = None,
) -> _TomarEnPantalla:
    """Los «Tomar … como SKU» de la comparación de las marcadas que se ligan (`comparacion`, la
    misma de la tabla): en la línea sin SKU que recibe un concepto por otra regla que el SKU, uno
    por número distinto, y en cada concepto «no está en el pedido», con la lista de las líneas sin
    SKU. No se ofrece con un número de más de `TOPE_DEL_SKU` caracteres ni en una línea con SKU,
    y se dice por qué. Cada «Tomar» lleva la selección (`seleccion`, con `lineas=todas` si se
    pidió). Con `?tomar=<concepto>&en=<línea>` de uno que se ofrece, el que se va a confirmar.
    `confirmar` da, del pk del concepto y la clave de la línea, la dirección que lo pide confirmar
    (sin él, la pantalla de ligar con `seleccion`; la barra de la pestaña da la suya)."""
    ofrecidos: dict[tuple[int, str], str] = {}  # (concepto, línea): el número
    del_tope: set[tuple[int, str]] = set()

    def en_la_pantalla(concepto: int, clave: str) -> str:
        pares = [*seleccion, ("tomar", concepto), ("en", clave)]
        return f"{_en_la_pantalla(pedido, pares)}#tomar-sku"

    confirmar = confirmar or en_la_pantalla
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
                del_tope.add((concepto.concepto.pk, clave))
            elif numero not in tomar:
                tomar[numero] = _Tomar(numero, confirmar(concepto.concepto.pk, clave))
                ofrecidos[(concepto.concepto.pk, clave)] = numero
        lineas[clave] = _TomarEnLaLinea(tomar=tuple(tomar.values()), motivo=motivo)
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
        por_confirmar=_por_confirmar(comparacion, ofrecidos, get),
        ofrecidos=ofrecidos,
        del_tope=frozenset(del_tope),
    )


def _por_confirmar(comparacion, ofrecidos, get) -> _PorConfirmar | None:
    """El «Tomar» de `?tomar=` y `?en=`, si es uno de los que se ofrecen; si no, ninguno."""
    clave = get.get("en", "")
    concepto = enviados.entero(get.get("tomar"))
    numero = ofrecidos.get((concepto, clave))
    if not numero:
        return None
    linea = next(x.linea for x in comparacion.lineas if x.linea.clave == clave)
    return _PorConfirmar(concepto, numero, clave, linea.descripcion, linea.es_de_la_bolsa)


@require_POST
def tomar_sku(request, pk):
    """Toma como SKU de una línea del pedido (`insumo`: su clave) el número de identificación de
    un concepto de la factura (`sku`), con `tomar_el_sku.tomar`, y vuelve a la pantalla de
    ligar con la selección (`marcada`, `desplegada` y `lineas=todas`, si venía). Lo toma quien
    liga en la obra del pedido: a quien solo la abre, 403; a quien no la abre ni tiene rol en la
    obra, 404, como la pantalla. El mensaje es el de la corrección de SKU de hoy; si cambió la
    pareja de un concepto de una ligada, lo avisa. Desde la barra de «Pedidos por facturar»
    (`volver=bandeja`, ticket #159), vuelve a la pestaña con el pedido elegido, el filtro por
    proveedor, la selección (`marcada`, `desplegada` y `resaltada`) y la barra desplegada, donde
    se pulsó, también si se rechazó; los mensajes salen en su lado derecho."""
    quien = request.user
    pedido, _ = _pedido_que_se_liga(quien, pk, envia=True)
    seleccion = _Seleccion.enviada(request.POST)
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
            folios = en_lista([f.folio_mostrado for f in tomado.cambiaron])
            de_la = "la ligada" if len(tomado.cambiaron) == 1 else "las ligadas"
            messages.warning(
                request,
                f"Con el SKU nuevo cambió la pareja de un concepto de {de_la} {folios}. "
                f"{LAS_CIFRAS_CAMBIARON}",
            )
    candidatas = facturas.candidatas_sin_conceptos(quien, pedido, seleccion.marcadas)
    if _desde_la_bandeja(request):
        resaltada = _resaltada_entre(candidatas, enviados.entero(request.POST.get("resaltada")))
        pares = _pares_en_la_pestana(
            candidatas, seleccion.sin_todas(), resaltada, barra_desplegada=True
        )
        return redirect(_en_la_pestana(pedido, _proveedor_enviado(request, pedido), pares))
    return redirect(_con_la_seleccion(pedido, candidatas, seleccion))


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
    """Desliga una factura del pedido de la pantalla «Ligar facturas al pedido» o de la pestaña
    «Pedidos por facturar» desde la que se pulsó (`pedido`, su pk) y vuelve a ella, con lo que
    quedó pagado (`facturas.lo_que_quedo`): a la pestaña (`volver=bandeja`), con el pedido
    elegido y el filtro por proveedor con que se pulsó (`proveedor`). La desliga quien liga en la
    obra de ese pedido: 403 a quien la abre sin ligar ahí (y al administrador sin rol), 404 a
    quien no la abre ni tiene rol en la obra y si el pedido no se liga. La factura, entre las que
    ve en la bandeja (404 si no). Si ya no está ligada a ese pedido, lo dice sin tocar nada
    (`facturas.desligar`): también el segundo envío, que no se protege contra el doble envío
    (ADR 0032)."""
    # Sin un pk que se lea no hay pedido que buscar: `_pedido_que_se_liga` contesta 404.
    del_pedido = enviados.entero(request.POST.get("pedido"))
    pedido, _ = _pedido_que_se_liga(request.user, del_pedido, envia=True)
    factura = get_object_or_404(bandeja_de_facturas.visibles(request.user), pk=pk)
    folio = factura.folio_mostrado
    try:
        facturas.desligar(request.user, factura, pedido)
    except facturas.FacturaRechazada as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"Desligaste {folio}: {facturas.lo_que_quedo(pedido)}")
    if request.POST.get("volver") == "bandeja":
        # Desde «Pedidos por facturar»: a la pestaña, con el pedido elegido y el filtro.
        del_selector = bandeja_de_facturas.proveedores_de(request.user, pedido.empresa)
        proveedor = _proveedor_pedido(del_selector, request.POST.get("proveedor"))
        return redirect(_en_la_pestana(pedido, proveedor))
    return redirect("compras:ligar_facturas", pedido.pk)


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
    return redirect(
        _en_la_bandeja(factura, _PESTANAS[factura.situacion], elegida=factura, proveedor=proveedor)
    )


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
    """El filtro con que se pulsó una acción del detalle de una factura o del pedido elegido
    (`de`; `proveedor` en lo que envía), como lo lee la bandeja de su empresa: para volver a
    ella con él."""
    del_selector = bandeja_de_facturas.proveedores_de(request.user, de.empresa)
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
