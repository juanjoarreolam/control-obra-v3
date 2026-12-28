"""Pantallas de compras: requisiciones, bolsa de la obra y unidades de compra.

La captura del residente es para el celular: un paso por pantalla (partida de control → lotes →
insumos → cantidades), cada uno con su URL (`?p=<partida>&p=…&insumo=…&insumo=…`). En el paso 3
se marcan varios insumos y en el 4 se captura cada uno en su bloque, y se agregan todos de un
solo envío. Con mejora progresiva: sin JavaScript funciona completa, con los bloques apilados;
con él, cada cantidad trae el botón «Máx», las cifras siguen a la unidad elegida y lo escrito
se convierte al cambiarla (`static/js/capturas.js`, con lo que el servidor ya convirtió o le
pide al almacén), los bloques se recorren uno a uno con una revisión al final
(`static/js/varios-insumos.js`) y «Otra unidad…» da de alta una unidad en una ventana, sin perder
lo escrito (`static/js/otra-unidad.js`; sin JavaScript, la página de unidades, que regresa al
paso). Ninguna pantalla de requisiciones
muestra montos: solo cantidades. En la bolsa de la obra, los montos
(total, comprometido, disponible) solo llegan a la plantilla de quien puede `VER_BOLSA`. Ahí
mismo se piden los artículos de indirectos (spec #36), que no cuentan en esos montos.

La requisición propuesta (`compras.propuestas`) usa las mismas pantallas que el borrador: la ve,
cambia, envía o descarta quien puede `EDITAR_REQUISICIONES` en la obra (no tiene dueño). Sin
enviar o enviada, la requisición se lee por insumo (`compras.por_insumo`), con el insumo, el lote y
la vista («Cada partida» o «Por agrupador») elegidos en la dirección; la enviada, con el estado de
sus renglones por insumo y por lote y, con un lote elegido, el de cada renglón (sin editarla) y,
en el que sigue por pedir sin nada pedido, «Rechazar» (compras) o «Cancelar renglón» (quien
pidió), de vuelta al mismo insumo y lote. En el encabezado del insumo, «Rechazar lo por pedir de
este insumo» (a quien rechaza) y «Cancelar lo por pedir» (a quien pidió), con un motivo para
todos (`requisiciones.rechazar_insumo` y `cancelar_insumo`), de vuelta al mismo insumo, lote y
vista. Sin enviar, «Editar cantidades» (`editar=1` en la dirección) vuelve campos los renglones
del insumo elegido, con el selector de su unidad en el encabezado (una para todos, con «Otra
unidad…»; con JavaScript, cambiarlo convierte lo escrito: `static/js/unidad-al-editar.js`), y
«Guardar este insumo» los cambia y quita de golpe (`requisiciones.editar_cantidades`), de vuelta
al mismo insumo, lote y vista; sin JavaScript, con enlaces y un envío. «Quitar el insumo»
(`quitar_insumo`) quita todos los renglones del elegido y vuelve al primer insumo que quede. En la
propuesta se ve lo propuesto (también por insumo, en la lista) y, si el programa cambió desde que
se generó o control de obra cerró después el saldo inicial de avance, el aviso de cada motivo y
los renglones marcados; si se generó sin restar la existencia (la obra comparte almacén), bajo el
encabezado del insumo, cuánto hay hoy (`propuestas.sin_restar`). La lista y la tabla de lotes
marcan lo que rebasa el saldo y lo que el programa cambió.

La página de unidades (`unidades_de`) es de la clave de un insumo y su unidad de Opus: se entra
por un insumo, pero muestra las unidades que comparten todas las obras, con su historial y su
corrección de factor pendiente. Cada quien ve sus acciones: dar de alta (en alguna
obra del almacén de la del insumo), proponer otro factor (`donde_propone`) y, el administrador,
autorizar, rechazar o corregir directo.
"""

import json
from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.forms import BoundField
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_POST

from almacen import otra_unidad, topes, unidades
from almacen.acceso import (
    ADMINISTRAN_UNIDADES,
    da_de_alta_unidades,
    donde_da_de_alta_unidades,
)
from almacen.cifras import cifra
from almacen.forms import LA_LISTA_CAMBIO, FormularioDeUnidad
from almacen.models import (
    CambioDeUnidadDeCompra,
    CorreccionDeFactor,
    TipoDeDocumento,
    UnidadDeCompra,
)
from compras import (
    bolsa,
    captura_por_insumo,
    por_insumo,
    previas,
    propuestas,
    requisiciones,
    saldo,
)
from compras.acceso import (
    BOLSA,
    REQUISICIONES,
    UNIDADES,
    abre_la_requisicion,
    donde_propone,
    exigir_unidades,
    ve_todas_las_requisiciones,
)
from compras.forms import (
    FormularioDeArticulo,
    FormularioDeCantidades,
    FormularioDeCeldas,
    FormularioDeEdicion,
    FormularioDeFactor,
    FormularioDePropuesta,
)
from compras.models import (
    DECIMALES_DE_LA_CAPTURA,
    SIN_ENVIAR,
    ArticuloDeLaBolsa,
    BolsaDelArticulo,
    EstadoDeRenglon,
    RenglonDeRequisicion,
    Requisicion,
    es_requisitable,
    requisitables,
    se_puede_pedir,
)
from cuentas import enlaces, enviados
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from cuentas.permisos import exigir, puede
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente
from presupuesto.buscar_insumos import que_casan
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.partidas import FUERA_DE_LOS_LOTES
from presupuesto.por_partida import por_partida_y_lote

# Las requisiciones enviadas y lo pedido a la bolsa por página, como «Pedidos de la obra».
REQUISICIONES_POR_PAGINA = 100
ARTICULOS_POR_PAGINA = 100


