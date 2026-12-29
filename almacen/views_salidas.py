"""Pantallas de salidas y devoluciones al almacén, pensadas para el celular del almacenista.

Ver: `VER_ALMACEN` o `EDITAR_ALMACEN` en la obra. Dar salida y registrar devoluciones:
`EDITAR_ALMACEN`. No muestran costos ni importes.

La salida nueva ofrece todo lo que hay en el almacén de la obra, un renglón por clave, también lo
que compró otra obra que él surte. `insumo=` es el insumo de cualquiera de esas obras: si la obra
tiene la clave, es el suyo (`_insumo_elegido`); si no, sigue el de la otra, sin propuestas ni unidad
por omisión, que son de la otra, y registrar la salida da de alta la clave en la obra
(`salidas.registrar`). En un almacén que surte a varias obras, los pasos «¿Qué sale?» y la captura
dicen si la clave no está en los presupuestos de esta.

La captura va por pasos con GET (como la de requisiciones): sin `insumo` → qué sale (de lo que
hay en existencia, `q=` para buscar); `insumo=` → si llegó con requisiciones (`salidas.propuestas`),
cuánto va a cada uno de sus conceptos en su lote y quién recibe, en un solo envío; si no, o con
`otro=1` («Agregar otra partida»), a qué partida; `posicion=<partida>` → en qué lote;
`p=<partida>` → cuánto y quién recibe. La captura y el envío llevan, opcionales, de cero a cinco
fotos (`salidas.FOTOS`), que el navegador sube directo al bucket (`subida_de_foto`, como las del
avance); el detalle de la salida las muestra y la lista marca las salidas que llevan.

La captura a una partida y la de varios conceptos llevan el token del registro común de
formularios ya enviados (ADR 0032) y, en esta pantalla, cuentan como el mismo formulario: un envío
que ya se registró no registra otra vez, en cualquiera de las dos direcciones (`nueva`).
"""

import json
from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

import archivos.pantallas
from almacen import almacenes, libro, otra_unidad, salidas, topes, unidades
from almacen.acceso import ALMACEN, exigir_ver_almacen
from almacen.cifras import cifra
from almacen.forms import (
    FormularioDeDevolucion,
    FormularioDeSalida,
    FormularioDeSalidaPorConcepto,
)
from almacen.models import Salida, TipoDeDocumento
from cuentas import doble_envio, enviados
from cuentas.models import Contratista
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente
from presupuesto.buscar_insumos import que_casan
from presupuesto.models import Insumo

# Las de «Salidas» por página, como los pedidos de la obra.
SALIDAS_POR_PAGINA = 100

# La captura por concepto lleva un campo por concepto, a lo más estos: arriba de este recorte trae
# los de las recepciones más recientes y dice cuántos no salen en ella, que se agregan con «Agregar
# otra partida». No es el tope de campos por envío (DATA_UPLOAD_MAX_NUMBER_FIELDS, 10 000): es lo
# que el almacenista ve en una pantalla, como hasta hoy.
CONCEPTOS_EN_LA_CAPTURA = 900