def lista(request, obra_pk):
    """Las requisiciones de la obra: el borrador de quien entra, las propuestas y las enviadas, de
    la más nueva a la más vieja, en páginas de `REQUISICIONES_POR_PAGINA` (una página que no
    existe lleva a la última)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = REQUISICIONES.exigir(request.user, obra)
    enviadas = (
        Requisicion.objects.filter(obra=obra)
        .exclude(estado__in=SIN_ENVIAR)
        .select_related("pedida_por")
    )
    if not ve_todas_las_requisiciones(request.user, obra):
        enviadas = enviadas.filter(pedida_por=request.user)
    pagina = Paginator(enviadas, REQUISICIONES_POR_PAGINA).get_page(request.GET.get("pagina"))
    contexto = {
        "obra": obra,
        "edita": edita,
        "borrador": requisiciones.borrador_de(request.user, obra) if edita else None,
        "propuestas": list(propuestas.de_la_obra(obra)) if edita else [],
        "pagina": pagina,
    }
    return render(request, "compras/requisiciones.html", contexto)


@require_POST
def nueva(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    REQUISICIONES.exigir(request.user, obra, envia=True)
    try:
        requisicion = requisiciones.crear(request.user, obra)
    except requisiciones.YaHayBorrador as error:
        messages.info(request, f"{error} Termínala o descártala antes de empezar otra.")
        requisicion = error.borrador
    return redirect("compras:requisicion", pk=requisicion.pk)


def requisicion(request, pk):
    """La requisición. Sin enviar, con POST guarda las cantidades del insumo que se edita
    (`_guardar_el_insumo`) y, si no se guardó por algo escrito, pinta la edición de nuevo."""
    elegida = _visible(request, pk)
    por_que = None
    if request.method == "POST":
        respuesta, por_que = _guardar_el_insumo(request, elegida)
        if respuesta is not None:
            return respuesta
    es_quien_pidio = request.user == elegida.pedida_por
    renglones = elegida.renglones.select_related(
        "insumo",
        "resuelto_por",
        "unidad_de_compra__del_catalogo",  # su nombre de hoy, si no es el suyo (`no_es_la_de_hoy`)
        *vigente.para_nombrar(partida="partida", lote="lote"),
    )
    # `_visible` ya dejó pasar solo a quien la edita, si no se ha enviado.
    edita = elegida.sin_enviar
    revision = propuestas.revision(elegida)
    marcados = revision.renglones if revision is not None else frozenset()
    # Sin enviar, lo que hoy rebasa cada renglón y el motivo que le vale, con una lectura del saldo:
    # de ahí salen las marcas y la línea del renglón. La enviada dice lo que registró al enviarse y
    # no lee el saldo.
    rebases = requisiciones.lo_que_rebasa(elegida, renglones) if edita else {}
    for renglon in renglones:
        renglon.lo_cambio_el_programa = renglon.pk in marcados
        renglon.rebase_de_hoy = rebases.get(renglon.pk)
    contexto = {
        "requisicion": elegida,
        "renglones": renglones,
        "edita": edita,
        # «Cancelar lo que falta por pedir» de toda la requisición, «Cancelar renglón» de cada
        # renglón del lote elegido y «Cancelar lo por pedir» del insumo, a quien la pidió.
        "cancela": es_quien_pidio and not edita,
        # «Rechazar» de cada renglón del lote elegido y «Rechazar lo por pedir de este insumo», a
        # quien rechaza renglones en la obra.
        "rechaza": not elegida.sin_enviar
        and puede(request.user, Accion.RECHAZAR_REQUISICIONES, elegida.obra),
        # Si «Cancelar lo que falta por pedir» tiene qué tomar: lo pedido en parte no se cancela
        # (`requisiciones.cancelar`).
        "hay_que_cancelar": any(r.sin_nada_pedido for r in renglones),
        "revision": revision,
    }
    return _por_insumo(request, contexto, por_que=por_que)


def _por_insumo(request, contexto, *, por_que=None):
    """La requisición por insumo (`compras.por_insumo`): el insumo, el lote y la vista elegidos
    llegan en la dirección (`?insumo=<pk>&lote=<clave>&vista=agrupador`). Enviada, con el estado
    de sus renglones. Sin enviar, si se editan sus cantidades, `editar=1`: sus renglones (los del
    lote elegido o, con todos los lotes, todos, lote por lote) se vuelven campos, en cualquier
    vista. Tras un envío que no se guardó, los campos traen lo escrito, con sus errores y
    `por_que` ((campo, mensaje): el motivo que falta o la unidad a la que no se pasa lo que no se
    escribió)."""
    revision = contexto["revision"]
    insumos = por_insumo.por_insumo(
        contexto["renglones"],
        marcados=revision.renglones if revision is not None else frozenset(),
    )
    insumo, lote = por_insumo.elegir(
        insumos, insumo=request.GET.get("insumo"), lote=request.GET.get("lote")
    )
    edicion = None
    enviado = request.POST if request.method == "POST" else None
    edita = contexto["edita"]
    if edita and insumo is not None and (enviado is not None or request.GET.get("editar") == "1"):
        edicion = _edicion(enviado, insumo.insumo, insumo.renglones)
        if edicion.is_bound and edicion.is_valid() and por_que:
            edicion.add_error(*por_que)
        for renglon in insumo.renglones:
            renglon.campo = edicion.campo(renglon)
            # Con JavaScript, el máx con que el almacén lo convierte al cambiar de unidad.
            renglon.cabe = topes.en_el_campo(renglon.rebase_de_hoy.cabe.normalize())
            renglon.unidad_del_campo = edicion.unidad_del_campo(renglon)
            renglon.ya_no_aplica = edicion.ya_no_aplica(renglon)
            renglon.no_es_la_de_hoy = edicion.no_es_la_de_hoy(renglon)
    # Con JavaScript, un envío desde un lote lleva también lo escrito en otros lotes
    # (static/js/editar-cantidades.js): si no se guardó, viaja de nuevo en campos ocultos.
    fuera_del_lote = []
    if edicion is not None and enviado is not None and lote is not None:
        del_lote = {r.pk for partida in lote.partidas for r in partida.renglones}
        fuera_del_lote = [
            r for r in insumo.renglones if r.pk not in del_lote and r.campo.html_name in enviado
        ]
    # «Por agrupador» o, sin nada, «Cada partida»; se conserva al cambiar de insumo o de lote, y
    # al cambiar de vista se sigue editando.
    por_agrupador = request.GET.get("vista") == "agrupador"
    en_el_lote = {"insumo": insumo.insumo.pk} if insumo is not None else {}
    if lote is not None:
        en_el_lote["lote"] = lote.clave
    editando = {"editar": "1"} if edicion is not None else {}
    a_cada_vista = {
        "agrupador": f"?{urlencode({**en_el_lote, 'vista': 'agrupador', **editando})}",
        "partida": f"?{urlencode({**en_el_lote, **editando})}",
    }
    aqui = a_cada_vista["agrupador" if por_agrupador else "partida"]
    contexto |= {
        "obra": contexto["requisicion"].obra,
        "insumos": insumos,
        "insumo": insumo,
        "lote": lote,
        "edicion": edicion,
        "sin_restar": (
            propuestas.sin_restar(contexto["requisicion"], insumo.insumo) if insumo else None
        ),
        "fuera_del_lote": fuera_del_lote,
        # «Otra unidad…» del selector de la edición (y su ventana): vacía si no da de alta
        # unidades. También al leer: «Editar cantidades» con JavaScript abre la edición sin
        # recargar (static/js/editar-cantidades.js) y la ventana ya debe estar en la página.
        "otra_unidad": (
            otra_unidad.enlaces(request, [insumo.insumo])[insumo.insumo.pk]
            if edita and insumo
            else ""
        ),
        "por_agrupador": por_agrupador,
        # Enviada, con un lote elegido y en «Cada partida»: la tabla de partidas son sus
        # renglones, cada uno con su estado y el botón que le toca.
        "con_estado": not edita and lote is not None and not por_agrupador,
        # En el celular se apilan: sin insumo en la dirección, la lista; con uno, su detalle, con
        # el enlace «Insumos» de vuelta a la lista (en la misma vista).
        "en_el_detalle": "insumo" in request.GET,
        "a_la_lista": "?vista=agrupador" if por_agrupador else "?",
        "con_la_vista": "&vista=agrupador" if por_agrupador else "",
        "a_cada_vista": a_cada_vista,
        # «Guardar este insumo» va al insumo que se pinta, también si la dirección no lo traía
        # (el primero por clave): ahí guarda y, si no se guardó, pinta la edición de nuevo.
        "a_guardar": aqui,
        # Rechazar o cancelar lo por pedir del insumo, o un renglón del lote elegido, vuelve al
        # mismo insumo, lote y vista.
        "aqui": aqui,
    }
    return render(request, "compras/requisicion.html", contexto)


def _guardar_el_insumo(request, elegida) -> tuple[HttpResponse | None, tuple[str, str] | None]:
    """«Guardar este insumo» (`requisiciones.editar_cantidades`): las cantidades que llegaron de
    los renglones del insumo de la dirección. Devuelve la respuesta (de vuelta al insumo y al
    lote, con lo que se guardó o por qué no) o, para pintar la edición de nuevo con lo escrito,
    None y por qué no se guardó, en qué campo: el motivo que falta, la unidad a la que no se pasa
    lo que no se escribió o, si fue una cantidad mal escrita, None (el formulario ya lo dice)."""
    if not elegida.sin_enviar:
        raise Http404
    insumo = get_object_or_404(
        Insumo, obra=elegida.obra_id, pk=enviados.entero(request.GET.get("insumo"))
    )
    suyos = elegida.renglones.filter(insumo=insumo).select_related("unidad_de_compra")
    edicion = _edicion(request.POST, insumo, suyos)
    # Lo que otro quitó mientras tanto no se guarda, aunque algo venga mal escrito: se ve lo que
    # queda (y, si ya no queda nada del insumo, el primero, sin pintar su edición).
    if edicion.trae_renglones_que_ya_no_estan():
        messages.error(request, requisiciones.YA_NO_ESTA)
    elif not edicion.is_valid():
        return None, None
    else:
        try:
            editado = requisiciones.editar_cantidades(
                request.user,
                elegida,
                insumo,
                edicion.cantidades(),
                motivo=edicion.cleaned_data["motivo"],
                unidad=edicion.unidad_elegida(),
            )
        except requisiciones.FaltaMotivo as error:
            return None, ("motivo", str(error))
        except requisiciones.NoSeConvierte as error:
            return None, ("unidad", str(error))
        except requisiciones.RequisicionRechazada as error:
            messages.error(request, str(error))
        else:
            if editado.cambiadas or editado.quitados:
                messages.success(request, f"{insumo.descripcion}: {_lo_editado(editado)}.")
            else:
                messages.info(request, "No cambiaste ninguna cantidad.")
    lugar = request.GET.copy()
    lugar.pop("editar", None)
    return _de_vuelta(elegida, lugar.urlencode()), None


def _edicion(enviado, insumo, renglones) -> FormularioDeEdicion:
    """«Editar cantidades» de `insumo` (sus `renglones` en la requisición), con su selector de
    unidad: la de Opus y las de compra que le aplican."""
    return FormularioDeEdicion(
        enviado, insumo=insumo, renglones=renglones, unidades=unidades.de(insumo)
    )


def _lo_editado(editado: requisiciones.Edicion) -> str:
    """«1 cantidad cambiada y 2 renglones quitados»."""
    partes = [
        f"{n} {uno if n == 1 else varios}"
        for n, uno, varios in (
            (editado.cambiadas, "cantidad cambiada", "cantidades cambiadas"),
            (editado.quitados, "renglón quitado", "renglones quitados"),
        )
        if n
    ]
    return " y ".join(partes)


def _por_partida(renglones):
    """Los renglones por partida › lote y, dentro, por clave del insumo, para pintarlos."""
    return por_partida_y_lote(sorted(renglones, key=lambda r: (r.insumo.clave, r.pk)))


def agregar(request, pk):
    """Los cuatro pasos de la captura de un renglón, según lo que ya trae la URL. La posición es la
    de la primera partida elegida que siga vigente; si no queda ninguna, se vuelve al paso 1. Con
    «Siguiente» del paso 2 sin marcar un lote, solo viene de qué partida son los lotes (`de=`): se
    queda en ese paso, que lo pide."""
    elegida = _sin_enviar(request, pk)
    partidas = _partidas_elegidas(request, elegida)
    sin_marcar = not partidas
    if sin_marcar:
        partidas = _partidas_elegidas(request, elegida, en="de")
    if not partidas:
        return _paso_partida(request, elegida)
    posicion = next(filter(None, map(vigente.posicion, partidas)), None)
    if posicion is None:
        ya_no = "ya no está" if len(partidas) == 1 else "ya no están"
        salieron = en_lista([f"«{p}»" for p in partidas])
        messages.info(request, f"{salieron} {ya_no} en el presupuesto vigente.")
        return redirect("compras:agregar", pk=elegida.pk)
    de_la_posicion = {p.pk for p in posicion.partidas}
    elegidas, partidas = partidas, [p for p in partidas if p.pk in de_la_posicion]
    if sin_marcar and posicion.con_lotes:
        messages.info(request, "Marca al menos un lote.")
        return _paso_lotes(request, elegida, posicion, partidas)
    if request.GET.get("lotes") and posicion.con_lotes:
        return _paso_lotes(request, elegida, posicion, partidas)
    insumos = _insumos_elegidos(request, elegida)
    if not insumos or request.GET.get("buscar"):
        return _paso_insumo(request, elegida, posicion, partidas, insumos)
    cambio = _la_lista_cambio(request, elegidas, partidas) if request.method == "POST" else ""
    return _paso_cantidad(request, elegida, posicion, partidas, insumos, cambio=cambio)


def _la_lista_cambio(request, elegidas, partidas) -> str:
    """Lo que se dice al enviar el paso 4 si una de las partidas de la dirección (`p=`) ya no va
    en `partidas`, las que quedan en su posición: `LA_LISTA_CAMBIO` y, de las `elegidas`, cuáles
    salieron. La que control de obra quitó ya no está para nombrarla. "" si van todas."""
    van = {p.pk for p in partidas}
    if set(enviados.enteros(request.GET.getlist("p"))) <= van:
        return ""
    salieron = [str(p) for p in elegidas if p.pk not in van]
    if not salieron:
        return LA_LISTA_CAMBIO
    ya_no = "Ya no está" if len(salieron) == 1 else "Ya no están"
    return f"{LA_LISTA_CAMBIO} {ya_no} en la lista: {en_lista(salieron)}."


def agregar_por_insumo(request, pk):
    """«Agregar por insumo», según lo que ya trae la URL: primero se marcan los insumos de la obra
    (`_paso_insumos`); con `lotes=1` («Continuar»), los marcados que la lista ofrece pasan al
    paso de lotes (`_paso_lotes_por_insumo`) o, si no queda ninguno, el paso 1 lo pide. Con
    `cantidades=1` («Continuar» del paso 2), los lotes (`lote=`), los presupuestos sin lotes
    (`presupuesto=`) y «Fuera de los lotes» de los presupuestos con lotes (`fuera=`) marcados que
    el paso 2 ofrece pasan al de cantidades (`_paso_cantidades_por_insumo`) o, si no queda
    ninguno, el paso 2 lo pide. Si ningún presupuesto de la obra tiene lotes, el paso 2 se salta:
    van todos los presupuestos."""
    elegida = _sin_enviar(request, pk)
    if not (request.GET.get("lotes") or request.GET.get("cantidades")):
        return _paso_insumos(request, elegida)
    pks = set(enviados.enteros(request.GET.getlist("insumo")))
    con_su_saldo = [(insumo, s) for insumo, s in _para_elegir(elegida) if insumo.pk in pks]
    insumos = [insumo for insumo, _ in con_su_saldo]
    # Su saldo en la obra, que el paso de las cantidades no vuelve a leer.
    saldos = {insumo.pk: s for insumo, s in con_su_saldo}
    if not insumos:
        messages.info(request, "Marca al menos un insumo.")
        return _paso_insumos(request, elegida)
    presupuestos = _lotes_por_presupuesto(elegida.obra)
    if not any(lotes for _, lotes in presupuestos):
        todos = [(presupuesto, lotes, False) for presupuesto, lotes in presupuestos]
        return _paso_cantidades_por_insumo(request, elegida, insumos, todos, saldos, [])
    if not request.GET.get("cantidades"):
        return _paso_lotes_por_insumo(request, elegida, insumos, presupuestos)
    marcados = set(enviados.enteros(request.GET.getlist("lote")))
    de_presupuesto = set(enviados.enteros(request.GET.getlist("presupuesto")))
    fuera = set(enviados.enteros(request.GET.getlist("fuera")))
    # (presupuesto, sus lotes marcados, si «Fuera de los lotes» va marcado); la lista vacía y sin
    # «Fuera de los lotes» en el sin lotes. El paso 3 no vuelve a preguntar si el presupuesto tiene
    # algo fuera: sin eso, «Fuera de los lotes» no trae celdas.
    elegidos = []
    for presupuesto, suyos in presupuestos:
        lotes = [lote for lote in suyos if lote.pk in marcados]
        con_fuera = bool(suyos) and presupuesto.pk in fuera
        if lotes or con_fuera or (not suyos and presupuesto.pk in de_presupuesto):
            elegidos.append((presupuesto, lotes, con_fuera))
    if not elegidos:
        messages.info(request, "Marca al menos un lote.")
        return _paso_lotes_por_insumo(request, elegida, insumos, presupuestos)
    lo_marcado = _lo_marcado(presupuestos, elegidos)
    return _paso_cantidades_por_insumo(request, elegida, insumos, elegidos, saldos, lo_marcado)


def _lo_marcado(presupuestos, elegidos) -> list[str]:
    """Lo marcado en «¿En qué lotes?», por nombre, para decirlo en las cantidades: los lotes
    («Todos los lotes (8)» si son todos los de la obra y más de uno), «Fuera de los lotes» y los
    presupuestos sin lotes."""
    lotes = [lote.nombre for _, marcados, _ in elegidos for lote in marcados]
    if len(lotes) > 1 and len(lotes) == sum(len(suyos) for _, suyos in presupuestos):
        lotes = [f"Todos los lotes ({len(lotes)})"]
    if any(con_fuera for *_, con_fuera in elegidos):
        lotes.append(FUERA_DE_LOS_LOTES)
    return lotes + [p.nombre for p, marcados, con_fuera in elegidos if not (marcados or con_fuera)]


def _lotes_por_presupuesto(obra) -> list[tuple]:
    """Los presupuestos vigentes de la obra, en su orden, cada uno con sus lotes vigentes en el
    orden del árbol (vacío, el presupuesto sin lotes)."""
    return [
        (presupuesto, vigente.lotes(presupuesto))
        for presupuesto in vigente.lista_de_presupuestos(obra).en_orden
    ]


@require_POST
def quitar_insumo(request, pk, insumo_pk):
    """«Quitar el insumo»: todos sus renglones de la requisición sin enviar; se vuelve a ella, en
    el primer insumo que quede y en la vista de donde se quitó (`?vista=agrupador`)."""
    elegida = _sin_enviar(request, pk)
    insumo = get_object_or_404(Insumo, pk=insumo_pk, obra=elegida.obra)
    en_la_vista = "vista=agrupador" if request.GET.get("vista") == "agrupador" else ""
    try:
        quitados = requisiciones.quitar_insumo(request.user, elegida, insumo)
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
        return _de_vuelta(elegida, en_la_vista)
    cuantos = "1 renglón" if quitados == 1 else f"{quitados} renglones"
    messages.success(request, f"{insumo.descripcion} quitado: {cuantos}.")
    return _de_vuelta(elegida, en_la_vista)


@require_POST
def descartar(request, pk):
    elegida = _sin_enviar(request, pk)
    obra = elegida.obra
    es_propuesta = elegida.es_propuesta
    try:
        requisiciones.descartar(request.user, elegida)
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
        return _de_vuelta(elegida)
    messages.success(request, "Propuesta descartada." if es_propuesta else "Borrador descartado.")
    return redirect("compras:requisiciones", obra_pk=obra.pk)


@require_POST
def enviar(request, pk):
    elegida = _sin_enviar(request, pk)
    motivos = {
        r.pk: enviados.texto(request.POST.get(f"motivo-{r.pk}"))
        for r in elegida.renglones.only("pk")
    }
    try:
        envio = requisiciones.enviar(request.user, elegida, motivos=motivos)
    except requisiciones.FaltaMotivo as error:
        contexto = {
            "requisicion": elegida,
            "grupos": _por_partida(error.renglones),
            "error": str(error),
        }
        return render(request, "compras/motivos.html", contexto)
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
        return redirect("compras:requisicion", pk=elegida.pk)
    messages.success(request, f"{elegida} enviada a compras.")
    if envio.aviso_de_lotes:
        messages.warning(request, envio.aviso_de_lotes)
    return redirect("compras:requisicion", pk=elegida.pk)


@require_POST
def cancelar(request, pk):
    elegida = _visible(request, pk)
    REQUISICIONES.exigir(request.user, elegida.obra, envia=True)
    try:
        requisiciones.cancelar(request.user, elegida, enviados.texto(request.POST.get("motivo")))
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
    return redirect("compras:requisicion", pk=elegida.pk)


@require_POST
def rechazar_insumo(request, pk, insumo_pk):
    """«Rechazar lo por pedir de este insumo» (`requisiciones.rechazar_insumo`)."""
    elegida, insumo = _enviada_y_su_insumo(request, pk, insumo_pk)
    exigir(request.user, Accion.RECHAZAR_REQUISICIONES, elegida.obra)
    return _por_pedir_del_insumo(
        request, elegida, insumo, requisiciones.rechazar_insumo, "rechazado"
    )


@require_POST
def cancelar_insumo(request, pk, insumo_pk):
    """«Cancelar lo por pedir» del insumo (`requisiciones.cancelar_insumo`), de quien pidió."""
    elegida, insumo = _enviada_y_su_insumo(request, pk, insumo_pk)
    REQUISICIONES.exigir(request.user, elegida.obra, envia=True)
    return _por_pedir_del_insumo(
        request, elegida, insumo, requisiciones.cancelar_insumo, "cancelado"
    )


def _enviada_y_su_insumo(request, pk, insumo_pk) -> tuple[Requisicion, Insumo]:
    """La requisición enviada que el usuario ve (`_visible`) y un insumo de su obra. Sin enviar
    no hay lo por pedir de un insumo: se quita el insumo."""
    elegida = _visible(request, pk)
    if elegida.sin_enviar:
        raise Http404
    return elegida, get_object_or_404(Insumo, pk=insumo_pk, obra=elegida.obra)


def _por_pedir_del_insumo(request, elegida, insumo, operacion, hecho: str):
    """Rechaza o cancela lo por pedir del insumo con el motivo que llegó y vuelve al mismo
    insumo, lote y vista (los de la dirección del envío)."""
    try:
        cuantos = operacion(
            request.user, elegida, insumo, enviados.texto(request.POST.get("motivo"))
        )
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
    else:
        renglones = f"1 renglón {hecho}" if cuantos == 1 else f"{cuantos} renglones {hecho}s"
        messages.success(request, f"{insumo.descripcion}: {renglones}.")
    lugar = {"insumo": insumo.pk}
    if request.GET.get("lote"):
        lugar["lote"] = request.GET["lote"]
    if request.GET.get("vista") == "agrupador":
        lugar["vista"] = "agrupador"
    return _de_vuelta(elegida, urlencode(lugar))


@require_POST
def cancelar_renglon(request, pk):
    renglon = _renglon_visible(request, pk)
    REQUISICIONES.exigir(request.user, renglon.requisicion.obra, envia=True)
    try:
        requisiciones.cancelar_renglon(
            request.user, renglon, enviados.texto(request.POST.get("motivo"))
        )
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
    return _de_vuelta(renglon.requisicion, _en_el_lote(request))


@require_POST
def rechazar(request, pk):
    renglon = _renglon_visible(request, pk)
    exigir(request.user, Accion.RECHAZAR_REQUISICIONES, renglon.requisicion.obra)
    try:
        requisiciones.rechazar_renglon(
            request.user, renglon, enviados.texto(request.POST.get("motivo"))
        )
    except requisiciones.RequisicionRechazada as error:
        messages.error(request, str(error))
    return _de_vuelta(renglon.requisicion, _en_el_lote(request))


def _en_el_lote(request) -> str:
    """El insumo y el lote de donde se rechazó o canceló un renglón (`?insumo=&lote=` en la
    dirección del envío), para volver ahí."""
    return urlencode({k: request.GET[k] for k in ("insumo", "lote") if request.GET.get(k)})


def bolsa_de_la_obra(request, obra_pk, form=None):
    """Lo pedido a la bolsa de la obra y a la de indirectos, el formulario para pedir y, a quien
    puede, los montos de la bolsa de la obra. Quien ve todas las requisiciones ve todos los
    artículos; quien ve los montos de la bolsa de la obra, además de los suyos, los de esa bolsa;
    los demás, los suyos. Van del más nuevo al más viejo, en páginas de `ARTICULOS_POR_PAGINA`
    (una página que no existe lleva a la última)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    pide = BOLSA.exigir(request.user, obra)
    ve_montos = puede(request.user, Accion.VER_BOLSA, obra)
    articulos = ArticuloDeLaBolsa.objects.filter(obra=obra).select_related(
        "pedido_por", "resuelto_por"
    )
    if not ve_todas_las_requisiciones(request.user, obra):
        los_que_ve = Q(pedido_por=request.user)
        if ve_montos:
            los_que_ve |= Q(bolsa=BolsaDelArticulo.OBRA)
        articulos = articulos.filter(los_que_ve)
    paginas = Paginator(articulos.order_by("-numero"), ARTICULOS_POR_PAGINA)
    contexto = {
        "obra": obra,
        "pagina": paginas.get_page(request.GET.get("pagina")),
        "form": (form or FormularioDeArticulo()) if pide else None,
        "rechaza": puede(request.user, Accion.RECHAZAR_REQUISICIONES, obra),
        "por_pedir": EstadoDeRenglon.POR_PEDIR,
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "bolsa": bolsa.de(obra) if ve_montos else None,
        "otras_ligas": bolsa.otras_ligas(request.user, obra),
    }
    return render(request, "compras/bolsa.html", contexto)