def lista(request, obra_pk):
    """Todas las salidas de la obra, de la más nueva a la más vieja, en páginas de
    `SALIDAS_POR_PAGINA`: su partida y lote, quién recibió y si llevan fotos. Una página que no
    existe lleva a la última. Es el único camino al detalle de una salida, donde se registra lo
    que regresa de ella: ninguna se queda fuera por vieja."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = exigir_ver_almacen(request.user, obra)
    de_la_obra = _con_todo(salidas.de_la_obra(obra))
    pagina = Paginator(de_la_obra, SALIDAS_POR_PAGINA).get_page(request.GET.get("pagina"))
    contexto = {
        "obra": obra,
        "edita": edita,
        "pagina": pagina,
        "almacen_comun": almacenes.comun(obra),
    }
    return render(request, "almacen/salidas.html", contexto)


def nueva(request, obra_pk):
    """Los pasos de la salida. Al llegar un envío, después del permiso y antes de decidir cuál de
    los pasos se pinta, pregunta al registro común por su token: la salida a una partida y la de
    varios conceptos de la obra cuentan como el mismo formulario, y la clase que lo apartó dice a
    dónde lleva el segundo envío y con qué mensaje (`_ya_enviada`), sin validar nada más. Un
    token de otro formulario se juzga en la captura: «caducó» (`_contestar`)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    ALMACEN.exigir(request.user, obra, envia=True)
    if request.method == "POST":
        respuesta = _preguntar(request, obra)
        if isinstance(respuesta, doble_envio.YaSeEnvio):
            return _ya_enviada(request, obra, respuesta)
    insumo = _insumo_elegido(request, obra)
    if insumo is None:
        return _paso_insumo(request, obra)
    partidas_de_la_obra = vigente.partidas_de_la_obra(obra)
    partida = _elegido(request, "p", partidas_de_la_obra)
    if partida is None:
        posicion = _elegido(request, "posicion", partidas_de_la_obra)
        if posicion is not None:
            return _paso_lote(request, obra, insumo, posicion)
        if "otro" not in request.GET:
            de_sus_requisiciones = _propuestas(obra, insumo, maximo=None)
            if de_sus_requisiciones:
                return _paso_por_concepto(request, obra, insumo, de_sus_requisiciones)
        return _paso_partida(request, obra, insumo, _propuestas(obra, insumo))
    return _paso_captura(request, obra, insumo, partida)


def salida(request, pk):
    elegida = get_object_or_404(_con_todo(Salida.objects.all()), pk=pk)
    edita = exigir_ver_almacen(request.user, elegida.insumo.obra)
    return _pantalla_de_la_salida(request, elegida, edita=edita)


def _pantalla_de_la_salida(request, elegida: Salida, *, edita: bool, escrito: dict | None = None):
    """La salida y, a quien la edita y le queda por devolver, el formulario de la devolución, con
    un token nuevo y con lo `escrito` en el que se acaba de rechazar."""
    obra = elegida.insumo.obra
    por_devolver = salidas.por_devolver(elegida)
    fotos, sin_foto = archivos.pantallas.para_ver([foto.clave for foto in elegida.fotos.all()])
    contexto = {
        "obra": obra,
        "salida": elegida,
        "fotos": fotos,
        "sin_foto": sin_foto,
        "devoluciones": elegida.devoluciones.select_related("registrada_por"),
        "por_devolver": por_devolver,
        # El tope de la devolución es lo por devolver, en la unidad de la salida.
        "en_unidad": topes.del_documento(elegida, por_devolver),
        "form": FormularioDeDevolucion(unidad=elegida.unidad, initial=escrito)
        if edita and por_devolver > 0
        else None,
    }
    return render(request, "almacen/salida.html", contexto)


@require_POST
def subida_de_foto(request, obra_pk):
    """Para static/js/fotos-de-avance.js: la URL firmada para subir una foto de una salida de la
    obra directo al bucket. La ficha solo sirve para esta obra. Si el bucket falla, 503 con el
    mensaje. La pide quien da salida (`EDITAR_ALMACEN`)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    ALMACEN.exigir(request.user, obra, envia=True)
    return archivos.pantallas.subida(request, salidas.prefijo_de_fotos(obra))


@require_POST
def devolver(request, pk):
    """Registra la devolución al almacén y vuelve a la salida, que abre el formulario con un token
    nuevo. Todo rechazo es un mensaje de error; el de lo escrito (la cantidad no se lee o es de
    más) vuelve a pintar la salida con la cantidad y la nota puestas. Después del permiso pregunta
    al registro común por el token (ADR 0032), antes que por la cantidad: si el formulario ya se
    envió, lo dice sin validar nada más; sin token, con uno ilegible o con el de otro formulario,
    «caducó». Un rechazo nunca le gana al mensaje (`_devolucion_rechazada`)."""
    elegida = get_object_or_404(_con_todo(Salida.objects.all()), pk=pk)
    ALMACEN.exigir(request.user, elegida.insumo.obra, envia=True)
    token = request.POST.get("token")
    formulario = salidas.formulario_de_la_devolucion(elegida)
    if _respondido(request, doble_envio.preguntar(token, formulario)):
        return redirect("almacen:salida", pk=elegida.pk)
    form = FormularioDeDevolucion(request.POST)
    rechazo = None
    if form.is_valid():
        try:
            salidas.devolver(
                request.user,
                elegida,
                form.cleaned_data["cantidad"],
                nota=form.cleaned_data["nota"],
                token=form.cleaned_data["token"],
            )
        except (doble_envio.YaSeEnvio, doble_envio.Caduco) as respuesta:
            _respondido(request, respuesta)
        except (salidas.SalidaRechazada, libro.MovimientoRechazado) as error:
            rechazo = str(error)
        else:
            messages.success(request, "Devolución al almacén registrada.")
    elif form.caduco():
        _devolucion_rechazada(request, token, formulario, doble_envio.CADUCO)
    else:
        rechazo = _ANOTA
    if rechazo and _devolucion_rechazada(request, token, formulario, rechazo):
        escrito = {nombre: form[nombre].value() for nombre in ("cantidad", "nota")}
        return _pantalla_de_la_salida(request, elegida, edita=True, escrito=escrito)
    return redirect("almacen:salida", pk=elegida.pk)


_ANOTA = "Anota cuánto regresa: una cantidad mayor que cero."


def _respondido(request, respuesta) -> bool:
    """Lo que contestó el registro común por el token de la devolución: si ya se envió, el
    mensaje informativo; si es de otro formulario, «caducó». False si no contestó nada."""
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        doble_envio.informar(
            request,
            "no se registró otra devolución. Para registrar otra, abre el formulario de nuevo.",
        )
    elif isinstance(respuesta, doble_envio.Caduco):
        messages.error(request, doble_envio.CADUCO)
    return respuesta is not None


def _devolucion_rechazada(request, token, formulario, mensaje: str) -> bool:
    """El rechazo de la devolución, salvo que para entonces su formulario ya se haya enviado (otro
    envío del mismo terminó mientras tanto): se vuelve a preguntar, y el mensaje le gana. True si
    quedó el rechazo."""
    if _respondido(request, doble_envio.preguntar(token, formulario)):
        return False
    messages.error(request, mensaje)
    return True


# Pasos de la captura.


@dataclass
class _Opcion:
    insumo: Insumo
    existencia: Decimal
    fuera_de_presupuestos: bool  # solo en un almacén que surte a varias obras


def _paso_insumo(request, obra):
    cantidades = libro.existencias(obra)
    q = enviados.texto(request.GET.get("q")).strip()
    insumos = Insumo.objects.filter(pk__in=[pk for pk, c in cantidades.items() if c > 0])
    casan = list(que_casan(insumos, q).order_by("descripcion", "clave"))
    fuera = _fuera_de_presupuestos(obra, casan) if almacenes.comun(obra) else set()
    opciones = [_Opcion(i, cantidades[i.pk], i.pk in fuera) for i in casan]
    contexto = {"obra": obra, "opciones": opciones, "q": q}
    return render(request, "almacen/salida_insumo.html", contexto)


def _paso_partida(request, obra, insumo, propuestas):
    """Las propuestas de su requisición, y los presupuestos por tipo con las posiciones de cada
    uno, agrupadas por etiqueta de ubicación. Con propuestas se llega aquí por «Agregar otro
    concepto», que puede volver a la captura por concepto."""
    contexto = {
        "obra": obra,
        "insumo": insumo,
        "existencia": libro.existencia(insumo),
        "propuestas": propuestas,
        "por_concepto": _a_la_salida(obra, insumo) if propuestas else "",
        "tipos": vigente.posiciones_por_etiqueta(obra),
    }
    return render(request, "almacen/salida_partida.html", contexto)


def _paso_por_concepto(request, obra, insumo, propuestas):
    """La captura de un envío a los conceptos de sus requisiciones (`propuestas`, todas, la más
    reciente primero; a lo más `CONCEPTOS_EN_LA_CAPTURA`, en el orden del árbol): un campo por
    cada uno, con su referencia al lado (`salidas.referencias`, en unidad de Opus), una unidad y
    un «quién recibe» para todos. Registra una salida por cada campo con cantidad, todo o nada
    (`salidas.registrar_envio`). La existencia y cada referencia van también en cada unidad del
    selector, para que la pantalla las lea en la elegida al cambiarla."""
    sus_unidades = unidades.de(insumo)
    fichas = request.POST.getlist("foto")
    en_la_captura = propuestas[:CONCEPTOS_EN_LA_CAPTURA]
    partidas = _en_el_orden_del_arbol(obra, en_la_captura)
    form = FormularioDeSalidaPorConcepto(
        request.POST or None,
        partidas=partidas,
        insumo=insumo,
        unidades=sus_unidades,
        usuarios=_usuarios_de(obra),
        contratistas=list(Contratista.objects.all()),
        por_omision=_por_omision(obra, insumo),
    )
    if request.method == "POST":
        respuesta = None
        if form.is_valid():
            try:
                registradas = salidas.registrar_envio(
                    request.user,
                    insumo,
                    form.cantidades(),
                    obra=obra,
                    unidad=form.cleaned_data["unidad"],
                    recibe=form.quien_recibe(),
                    nota=form.cleaned_data["nota"],
                    fotos=fichas,
                    token=form.cleaned_data["token"],
                )
            except (doble_envio.YaSeEnvio, doble_envio.Caduco) as contestada:
                respuesta = contestada
            except (salidas.SalidaRechazada, libro.MovimientoRechazado) as error:
                fichas = _rechazada(form, error, fichas)
            else:
                _avisar_lo_registrado(request, registradas)
                return redirect("almacen:salidas", obra_pk=obra.pk)
        elif (
            not form.caduco()
            and "unidad" in form.cleaned_data
            and (cantidades := list(form.cantidades().values()))
        ):
            # Le falta otra cosa (quién recibe): lo que no alcanza se dice en el mismo rechazo.
            try:
                salidas.revisar_envio(insumo, cantidades, unidad=form.cleaned_data["unidad"])
            except salidas.SalidaRechazada as error:
                fichas = _rechazada(form, error, fichas)
        if (ya := _contestar(request, obra, form, respuesta)) is not None:
            return ya
        form.ir_al_primer_error()
    existencia = libro.existencia(insumo)
    decimales = FormularioDeSalida.base_fields["cantidad"].decimal_places
    en_cada = topes.tope_en_cada_unidad(sus_unidades, existencia, decimales=decimales)
    referencias = salidas.referencias(insumo, partidas)

    def en_cada_unidad(en_opus):
        return topes.en_cada_unidad(insumo, sus_unidades, cifra_en_opus=en_opus, topes=en_cada)

    en_unidades = en_cada_unidad(existencia)
    contexto = {
        "obra": obra,
        "insumo": insumo,
        "form": form,
        "filas": [
            (p, campo, referencias[p.pk], _por_unidad(en_cada_unidad(referencias[p.pk])))
            for p, campo in form.filas()
        ],
        "faltan": len(propuestas) - len(en_la_captura),
        "existencia": existencia,
        "en_unidades": en_unidades,
        "existencia_por_unidad": _por_unidad(en_unidades),
        "en_opus": topes.equivale_en_opus(existencia, insumo.unidad),
        "decimales": decimales,
        "otro_concepto": _a_otro_concepto(obra, insumo),
        **_del_almacen_comun(obra, insumo),
        "otra_unidad": otra_unidad.enlaces(request, [insumo])[insumo.pk],
        **_fotos_del_formulario(obra, fichas),
    }
    return render(request, "almacen/salida_por_concepto.html", contexto)


def _por_unidad(vistas: list[topes.EnUnidad]) -> str:
    """Una cifra en cada unidad del selector (`topes.en_cada_unidad`), como se lee y con el nombre
    de la unidad, en JSON: {opción: «750 kilo»}. Con JavaScript, la captura por concepto copia la
    de la unidad elegida (static/js/salida-por-concepto.js)."""
    return json.dumps(
        {v.opcion: f"{cifra(v.cifra)} {v.nombre}" for v in vistas}, ensure_ascii=False
    )


def _avisar_lo_registrado(request, registradas) -> None:
    nombres = ", ".join(f"«{s.partida}»" for s in registradas)
    if len(registradas) == 1:
        messages.success(request, f"Salida registrada a {nombres}.")
    else:
        messages.success(request, f"{len(registradas)} salidas registradas: a {nombres}.")
    _avisar_lo_fuera_de_explosion(request, registradas)


def _avisar_lo_fuera_de_explosion(request, registradas) -> None:
    """De las `registradas` (de un mismo insumo), las que quedaron fuera de explosión y por qué:
    lo que ya lleva la partida contra lo que trae su explosión, o que el insumo no está en ella; y
    qué hacer si no era esa partida."""
    fuera = [s for s in registradas if s.fuera_de_explosion]
    if not fuera:
        return
    insumo = fuera[0].insumo
    partidas = [s.partida for s in fuera]
    cargado = libro.cargado(partidas, [insumo])
    explosion = salidas.explotado_en(partidas, insumo)
    por_que = [
        f"{insumo.descripcion} no está en la explosión de «{p}»"
        if explosion[p.pk] is None
        else f"«{p}» lleva {cifra(cargado[p.pk, insumo.pk])} {insumo.unidad} de "
        f"{insumo.descripcion} y su explosión es de {cifra(explosion[p.pk])}"
        for p in partidas
    ]
    messages.warning(
        request,
        f"Quedó fuera de explosión: {'; '.join(por_que)}. Si no era esa partida, devuélvela al "
        "almacén desde la salida.",
    )


def _paso_lote(request, obra, insumo, partida):
    """Los lotes de la posición, agrupados por etapa o manzana según el «Agrupar por»
    (`?agrupar=`), que vuelve a este paso con el insumo y la posición. Solo las partidas en un
    lote (`en_sus_lotes`, la única lista que lee la plantilla): la que quedó fuera de los lotes
    no se ofrece, y la plantilla lo dice."""
    posicion = vigente.posicion(partida)
    if posicion is None:
        messages.info(request, f"«{partida}» ya no está en el presupuesto vigente.")
        return redirect(reverse("almacen:nueva_salida", args=[obra.pk]) + f"?insumo={insumo.pk}")
    filtro = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    en_sus_lotes = posicion.en_sus_lotes
    contexto = {
        **filtro.contexto,
        "obra": obra,
        "insumo": insumo,
        "posicion": posicion,
        "en_sus_lotes": en_sus_lotes,
        "grupos": filtro.grupos(en_sus_lotes),
        "conservar": [("insumo", insumo.pk), ("posicion", partida.pk)],
    }
    return render(request, "almacen/salida_lote.html", contexto)


def _paso_captura(request, obra, insumo, partida):
    sus_unidades = unidades.de(insumo)
    fichas = request.POST.getlist("foto")
    form = FormularioDeSalida(
        request.POST or None,
        insumo=insumo,
        unidades=sus_unidades,
        usuarios=_usuarios_de(obra),
        contratistas=list(Contratista.objects.all()),
        por_omision=_por_omision(obra, insumo),
    )
    if request.method == "POST":
        respuesta = None
        if form.is_valid():
            try:
                registrada = salidas.registrar(
                    request.user,
                    insumo,
                    partida,
                    form.cleaned_data["cantidad"],
                    obra=obra,
                    unidad=form.cleaned_data["unidad"],
                    recibe=form.quien_recibe(),
                    nota=form.cleaned_data["nota"],
                    fotos=fichas,
                    token=form.cleaned_data["token"],
                )
            except (doble_envio.YaSeEnvio, doble_envio.Caduco) as contestada:
                respuesta = contestada
            except (salidas.SalidaRechazada, libro.MovimientoRechazado) as error:
                fichas = _rechazada(form, error, fichas)
            else:
                _avisar_lo_registrado(request, [registrada])
                return redirect("almacen:salida", pk=registrada.pk)
        elif not form.caduco() and {"cantidad", "unidad"} <= form.cleaned_data.keys():
            # Le falta otra cosa (quién recibe): lo que no alcanza se dice en el mismo rechazo.
            try:
                salidas.revisar(
                    insumo, form.cleaned_data["cantidad"], unidad=form.cleaned_data["unidad"]
                )
            except libro.MovimientoRechazado as error:
                fichas = _rechazada(form, error, fichas)
        if (ya := _contestar(request, obra, form, respuesta)) is not None:
            return ya
        form.ir_al_primer_error()
    existencia = libro.existencia(insumo)
    en_unidades, molde = topes.contra_la_existencia(
        insumo,
        sus_unidades,
        existencia,
        decimales=form.fields["cantidad"].decimal_places,
    )
    contexto = {
        "obra": obra,
        "insumo": insumo,
        "partida": partida,
        "form": form,
        "existencia": existencia,
        "en_unidades": en_unidades,
        "molde": molde,
        "explosion": salidas.explotado(partida, insumo),
        "cargado": libro.cargado([partida], [insumo]).get((partida.pk, insumo.pk), Decimal(0)),
        "otra_partida": _a_otro_concepto(obra, insumo),
        **_del_almacen_comun(obra, insumo),
        "otra_unidad": otra_unidad.enlaces(request, [insumo])[insumo.pk],
        **_fotos_del_formulario(obra, fichas),
    }
    return render(request, "almacen/salida_captura.html", contexto)


# Ayudantes.


def _preguntar(request, obra):
    """Lo que contesta el registro común por el token del envío: el formulario de la salida de la
    obra es cualquiera de sus dos clases, a una partida o a varios conceptos."""
    return doble_envio.preguntar(
        request.POST.get("token"),
        salidas.formulario_de_la_salida_a_una_partida(obra.pk),
        salidas.formulario_de_la_salida_a_varios_conceptos(obra.pk),
    )


def _ya_enviada(request, obra, ya: doble_envio.YaSeEnvio):
    """El segundo envío: el mensaje informativo y a donde llevó el primero, según la clase que
    apartó el token: la salida registrada (la que anotó) o la lista de salidas de la obra."""
    if ya.formulario == salidas.formulario_de_la_salida_a_una_partida(obra.pk):
        doble_envio.informar(
            request,
            "no se registró otra salida. Para registrar otra, abre el formulario de nuevo.",
        )
        return redirect("almacen:salida", pk=ya.registrado)
    doble_envio.informar(
        request,
        "no se registraron otras salidas. Para registrar otras, abre el formulario de nuevo.",
    )
    return redirect("almacen:salidas", obra_pk=obra.pk)


def _contestar(request, obra, form, respuesta):
    """Antes de volver a pintar la captura que no registró nada: lo que contestó la operación por
    el token o, si no contestó (el formulario no validó o la operación lo rechazó), lo que contesta
    ahora el registro, porque un rechazo nunca le gana al mensaje: otro envío del mismo formulario
    pudo terminar mientras tanto. Si ya se envió, devuelve la redirección del segundo envío; si el
    token es de otro formulario, pone «caducó» entre los errores de `form` y devuelve None."""
    if respuesta is None:
        respuesta = _preguntar(request, obra)
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _ya_enviada(request, obra, respuesta)
    if isinstance(respuesta, doble_envio.Caduco):
        form.add_error(None, str(respuesta))
    return None


def _rechazada(form, error, fichas) -> list[str]:
    """Anota en el formulario por qué no se registró la salida (o el envío) y devuelve las fichas
    de las fotos que vuelven a pintarse: ninguna si el almacenamiento no respondió, porque la
    salida ya le preguntó y no se le vuelve a preguntar. Lo que rechaza el libro es de la cantidad:
    en la salida a una partida va en su campo."""
    de_la_cantidad = isinstance(error, libro.MovimientoRechazado) and "cantidad" in form.fields
    form.add_error("cantidad" if de_la_cantidad else None, str(error))
    return [] if isinstance(error, salidas.SinAlmacenamiento) else fichas


def _fotos_del_formulario(obra, fichas) -> dict:
    """Lo que la plantilla de las fotos (`almacen/_fotos.html`) lee del contexto: las ya subidas de
    un formulario que vuelve con errores (`archivos.pantallas.ya_subidas`) y el tope."""
    return {
        "fotos": archivos.pantallas.ya_subidas(
            fichas, salidas.prefijo_de_fotos(obra), maximo=salidas.FOTOS
        ),
        "maximo_de_fotos": salidas.FOTOS,
    }


def _a_la_salida(obra, insumo) -> str:
    """El paso que sigue a elegir el insumo."""
    return reverse("almacen:nueva_salida", args=[obra.pk]) + f"?insumo={insumo.pk}"


def _a_otro_concepto(obra, insumo) -> str:
    """«Agregar otra partida» (u «Otra partida»): los pasos de hoy aunque haya propuestas."""
    return _a_la_salida(obra, insumo) + "&otro=1"


def _en_el_orden_del_arbol(obra, partidas) -> list:
    """Las `partidas` (vigentes) en el orden de los presupuestos de la obra y, en cada uno, en el
    del árbol: lote por lote y, en cada lote, sus conceptos."""
    orden = {
        p.pk: i
        for i, p in enumerate(
            p
            for presupuesto in vigente.lista_de_presupuestos(obra).en_orden
            for p in vigente.partidas(presupuesto, solo=[p.pk for p in partidas])
        )
    }
    return sorted(partidas, key=lambda p: orden.get(p.pk, len(orden)))


def _elegido(request, nombre, consulta):
    return enviados.elegido(consulta, request.GET.get(nombre))


def _insumo_elegido(request, obra) -> Insumo | None:
    """El de `insumo=`, si es de una obra del almacén de `obra`: el de ella con esa clave, si lo
    tiene; si no, el de la otra."""
    en_el_almacen = Insumo.objects.filter(obra__in=almacenes.obras_del_de(obra))
    insumo = _elegido(request, "insumo", en_el_almacen)
    if insumo is None or insumo.obra_id == obra.pk:
        return insumo
    return Insumo.objects.filter(obra=obra, clave=insumo.clave).first() or insumo


def _propuestas(obra, insumo, **maximo) -> list:
    """Las de `salidas.propuestas`, si el insumo es de la obra: las de uno de otra obra son
    partidas de la otra."""
    return salidas.propuestas(insumo, **maximo) if insumo.obra_id == obra.pk else []


def _por_omision(obra, insumo):
    """La unidad en que arranca la captura: la de la última salida de la obra. La clave que la obra
    no tiene arranca en la de Opus, aunque la otra obra la saque en otra."""
    if insumo.obra_id != obra.pk:
        return None
    return unidades.por_omision([insumo], TipoDeDocumento.SALIDA).get(insumo.pk)


def _fuera_de_presupuestos(obra, insumos) -> set[int]:
    """De `insumos`, los (pk) que no están en los presupuestos vigentes de la obra, sean de ella o
    de otra. Una consulta."""
    pks = {insumo.pk for insumo in insumos}
    return pks - set(vigente.insumos(obra).filter(pk__in=pks).values_list("pk", flat=True))


def _del_almacen_comun(obra, insumo) -> dict:
    """Lo que la captura dice solo si el almacén surte también a otra obra: su nombre y si la clave
    no está en los presupuestos de esta."""
    comun = almacenes.comun(obra)
    return {
        "almacen_comun": comun,
        "fuera_de_presupuestos": bool(comun and _fuera_de_presupuestos(obra, [insumo])),
    }


def _usuarios_de(obra) -> list:
    """Los usuarios con algún rol en la obra (o en todas), por nombre."""
    return list(
        get_user_model()
        .objects.filter(Q(asignaciones__obra=obra) | Q(asignaciones__obra__isnull=True))
        .filter(is_active=True)
        .distinct()
        .order_by("first_name", "last_name", "username")
    )


def _con_todo(consulta):
    return consulta.select_related(
        "insumo__obra",
        *vigente.para_nombrar(partida="partida", lote="lote"),
        "recibe_usuario",
        "recibe_contratista",
        "registrada_por",
    )