@require_POST
def pedir_a_la_bolsa(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    BOLSA.exigir(request.user, obra, envia=True)
    form = FormularioDeArticulo(request.POST)
    if form.is_valid():
        try:
            articulo = bolsa.pedir(
                request.user,
                obra,
                form.cleaned_data["descripcion"],
                form.cleaned_data["unidad"],
                form.cleaned_data["cantidad"],
                nota=form.cleaned_data["nota"],
                bolsa=form.cleaned_data["bolsa"],
            )
        except bolsa.BolsaRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{articulo} pedido a compras.")
            return redirect("compras:bolsa", obra_pk=obra.pk)
    return bolsa_de_la_obra(request, obra.pk, form=form)


@require_POST
def cancelar_articulo(request, pk):
    articulo = get_object_or_404(ArticuloDeLaBolsa.objects.select_related("obra"), pk=pk)
    BOLSA.exigir(request.user, articulo.obra, envia=True)
    try:
        bolsa.cancelar(request.user, articulo, enviados.texto(request.POST.get("motivo")))
    except bolsa.BolsaRechazada as error:
        messages.error(request, str(error))
    return redirect("compras:bolsa", obra_pk=articulo.obra_id)


@require_POST
def rechazar_articulo(request, pk):
    articulo = get_object_or_404(ArticuloDeLaBolsa.objects.select_related("obra"), pk=pk)
    BOLSA.exigir(request.user, articulo.obra)  # rechazar no abre la bolsa
    exigir(request.user, Accion.RECHAZAR_REQUISICIONES, articulo.obra)
    try:
        bolsa.rechazar(request.user, articulo, enviados.texto(request.POST.get("motivo")))
    except bolsa.BolsaRechazada as error:
        messages.error(request, str(error))
    return redirect("compras:bolsa", obra_pk=articulo.obra_id)


def unidades_de(request, insumo_pk):
    """La página de unidades de la clave de un insumo (y su unidad de Opus): las que le aplican,
    dadas de alta en cualquier obra, con su historial (quién, cuándo y desde qué obra), y el alta
    de otra. La abre quien la ve en alguna obra que la comparte o del almacén de la del insumo
    (`exigir_unidades`)."""
    insumo = get_object_or_404(Insumo.objects.select_related("obra"), pk=insumo_pk)
    edita = exigir_unidades(request.user, insumo, envia=request.method == "POST")
    siguiente = enlaces.siguiente(request)
    form = FormularioDeUnidad(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            unidades.definir(
                request.user,
                insumo,
                form.cleaned_data["nombre"],
                form.cleaned_data["factor"],
                desde=donde_da_de_alta_unidades(request.user, insumo.obra),
            )
        except unidades.UnidadRechazada as error:
            form.add_error(None, str(error))
        else:
            return redirect(siguiente or reverse("compras:unidades", args=[insumo.pk]))
    suyas = unidades.de(insumo)
    pendientes = unidades.pendientes(suyas)
    lista_de_unidades = [
        _FilaDeUnidad(
            u,
            FormularioDeFactor(initial={"factor": u.factor.normalize()}),
            pendientes.get(u.pk),
            list(u.cambios.select_related("quien", "obra")[:20]),
        )
        for u in suyas
    ]
    propone = donde_propone(request.user, insumo) is not None
    administra = ADMINISTRAN_UNIDADES.en_alguna(request.user)
    contexto = {
        "insumo": insumo,
        "la_ve": puede(request.user, Accion.VER_OBRA, insumo.obra),
        "unidades": lista_de_unidades,
        "form": form,
        "edita": edita,
        "propone": propone,
        "administra": administra,
        "con_correcciones": propone or administra or bool(pendientes),
        "siguiente": siguiente,
        "regreso": f"?{urlencode({'siguiente': siguiente})}" if siguiente else "",
    }
    return render(request, "compras/unidades.html", contexto)


@dataclass(frozen=True)
class _FilaDeUnidad:
    """Una unidad de la página de unidades: el formulario de corregirla directo (`form`), su
    corrección pendiente, si la hay, y su historial, el más nuevo primero."""

    unidad: UnidadDeCompra
    form: FormularioDeFactor
    pendiente: CorreccionDeFactor | None
    cambios: list[CambioDeUnidadDeCompra]  # hasta 20


@require_POST
def proponer_factor(request, insumo_pk, pk):
    """Propone otro factor, con su motivo, para una unidad que aplica al insumo, desde la obra
    donde quien la propone edita pedidos (`donde_propone`). Vale el actual hasta que el
    administrador la autorice."""
    insumo, elegida = _unidad_de_la_pagina(request, insumo_pk, pk)
    obra = donde_propone(request.user, insumo)
    if obra is None:
        raise PermissionDenied
    form = FormularioDePropuesta(request.POST)
    if form.is_valid():
        try:
            unidades.proponer(
                request.user,
                elegida,
                form.cleaned_data["factor"],
                form.cleaned_data["motivo"],
                obra=obra,
            )
        except unidades.UnidadRechazada as error:
            messages.error(request, str(error))
    else:
        messages.error(request, "Escribe un factor válido y el motivo.")
    return _a_la_pagina(request, insumo)


@require_POST
def corregir_factor(request, insumo_pk, pk):
    """El administrador corrige directo, sin propuesta, el factor de una unidad que aplica al
    insumo, desde la obra del insumo. La pendiente, si la hay, queda reemplazada y quien la
    propuso recibe el aviso."""
    insumo, elegida = _unidad_de_la_pagina(request, insumo_pk, pk)
    _exigir_que_administre(request.user)
    form = FormularioDeFactor(request.POST)
    if form.is_valid():
        pendiente = unidades.pendiente(elegida)
        try:
            unidades.cambiar_factor(
                request.user,
                elegida,
                form.cleaned_data["factor"],
                obra=insumo.obra,
                enlace=_pagina_de_quien_propuso(pendiente) if pendiente else "",
                abre=UNIDADES.abre,
            )
        except unidades.UnidadRechazada as error:
            messages.error(request, str(error))
    else:
        messages.error(request, "Escribe un factor válido.")
    return _a_la_pagina(request, insumo)


@require_POST
def revisar_unidad(request, insumo_pk, pk):
    """El administrador marca revisada, desde la obra del insumo, una unidad que le aplica: sale
    de sus pendientes."""
    insumo, elegida = _unidad_de_la_pagina(request, insumo_pk, pk)
    _exigir_que_administre(request.user)
    unidades.revisar(request.user, elegida, obra=insumo.obra)
    return _a_la_pagina(request, insumo)


@require_POST
def autorizar_correccion(request, insumo_pk, pk):
    """El administrador autoriza, desde la obra del insumo, la corrección pendiente de una unidad
    que le aplica; quien la propuso recibe el aviso."""
    insumo, correccion = _correccion_de_la_pagina(request, insumo_pk, pk)
    try:
        unidades.autorizar(
            request.user,
            correccion,
            obra=insumo.obra,
            enlace=_pagina_de_quien_propuso(correccion),
            abre=UNIDADES.abre,
        )
    except unidades.UnidadRechazada as error:
        messages.error(request, str(error))
    return _a_la_pagina(request, insumo)


@require_POST
def rechazar_correccion(request, insumo_pk, pk):
    """El administrador rechaza con motivo, desde la obra del insumo, la corrección pendiente de
    una unidad que le aplica; quien la propuso recibe el aviso."""
    insumo, correccion = _correccion_de_la_pagina(request, insumo_pk, pk)
    try:
        unidades.rechazar(
            request.user,
            correccion,
            enviados.texto(request.POST.get("motivo")),
            obra=insumo.obra,
            enlace=_pagina_de_quien_propuso(correccion),
            abre=UNIDADES.abre,
        )
    except unidades.UnidadRechazada as error:
        messages.error(request, str(error))
    return _a_la_pagina(request, insumo)


def _correccion_de_la_pagina(request, insumo_pk, pk) -> tuple[Insumo, CorreccionDeFactor]:
    """Para el administrador: el insumo de la página y una corrección de una unidad que le
    aplica."""
    _exigir_que_administre(request.user)
    correccion = get_object_or_404(CorreccionDeFactor, pk=pk)
    insumo, _ = _unidad_de_la_pagina(request, insumo_pk, correccion.unidad_id)
    return insumo, correccion


def _pagina_de_quien_propuso(correccion: CorreccionDeFactor) -> str:
    """La página de unidades del insumo de su clave en la obra desde la que se propuso la
    corrección; vacía si ahí ya no le aplica. Le llega a quien la propuso si aún la abre ahí
    (`UNIDADES.abre`)."""
    unidad = correccion.unidad
    suyo = Insumo.objects.filter(obra=correccion.obra, clave=unidad.clave).first()
    if suyo is None or not unidades.aplica(unidad, suyo):
        return ""
    return reverse("compras:unidades", args=[suyo.pk])


def _unidad_de_la_pagina(request, insumo_pk, pk) -> tuple[Insumo, UnidadDeCompra]:
    """El insumo de la página de unidades (403 si no la abre) y una unidad que le aplica."""
    insumo = get_object_or_404(Insumo.objects.select_related("obra"), pk=insumo_pk)
    exigir_unidades(request.user, insumo)
    elegida = get_object_or_404(UnidadDeCompra.objects.select_related("del_catalogo"), pk=pk)
    if not unidades.aplica(elegida, insumo):
        raise Http404
    return insumo, elegida


def _exigir_que_administre(usuario) -> None:
    if not ADMINISTRAN_UNIDADES.en_alguna(usuario):
        raise PermissionDenied


def _a_la_pagina(request, insumo):
    """De regreso a la página de unidades del insumo, con su «Volver a la captura»."""
    url = reverse("compras:unidades", args=[insumo.pk])
    siguiente = enlaces.siguiente(request)
    return redirect(f"{url}?{urlencode({'siguiente': siguiente})}" if siguiente else url)


# Pasos de la captura.


def _paso_partida(request, elegida):
    """Los presupuestos por tipo y las posiciones de cada uno, agrupadas por etiqueta de
    ubicación."""
    tipos = vigente.posiciones_por_etiqueta(elegida.obra)
    return render(
        request,
        "compras/agregar_partida.html",
        {"requisicion": elegida, "tipos": tipos},
    )


def _para_elegir(elegida) -> list[tuple[Insumo, saldo.Saldo]]:
    """Los insumos requisitables de la obra con explosión en algún presupuesto vigente, en orden
    de clave, con su saldo en la obra contando lo que `elegida` ya lleva."""
    saldos = saldo.de_la_obra(elegida.obra, borrador=elegida)
    con_explosion = [pk for pk, s in saldos.items() if s.explosion > 0]
    insumos = Insumo.objects.filter(pk__in=con_explosion).order_by("clave")
    return [(insumo, saldos[insumo.pk]) for insumo in insumos]


class _ParaMarcar(NamedTuple):
    """Un insumo en el paso 1 de «Agregar por insumo»: lo que se lee de su saldo en la obra
    (`se_lee`), si ya no tiene (`agotado`) y si ya venía marcado en la URL. La plantilla lo
    desempaca en ese orden."""

    insumo: Insumo
    se_lee: Decimal
    agotado: bool
    marcado: bool


def _paso_insumos(request, elegida):
    """«Agregar por insumo», paso 1: «¿Qué insumos?». Cada insumo con lo que se lee del saldo de
    la obra, si ya no tiene (se puede marcar igual: pedirlo rebasa el saldo de la obra y, en una
    partida con saldo, no pide motivo; decidido el 26 nov 2026) y si ya venía marcado en la URL
    (`_ParaMarcar`). Se lee con un solo saldo, el de la obra (`saldo.lectura`): ya no tiene si le
    queda menos de 0.0001 (#689); lo que queda a menos de 0.0001 de cero se lee «0», también el
    rebase (-0.00004, -0.00009); desde -0.0001, lo rebasado se lee negativo, con su cifra (#740)."""
    marcados = set(enviados.enteros(request.GET.getlist("insumo")))
    insumos = []
    for insumo, del_insumo in _para_elegir(elegida):
        leido = del_insumo.leido
        insumos.append(_ParaMarcar(insumo, leido.se_lee, leido.agotado, insumo.pk in marcados))
    return render(
        request,
        "compras/agregar_por_insumo.html",
        {"obra": elegida.obra, "requisicion": elegida, "insumos": insumos},
    )


@dataclass(frozen=True)
class _FueraDeLosLotes:
    """La casilla «Fuera de los lotes» de un presupuesto en el paso 2 de «Agregar por insumo»: una
    fila más tras sus lotes que, al agrupar, cae en su propia banda (`por_clasificacion` junta lo
    sin lote al final). Un lote no trae `casilla_fuera`: la plantilla las distingue por ella."""

    presupuesto: object
    casilla_fuera: bool = True


def _paso_lotes_por_insumo(request, elegida, insumos, presupuestos):
    """«Agregar por insumo», paso 2: «¿En qué lotes?», con los `insumos` elegidos (en orden de
    clave) en la dirección. `presupuestos`: `_lotes_por_presupuesto`. Los lotes salen todos
    marcados, agrupados por etapa o manzana según el «Agrupar por» (`?agrupar=`), que vuelve a
    este paso con los mismos insumos; el presupuesto sin lotes es una casilla, también marcada.
    El presupuesto con alguna posición con todas sus partidas fuera de los lotes
    (`vigente.con_posiciones_fuera_de_los_lotes`, sin leer todas sus partidas) trae además la
    casilla «Fuera de los lotes» (`fuera=`), marcada, después de sus lotes: al agrupar, en su
    propia banda, después de los grupos."""
    filtro = ficha_del_lote.FiltroDeLotes(elegida.obra, request.GET)
    con_fuera = vigente.con_posiciones_fuera_de_los_lotes(elegida.obra)
    secciones = []
    for presupuesto, lotes in presupuestos:
        filas = list(lotes)
        if lotes and presupuesto.pk in con_fuera:
            filas.append(_FueraDeLosLotes(presupuesto))
        grupos = None
        if lotes:
            grupos = filtro.grupos(
                filas, lote=lambda fila: None if isinstance(fila, _FueraDeLosLotes) else fila
            )
        secciones.append((presupuesto, filas, grupos))
    contexto = {
        **filtro.contexto,
        "obra": elegida.obra,
        "requisicion": elegida,
        "insumos": insumos,
        "secciones": secciones,
        "varios": len(secciones) > 1,
        # El «Agrupar por» viaja a las cantidades solo si se eligió uno que existe.
        "agrupar_elegido": filtro.agrupar if request.GET.get("agrupar") == filtro.agrupar else "",
        "conservar": [("insumo", i.pk) for i in insumos] + [("lotes", "1")],
    }
    return render(request, "compras/agregar_por_insumo_lotes.html", contexto)


def _paso_cantidades_por_insumo(request, elegida, insumos, marcados, saldos, lo_marcado):
    """«Agregar por insumo», paso 3: las celdas de los `insumos` en lo marcado en el paso 2
    (`marcados`: [(presupuesto, sus lotes marcados, si va «Fuera de los lotes»)], el sin lotes con
    la lista vacía), de `captura_por_insumo`, en el acomodo de la requisición por insumo: los
    insumos a la izquierda; a la derecha, los lotes del elegido y sus partidas. `saldos`: el saldo
    en la obra de cada insumo, contando lo que `elegida` ya lleva (`_para_elegir`); el insumo con
    compras previas sin partida de control lo dice en su encabezado (`_SaldoDeLaObra`), como
    «Agregar por partida», y con él se sabe si agregar lo agota. `lo_marcado`: los nombres de lo
    marcado en el paso 2, bajo el título, con su liga para cambiarlo (vacía si no hubo lotes que
    marcar). Cada insumo va en una sola unidad
    (`FormularioDeCeldas.unidad_de`), la de su encabezado: la de la dirección (`unidad-<pk>`, de
    «Ver») o la última con que se requisitó; «Otra unidad…» lleva a su página de unidades y
    regresa aquí.

    Con POST, «Agregar a la requisición» (`requisiciones.agregar_en_celdas`): lo escrito en cada
    celda, todo o nada, y de vuelta a la requisición con lo agregado. Si no se agregó, la pantalla
    de nuevo con lo escrito y por qué: una cantidad mal escrita (en su celda), ninguna escrita o
    lo que rebasa sin motivo (los insumos que lo piden, en `pide_motivo`), o algo escrito en una
    partida que dejó de ser celda mientras se capturaba (`LA_LISTA_CAMBIO`). Lo que no va en una
    celda lo dice arriba `error_de_la_captura`.

    «Agregar otra partida» (`otra=<insumo>-<partida>`, en la dirección o en el envío) suma a las
    celdas del insumo las de esa partida en lo marcado; su «Agregar» (`agregar-otra=<insumo>`)
    vuelve a la pantalla con lo escrito, en ese insumo, sin agregar nada (si algo iba en una partida
    que dejó de ser celda, lo dice). Es la única entrada del insumo sin celdas (agotado en lo
    marcado), que sale igual con su encabezado. La elegida que no admite cargos (retirada, de otra
    obra) no se acepta: lo dice (`rechazo`) y, si se quiso agregar, no se agrega nada. El
    formulario se envía a la dirección con las elegidas, que así siguen en la pantalla.

    «Por agrupador | Cada partida» (`vista=agrupador`; sin nada, «Cada partida»), como en la
    requisición: la vista viaja con lo demás de la dirección. Las ayudas de la captura («lo que
    falta», «a cada lote», la suma en vivo, el motivo, el aviso de rebasar el saldo de la obra y el
    envío de solo lo lleno) son de static/js/agregar-por-insumo-ayudas.js."""
    enviado = request.POST if request.method == "POST" else None
    escritas = [campo for campo, valor in (enviado or {}).items() if valor.strip()]
    otras, rechazo = _otras_partidas(request, elegida, insumos)
    captura = captura_por_insumo.captura(elegida, insumos, marcados, escritas=escritas, otras=otras)
    otra_de = (enviado or {}).get("agregar-otra")
    lo_escrito = None
    if otra_de is not None:
        # Solo vuelve a la pantalla, con lo escrito (y en su unidad), sin pedir nada todavía.
        lo_escrito = {
            c: v for c, v in enviado.items() if c.startswith(("q-", "motivo-", "unidad-"))
        }
        enviado = None
    formulario = FormularioDeCeldas(
        enviado,
        insumos=insumos,
        celdas=captura.celdas,
        unidades=unidades.por_insumo(insumos),
        por_omision=unidades.por_omision(insumos, TipoDeDocumento.REQUISICION),
        en_la_direccion=request.GET,
        otra_unidad=otra_unidad.enlaces(request, insumos),
        initial=lo_escrito,
    )
    # Una consulta, para todos los insumos: los que tienen compras previas sin partida de control.
    con_previas = previas.con_sin_partida(elegida.obra, insumos)
    de_la_obra = {pk: saldos[pk] for pk in con_previas}
    pide_motivo = {}
    if enviado is not None and formulario.is_valid() and not rechazo:
        por_agregar = formulario.por_agregar()
        # El saldo de la obra antes de agregar (`requisiciones.saldos_de_la_obra`).
        antes = {uno.insumo.pk: de_la_obra.get(uno.insumo.pk) for uno in por_agregar}
        try:
            requisiciones.agregar_en_celdas(elegida, por_agregar)
        except requisiciones.FaltaMotivo as error:
            pide_motivo = error.por_insumo
            formulario.add_error(None, str(error))
        except requisiciones.RequisicionRechazada as error:
            formulario.add_error(None, str(error))
        else:
            _avisar_lo_agregado(request, elegida, por_agregar, antes)
            return redirect("compras:requisicion", pk=elegida.pk)
    # Arriba, uno tras otro: la partida de «Agregar otra partida» que no se acepta (si se oprimió
    # «Agregar a la requisición», que no se agregó nada), lo que el formulario rechaza y, al
    # volver de su «Agregar», lo escrito en una partida que dejó de ser celda, que se perdería sin
    # decirlo (al agregar lo dice el formulario, `FormularioDeCeldas.clean`).
    error_de_la_captura = []
    if rechazo:
        error_de_la_captura.append(rechazo if enviado is None else f"No se agregó nada: {rechazo}")
    error_de_la_captura += formulario.non_field_errors()
    if otra_de is not None and formulario.escrito_fuera_de_las_celdas(request.POST):
        error_de_la_captura.append(LA_LISTA_CAMBIO)
    ver, en = request.GET.get("ver"), request.GET.get("en")
    if otra_de is not None:
        ver, en = otra_de, _lote_de_la_otra(captura, otra_de, en)
    insumo, lote = captura.elegir(insumo=ver, lote=en)
    paso = request.GET.copy()
    for elegido in ("ver", "en", "otra"):
        paso.pop(elegido, None)
    paso.setlist("otra", [f"{pk}-{p.pk}" for pk, suyas in otras.items() for p in suyas])
    accion = paso.copy()
    if ver is not None:
        accion["ver"] = ver
    if en is not None:
        accion["en"] = en
    # «Por agrupador | Cada partida» (`vista=agrupador`; sin nada, «Cada partida»), como en la
    # requisición: viaja en `paso` con lo demás de la dirección.
    a_cada_vista = {"agrupador": accion.copy(), "partida": accion.copy()}
    a_cada_vista["agrupador"]["vista"] = "agrupador"
    a_cada_vista["partida"].pop("vista", None)
    a_los_lotes = [("insumo", elegido.pk) for elegido in insumos] + [("lotes", "1")]
    if agrupar := request.GET.get("agrupar"):
        a_los_lotes.append(("agrupar", agrupar))
    contexto = {
        "obra": elegida.obra,
        "requisicion": elegida,
        "captura": captura,
        "insumo": insumo,
        "lote": lote,
        "formulario": formulario,
        "pide_motivo": pide_motivo,
        # El saldo de la obra en el encabezado de los insumos con compras previas sin partida.
        "de_la_obra": {
            insumo.pk: _SaldoDeLaObra.de(formulario.unidad_de(insumo), de_la_obra[insumo.pk])
            for insumo in insumos
            if insumo.pk in de_la_obra
        },
        "error_de_la_captura": error_de_la_captura,
        "lo_marcado": lo_marcado,
        # «¿En qué lotes?», con los mismos insumos y el mismo «Agrupar por».
        "a_los_lotes": urlencode(a_los_lotes),
        "por_agrupador": request.GET.get("vista") == "agrupador",
        "a_cada_vista": {vista: q.urlencode() for vista, q in a_cada_vista.items()},
        # Lo marcado en los pasos 1 y 2 y las partidas agregadas, para las ligas que eligen el
        # insumo y el lote; con ellos, a dónde va el formulario.
        "paso": paso.urlencode(),
        "accion": accion.urlencode(),
        # Lo que «Ver» conserva al volver a abrir el paso en otra unidad: toda la dirección, con
        # las partidas agregadas.
        "conservar": [(k, v) for k, valores in accion.lists() for v in valores],
    }
    return render(request, "compras/agregar_por_insumo_cantidades.html", contexto)


@dataclass(frozen=True)
class _SaldoDeLaObra:
    """El saldo de la obra de un insumo con compras previas sin partida de control, en su
    encabezado de «Las cantidades», en cada unidad de su selector, por opción (la elegida,
    `opcion`): lo que se lee (`cifras`, «80.306 kilo»), en la de Opus como el paso 1
    (`saldo.lectura` con un solo saldo, el de la obra) y en una de compra eso mismo hacia abajo a
    los decimales de la captura, la cifra de su tope: lo que en Opus se lee «0» es «0 caja», no
    «-0.0001 caja» (#740); si ya no tiene (`agotado`, la regla del paso 1), y para la suma en vivo
    (static/js/agregar-por-insumo-ayudas.js) el tope de cada unidad como se escribe en el campo
    (`topes`, el de `almacen.topes.maximo_en`: cero si no queda nada) y el aviso de rebasarlo
    (`avisos`, el de «Agregar por partida»)."""

    opcion: str
    cifras: dict[str, str]
    agotado: bool
    topes: dict[str, str]
    avisos: dict[str, str]

    @classmethod
    def de(cls, unidad_del_insumo, de_la_obra: saldo.Saldo) -> "_SaldoDeLaObra":
        insumo = unidad_del_insumo.insumo
        queda = de_la_obra.por_requisitar
        leido = de_la_obra.leido
        se_lee, agotado = leido.se_lee, leido.agotado
        cifras, en_el_campo, avisos = {}, {}, {}
        for opcion, unidad in unidad_del_insumo.opciones:
            nombre = unidad.nombre_en(insumo)
            if unidad.es_de_opus:
                se_lee_en = se_lee
            else:
                se_lee_en = unidad.tope_desde_opus(se_lee, DECIMALES_DE_LA_CAPTURA)
            tope = topes.tope_de_la_obra(unidad, queda, decimales=DECIMALES_DE_LA_CAPTURA)
            cifras[opcion] = f"{cifra(se_lee_en)} {nombre}"
            en_el_campo[opcion] = topes.en_el_campo(tope.normalize())
            avisos[opcion] = _rebasa_la_obra(
                nombre,
                cifra(tope),
                _equivale_en_la_obra(insumo, de_la_obra, es_de_opus=unidad.es_de_opus),
            )
        return cls(unidad_del_insumo.opcion, cifras, agotado, en_el_campo, avisos)

    @property
    def en_la_elegida(self) -> str:
        return self.cifras[self.opcion]

    @property
    def aviso(self) -> str:
        return self.avisos[self.opcion]

    @property
    def cifras_json(self) -> str:
        return json.dumps(self.cifras)

    @property
    def topes_json(self) -> str:
        return json.dumps(self.topes)

    @property
    def avisos_json(self) -> str:
        return json.dumps(self.avisos)


def _par_de_otra(valor: str) -> tuple[int, int] | None:
    """(pk del insumo, pk de la partida) de un valor de «Agregar otra partida»
    (`<insumo>-<partida>`); None si no es eso."""
    insumo, _, partida = valor.partition("-")
    pks = (enviados.entero(insumo), enviados.entero(partida))
    return None if None in pks else pks


def _otras_partidas(request, elegida, insumos) -> tuple[dict[int, list], str]:
    """Las partidas elegidas en «Agregar otra partida» (`otra=<insumo>-<partida>`, en la dirección
    y en el envío) de los `insumos`, una vez cada una: ({pk del insumo: partidas que admiten
    cargos}, por qué no se aceptan las demás, o «» si todas)."""
    valores = request.GET.getlist("otra")
    if request.method == "POST":
        valores += request.POST.getlist("otra")
    de_los_insumos = {insumo.pk for insumo in insumos}
    pares = list(
        dict.fromkeys(
            par
            for valor in valores
            if (par := _par_de_otra(valor)) is not None and par[0] in de_los_insumos
        )
    )
    if not pares:
        return {}, ""
    partidas, por_que_no = requisiciones.para_cargar(elegida, {pk for _, pk in pares})
    otras: dict[int, list] = {}
    for insumo, pk in pares:
        if pk in partidas:
            otras.setdefault(insumo, []).append(partidas[pk])
    return otras, " ".join(por_que_no)


def _lote_de_la_otra(captura, insumo: str, en: str | None) -> str | None:
    """El lote que se ve tras «Agregar otra partida» del insumo (su pk, como texto): el que ya se
    veía, si el insumo lo tiene, o el de su primera celda agregada."""
    elegido, _ = captura.elegir(insumo=insumo, lote=None)
    if elegido is None or any(lote.clave == en for lote in elegido.lotes):
        return en
    return next((c.lote for c in elegido.celdas if c.otra), en)


def _paso_lotes(request, elegida, posicion, partidas):
    """Las casillas de los lotes de la posición, agrupadas por etapa o manzana según el «Agrupar
    por» (`?agrupar=`), que vuelve a este paso con las partidas que ya traía la URL. Solo las
    que están en un lote (`en_sus_lotes`, la única lista que lee la plantilla): la que quedó
    fuera de los lotes no es casilla, y un aviso lo dice."""
    elegidas = {p.pk for p in partidas} if len(partidas) > 1 else set()
    filtro = ficha_del_lote.FiltroDeLotes(elegida.obra, request.GET)
    en_sus_lotes = posicion.en_sus_lotes
    contexto = {
        **filtro.contexto,
        "requisicion": elegida,
        "posicion": posicion,
        "elegidas": elegidas,
        "en_sus_lotes": en_sus_lotes,
        "grupos": filtro.grupos(en_sus_lotes),
        # El que traía la dirección: «Siguiente» sin marcar un lote vuelve con él.
        "agrupar_elegido": filtro.agrupar if request.GET.get("agrupar") == filtro.agrupar else "",
        "conservar": [("p", p.pk) for p in partidas] + [("lotes", "1")],
    }
    return render(request, "compras/agregar_lotes.html", contexto)


# Hasta cuántos otros insumos de la obra ofrece la búsqueda del paso 3; si casan más, aunque no
# se requisiten, lo dice. Si casan más y ninguno se requisita, lo dice en un solo texto, en lugar
# de «Hay más» y «Sin resultados» juntos.
_OTROS_INSUMOS = 50


class _CasillaDeLaPartida(NamedTuple):
    """Un insumo de la partida en el paso 3 de «Agregar por partida»: su saldo en los lotes
    elegidos (crudo, para la barra), lo que se lee de él partida por partida (`leido`,
    `saldo.lectura`) y si ya venía marcado. La plantilla lo desempaca en ese orden."""

    insumo: Insumo
    saldo: saldo.Saldo
    leido: saldo.Lectura
    marcado: bool


def _paso_insumo(request, elegida, posicion, partidas, marcados):
    """Las casillas de los insumos de la partida y, al buscar, de otros de la obra que se
    requisitan, hasta `_OTROS_INSUMOS`. Los `marcados` siguen marcados aunque la búsqueda ya no
    los muestre: los de fuera de la explosión van primero entre los otros.

    Cada insumo de la partida, con su saldo en los lotes elegidos (para la barra, crudo) y lo que
    se lee de él, partida por partida (`_CasillaDeLaPartida`)."""
    de_cada_partida = saldo.saldos(partidas, borrador=elegida)
    saldos = saldo.sumados_por_insumo(de_cada_partida)
    quedan: dict[int, list[Decimal]] = defaultdict(list)
    for (_, pk), de_la_celda in de_cada_partida.items():
        quedan[pk].append(de_la_celda.por_requisitar)
    por_pk = Insumo.objects.in_bulk(saldos)
    marcados_pk = {i.pk for i in marcados}
    insumos = sorted(
        (
            _CasillaDeLaPartida(por_pk[pk], s, saldo.lectura(quedan[pk]), pk in marcados_pk)
            for pk, s in saldos.items()
            if s.explosion > 0
        ),
        key=lambda casilla: casilla.insumo.clave,
    )
    de_la_partida = {casilla.insumo.pk for casilla in insumos}
    otros = [(i, True) for i in marcados if i.pk not in de_la_partida and es_requisitable(i)]
    buscado = enviados.texto(request.GET.get("q")).strip()
    encontrados = []
    hay_mas = False
    if buscado:
        casan = que_casan(Insumo.objects.filter(obra=elegida.obra), buscado).exclude(
            pk__in=de_la_partida | marcados_pk
        )
        encontrados = list(requisitables(casan).order_by("clave")[:_OTROS_INSUMOS])
        # El aviso cuenta todos los que casan, también los que no se requisitan.
        hay_mas = casan[: _OTROS_INSUMOS + 1].count() > _OTROS_INSUMOS
        otros += [(i, False) for i in encontrados]
    if request.GET.get("continuar") and not marcados:
        messages.info(request, "Marca al menos un insumo.")
    contexto = {
        "requisicion": elegida,
        "posicion": posicion,
        "partidas": partidas,
        "todos_los_lotes": _todos_los_lotes(posicion, partidas),
        "insumos": insumos,
        "otros": otros,
        "buscado": buscado,
        "sin_resultados": bool(buscado) and not encontrados,
        "hay_mas": hay_mas,
        "tope_de_otros": _OTROS_INSUMOS,
        "marcados": len(marcados),
        "consulta": _consulta(partidas),
    }
    return render(request, "compras/agregar_insumo.html", contexto)


@dataclass(frozen=True)
class _EnUnidad:
    """Un insumo del paso 4 en una de sus unidades: lo que se lee de lo por requisitar, el total de
    su barra y el máx (`vista`); el valor de su barra, crudo (`barra`); lo más que se agrega sin
    motivo (como se escribe en el campo), y los avisos de rebasar el máx (`aviso`) y de rebasar lo
    por requisitar, que pide motivo (`de_motivo`)."""

    vista: topes.EnUnidad
    barra: Decimal
    sin_motivo: str
    aviso: str
    de_motivo: str


def _en_unidades(insumo, por_requisitar, partes, suyas, maximos, de_la_obra) -> list[_EnUnidad]:
    """El insumo en la de Opus y en cada una de sus unidades de compra (`suyas`), con sus `maximos`
    (`topes.maximo_en_cada_unidad`). Lo por requisitar es lo que se lee de lo que queda en cada
    lote (`partes`): en la de Opus, y en su equivalente bajo la cifra de una de compra («= 0 bulto
    de Opus»), `saldo.lectura`; en cada una de compra, lo que suman las partes de su máx
    (`saldo.se_lee_en`). La barra, en cada unidad, con el valor crudo (`por_requisitar`). Si el
    saldo de la obra (`de_la_obra`) limita el máx, el aviso de rebasarlo lo dice, con su
    equivalente en Opus."""
    leido = saldo.lectura(partes)
    vistas = topes.en_cada_unidad(
        insumo,
        suyas,
        cifra_en_opus=leido.se_lee,
        topes={u: m.tope for u, m in maximos.items()},
        medida_en_opus=por_requisitar.explosion,
    )
    en_unidades = []
    for vista, unidad in zip(vistas, [None, *suyas], strict=True):
        en = unidades.Unidad.de(unidad)
        if not vista.es_de_opus:
            vista = replace(vista, cifra=saldo.se_lee_en(en, partes))
        barra = en.desde_opus(por_requisitar.por_requisitar)
        maximo = maximos[unidad]
        aviso, de_motivo = _avisos(
            vista.nombre,
            sin_motivo=cifra(maximo.sin_motivo),
            tope=cifra(maximo.tope),
            opus=vista.opus,
            en_la_obra=_en_la_obra(insumo, maximo, de_la_obra, es_de_opus=vista.es_de_opus),
        )
        en_unidades.append(
            _EnUnidad(vista, barra, topes.en_el_campo(maximo.sin_motivo), aviso, de_motivo)
        )
    return en_unidades


def _avisos(nombre, *, sin_motivo, tope, opus, en_la_obra) -> tuple[str, str]:
    """El aviso de rebasar el máx y el de rebasar lo por requisitar de una unidad, con sus cifras
    ya escritas. El segundo dice por cuánto se pasa: «{exceso}» y «{pides}» los llena
    `static/js/capturas.js` con lo tecleado. `en_la_obra`: None si el saldo de la obra no limita el
    máx; si lo limita, su equivalente en Opus (vacío en la de Opus)."""
    quedan = f"{sin_motivo} {nombre} {opus}" if opus else sin_motivo
    de_motivo = (
        f"Te pasas por {{exceso}} {nombre}: pides {{pides}} y quedan {quedan}. Escribe el motivo."
    )
    if en_la_obra is None:
        return de_motivo, de_motivo
    return _rebasa_la_obra(nombre, tope, en_la_obra), de_motivo


def _rebasa_la_obra(nombre, tope, en_la_obra) -> str:
    """El aviso de rebasar el saldo de la obra, por partida (`_avisos`) y por insumo
    (`_SaldoDeLaObra`): «Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus.».
    `en_la_obra`: el equivalente en Opus (`_equivale_en_la_obra`)."""
    return f"Rebasa el saldo de la obra: {tope} {nombre}{en_la_obra}."


def _en_la_obra(insumo, maximo, de_la_obra, *, es_de_opus) -> str | None:
    if not maximo.lo_limita_la_obra:
        return None
    return _equivale_en_la_obra(insumo, de_la_obra, es_de_opus=es_de_opus)


def _equivale_en_la_obra(insumo, de_la_obra, *, es_de_opus) -> str:
    """El saldo de la obra en la de Opus, tras la cifra de una unidad de compra (« = 1.6061 bulto
    de Opus»); vacío en la de Opus."""
    if es_de_opus:
        return ""
    return " " + topes.equivale_en_opus(de_la_obra.por_requisitar, insumo.unidad)


def _en_la_obra_en_opus(de_la_obra) -> Decimal | None:
    """El saldo de la obra de un insumo (`requisiciones.saldos_de_la_obra`) como lo pide
    `almacen.topes`: None si no tiene compras previas sin partida."""
    return None if de_la_obra is None else de_la_obra.por_requisitar


def _molde(insumo, por_requisitar, partes, maximos, de_la_obra) -> topes.Molde:
    """Un insumo del paso 4 en una unidad que la página aún no trae (la que se da de alta en la
    ventana), por llenar (`almacen.topes.molde`): una parte por lote (`partes`) y sus avisos, con
    «{nombre}», «{tope}» y «{sin-motivo}», que `static/js/capturas.js` llena con lo que el almacén
    convierte. El saldo de la obra limita su máx si limita el de la de Opus."""
    en_opus = maximos[None]
    aviso, de_motivo = _avisos(
        "{nombre}",
        sin_motivo="{sin-motivo}",
        tope="{tope}",
        opus=topes.equivale_en_opus(por_requisitar.por_requisitar, insumo.unidad),
        en_la_obra=_en_la_obra(insumo, en_opus, de_la_obra, es_de_opus=False),
    )
    return topes.molde(
        insumo,
        cifra_en_opus=por_requisitar.por_requisitar,
        partes_en_opus=partes,
        de_la_obra_en_opus=_en_la_obra_en_opus(de_la_obra),
        medida_en_opus=por_requisitar.explosion,
        aviso=aviso,
        de_motivo=de_motivo,
    )


@dataclass
class _Bloque:
    """Un insumo del paso 4: su saldo (crudo, para la barra) y lo que se lee de él, lote por lote
    (`leido`, `saldo.lectura`); su saldo de la obra, si tiene compras previas sin partida (lo que
    se lee de él, con un solo saldo: `saldo.Saldo.leido`); su tope en cada unidad (y el molde de
    la que se dé de alta), sus campos y «Otra unidad…» (la página de unidades del insumo, de vuelta
    aquí; vacía si no da de alta unidades)."""

    insumo: Insumo
    saldo: saldo.Saldo
    leido: saldo.Lectura
    saldo_de_la_obra: saldo.Saldo | None
    en_unidades: list[_EnUnidad]
    molde: topes.Molde
    cantidad: BoundField
    unidad: BoundField
    motivo: BoundField
    pide_motivo: bool
    otra_unidad: str


def _paso_cantidad(request, elegida, posicion, partidas, insumos, *, cambio: str = ""):
    """Un bloque por insumo marcado y un solo envío: lo que va sin cantidad no se agrega. Si
    alguno rebasa sin motivo no se agrega ninguno y el bloque de cada uno dice por qué. Con
    `cambio` (`_la_lista_cambio`) tampoco se agrega nada: lo escrito se repartiría entre menos
    partidas de las que se veían. La pantalla vuelve con lo escrito, y su formulario ya va solo a
    las `partidas` que muestra."""
    unidades_por_insumo = unidades.por_insumo(insumos)
    de_la_obra = requisiciones.saldos_de_la_obra(elegida, insumos)
    form = FormularioDeCantidades(
        request.POST or None,
        insumos=insumos,
        unidades=unidades_por_insumo,
        por_omision=unidades.por_omision(insumos, TipoDeDocumento.REQUISICION),
    )
    pide_motivo = {
        i.pk for i in insumos if enviados.texto(request.POST.get(f"motivo-{i.pk}")).strip()
    }
    falta_motivo = False
    if cambio and form.is_bound:
        form.add_error(None, cambio)
    if request.method == "POST" and form.is_valid():
        por_agregar = form.por_agregar()
        try:
            requisiciones.agregar_varios(elegida, partidas, por_agregar)
        except requisiciones.FaltaMotivo as error:
            falta_motivo = True
            for pk, mensaje in error.por_insumo.items():
                form.add_error(f"motivo-{pk}", mensaje)
                pide_motivo.add(pk)
            form.empezar_en_el_motivo(next(i for i in insumos if i.pk in error.por_insumo))
            if len(insumos) > 1:
                form.add_error(None, str(error))
        except requisiciones.RequisicionRechazada as error:
            form.add_error(None, str(error))
        else:
            _avisar_lo_agregado(request, elegida, por_agregar, de_la_obra)
            return redirect("compras:requisicion", pk=elegida.pk)
    da_de_alta = da_de_alta_unidades(request.user, elegida.obra)
    enlaces = otra_unidad.enlaces(request, insumos)
    saldos = saldo.saldos(partidas, borrador=elegida)  # una lectura, para todos los insumos
    sumados = saldo.sumados_por_insumo(saldos)
    bloques = []
    for insumo in insumos:
        por_requisitar = sumados.get(insumo.pk, saldo.Saldo(saldo.CERO))
        suyas = unidades_por_insumo.get(insumo.pk, [])
        partes = requisiciones.partes_del_maximo(saldos, partidas, insumo)
        leido = saldo.lectura(partes)
        maximos = topes.maximo_en_cada_unidad(
            suyas,
            partes,
            decimales=FormularioDeCantidades.DECIMALES,
            de_la_obra_en_opus=_en_la_obra_en_opus(de_la_obra[insumo.pk]),
        )
        bloques.append(
            _Bloque(
                insumo,
                por_requisitar,
                leido,
                de_la_obra[insumo.pk],
                _en_unidades(insumo, por_requisitar, partes, suyas, maximos, de_la_obra[insumo.pk]),
                _molde(insumo, por_requisitar, partes, maximos, de_la_obra[insumo.pk]),
                *form.campos(insumo),
                pide_motivo=insumo.pk in pide_motivo,
                otra_unidad=enlaces[insumo.pk],
            )
        )
    accion = request.GET.copy()
    accion.setlist("p", [p.pk for p in partidas])
    contexto = {
        "requisicion": elegida,
        "accion": accion.urlencode(),
        "posicion": posicion,
        "partidas": partidas,
        "todos_los_lotes": _todos_los_lotes(posicion, partidas),
        "bloques": bloques,
        "form": form,
        # El error de arriba es solo del motivo que falta: con JavaScript se quita al escribirlo.
        "falta_motivo": falta_motivo,
        "consulta": _consulta(partidas),
        "da_de_alta_unidades": da_de_alta,
    }
    return render(request, "compras/agregar_cantidad.html", contexto)


def _avisar_lo_agregado(request, elegida, por_agregar, antes) -> None:
    """Cuántos insumos se agregaron y, por cada uno que agota el saldo de la obra (con compras
    previas sin partida), un aviso: antes se podía pedir y después ya no (`se_puede_pedir` de los
    dos lados, el umbral del «Agotado» del paso 1, #740). Al que ya estaba agotado no se le avisa.
    `antes`: el saldo de la obra de cada insumo antes de agregar. Lo comparten «Agregar por
    insumo» y «Agregar por partida»."""
    if len(por_agregar) == 1:
        messages.success(request, f"{por_agregar[0].insumo.descripcion} agregado.")
    else:
        messages.success(request, f"{len(por_agregar)} insumos agregados.")
    se_podian_pedir = [
        uno.insumo
        for uno in por_agregar
        if antes[uno.insumo.pk] is not None and se_puede_pedir(antes[uno.insumo.pk].por_requisitar)
    ]
    despues = requisiciones.saldos_de_la_obra(elegida, se_podian_pedir)  # una lectura, para todos
    for insumo in se_podian_pedir:
        if not se_puede_pedir(despues[insumo.pk].por_requisitar):
            messages.warning(
                request,
                f"Con esto se agota el saldo de la obra de {insumo.descripcion}: las "
                "compras previas a la fecha de corte ya cubren su explosión.",
            )


# Apoyo.


def _visible(request, pk) -> Requisicion:
    """La requisición, si el usuario la abre (`abre_la_requisicion`): 403 si no. El borrador
    ajeno no existe para él (404)."""
    elegida = get_object_or_404(Requisicion.objects.select_related("obra", "pedida_por"), pk=pk)
    if elegida.es_borrador and elegida.pedida_por_id != request.user.pk:
        raise Http404
    if not abre_la_requisicion(request.user, elegida):
        raise PermissionDenied
    return elegida


def _sin_enviar(request, pk) -> Requisicion:
    """El borrador propio o la propuesta de la obra (`_visible`), mientras no se envíe."""
    elegida = _visible(request, pk)
    if not elegida.sin_enviar:
        raise Http404
    return elegida


def _de_vuelta(elegida: Requisicion, lugar: str = ""):
    """De vuelta a la requisición que se editaba (con `lugar`, la consulta de la dirección: el
    insumo y el lote donde iba) o, si ya no existe (otro descartó la propuesta o la generó de
    nuevo), a las requisiciones de la obra."""
    if not Requisicion.objects.filter(pk=elegida.pk).exists():
        return redirect("compras:requisiciones", obra_pk=elegida.obra_id)
    url = reverse("compras:requisicion", args=[elegida.pk])
    return redirect(f"{url}?{lugar}" if lugar else url)


def _renglon_visible(request, pk) -> RenglonDeRequisicion:
    renglon = get_object_or_404(
        RenglonDeRequisicion.objects.select_related("requisicion__obra", "insumo", "partida"),
        pk=pk,
    )
    _visible(request, renglon.requisicion_id)
    return renglon


def _partidas_elegidas(request, elegida, *, en: str = "p") -> list[PartidaDeControl]:
    """Las partidas de la obra que trae la dirección (en `p=`, las marcadas), en ese orden y una
    vez cada una."""
    pks = enviados.enteros(request.GET.getlist(en))
    if not pks:
        return []
    elegidas = vigente.partidas_de_la_obra(elegida.obra).filter(pk__in=pks)
    por_pk = {p.pk: p for p in elegidas}
    return [por_pk[pk] for pk in dict.fromkeys(pks) if pk in por_pk]


def _insumos_elegidos(request, elegida) -> list[Insumo]:
    """Los insumos de la obra marcados en la URL (`insumo=…&insumo=…`), en ese orden y una
    vez cada uno."""
    pks = enviados.enteros(request.GET.getlist("insumo"))
    if not pks:
        return []
    por_pk = Insumo.objects.filter(obra=elegida.obra).in_bulk(pks)
    return [por_pk[pk] for pk in dict.fromkeys(pks) if pk in por_pk]


def _todos_los_lotes(posicion, partidas) -> bool:
    """Si las partidas elegidas son todas las que la posición tiene en un lote, y más de una: la
    línea de la captura dice «todos los lotes» en lugar de nombrarlos. Por lo que son y no por
    cuántas: la URL puede traer la que quedó fuera de los lotes."""
    return len(partidas) > 1 and {p.pk for p in partidas} == {p.pk for p in posicion.en_sus_lotes}


def _consulta(partidas) -> str:
    return "&".join(f"p={p.pk}" for p in partidas)
