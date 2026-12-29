"""Pantallas de presupuesto: publicar versiones (administrador) y el visor del árbol.

El visor puede mostrar cualquier versión (`?version=n`); fuera de esta app nadie lee versiones
concretas. Los montos (precio unitario e importes) solo llegan a la plantilla de quien puede ver
costos en la obra; si no puede ver la bolsa, sin lo que va en porcentaje (`(%)mo`). La excepción
son los costos de los conflictos de clave al publicar (`_conflictos` y
`_conflictos_con_el_almacen`).
"""

import datetime
from collections.abc import Callable
from functools import partial, wraps

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from archivos import turno
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.permisos import exigir, puede
from obras.models import Obra
from presupuesto import excel_de_la_explosion as en_excel
from presupuesto import explosion as explosiones
from presupuesto import (
    lotificacion,
    notas,
    partidas,
    publicacion,
    tipo_de_presupuesto,
    versiones,
    vigente,
    viviendas,
)
from presupuesto.acceso import PARTIDAS, PRESUPUESTOS, PUBLICACION
from presupuesto.forms import FormularioDeArchivo, FormularioDeNivel, FormularioDePublicacion
from presupuesto.hoja_de_excel import descarga
from presupuesto.models import ArchivoSubido, Lote, PartidaDeControl, Presupuesto, Renglon, Version


def subir(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    PUBLICACION.exigir(request.user, obra, envia=request.method == "POST")
    form = FormularioDeArchivo(request.POST or None, request.FILES or None)
    if request.method == "POST":
        with turno.de_uno_en_uno():  # lee el archivo entero en memoria: `archivos.turno`
            if form.is_valid():
                archivo = publicacion.subir(
                    request.user, obra, form.cleaned_data["archivo"].name, form.contenido
                )
                return redirect("presupuesto:revisar", pk=archivo.pk)
    la_ve = puede(request.user, Accion.VER_OBRA, obra)
    return render(request, "presupuesto/subir.html", {"obra": obra, "la_ve": la_ve, "form": form})


@turno.de_uno_en_uno()  # al verla y al publicar, vuelve a leer el archivo
def revisar(request, pk):
    archivo = get_object_or_404(ArchivoSubido.objects.select_related("obra"), pk=pk)
    PUBLICACION.exigir(request.user, archivo.obra, envia=request.method == "POST")
    datos = request.POST if request.method == "POST" else request.GET
    elegido = enviados.elegido(
        Presupuesto.objects.filter(obra=archivo.obra, vigente__isnull=False), datos.get("destino")
    )
    # Con un POST, sin los avisos de las partidas: el formulario de publicación no los usa, y si la
    # publicación sale bien no se pintan. `publicar` usa esta misma revisión.
    publica = request.method == "POST"
    revision = publicacion.revisar(
        archivo, elegido, enviados.texto(datos.get("nombre")), con_avisos=not publica
    )
    # Lo que la obra ya trae, por tipo (spec #525, puntos 7 y 8): se lista antes de publicar,
    # agrupa «Publicar como» y dice si la versión base sería la primera del otro tipo.
    lista = vigente.lista_de_presupuestos(archivo.obra)
    destinos = None
    if not revision.mismo_archivo:
        destinos = lista.agrupados
    # Sin nombre ni conflictos, el POST llega vacío: `request.POST or None` lo dejaría sin enlazar.
    enviado = request.POST if publica else None
    form = FormularioDePublicacion(enviado, revision=revision)
    if publica and form.is_valid():
        try:
            publicada = publicacion.publicar(
                request.user,
                archivo,
                presupuesto=elegido,
                nombre=form.cleaned_data.get("nombre", ""),
                resoluciones=form.resoluciones(),
                nivel_de_lotificacion=form.nivel_de_lotificacion(),
                revision=revision,
            )
        except publicacion.PublicacionRechazada as error:
            # Pudo aparecer un conflicto mientras se publicaba (otra obra del mismo almacén): la
            # página lo ofrece, con lo ya elegido.
            publicacion.volver_a_comparar(archivo, revision)
            form = FormularioDePublicacion(enviado, revision=revision)
            form.full_clean()
            form.add_error(None, str(error))
        else:
            version = publicada.version
            messages.success(
                request,
                f"Versión {version.numero} de {version.presupuesto} publicada"
                f"{_lo_que_cambio(version)}. "
                f"Publicado como presupuesto de {version.presupuesto.tipo.label.lower()}.",
            )
            _avisar_los_que_vuelven_con_excepcion(request, publicada.vuelven_con_excepcion)
            if publicada.replica.sucesion is not None:
                messages.warning(request, str(publicada.replica.sucesion))
            # Lo que la réplica en los lotes nuevos no pudo hacer, como al elegir las partidas.
            _avisar_lo_que_no_se_replico(request, publicada.replica)
            return redirect("presupuesto:presupuesto", pk=version.presupuesto_id)
    if publica:
        # Rechazada (el formulario o la publicación): la página es la de la revisión, con sus
        # avisos, sobre la misma revisión y sin leer otra vez el archivo.
        publicacion.completar_los_avisos(revision)
    origen = revision.opus.origen
    contexto = {
        "archivo": archivo,
        "obra": archivo.obra,
        "la_ve": puede(request.user, Accion.VER_OBRA, archivo.obra),
        "revision": revision,
        "origen": origen,
        "fecha_del_respaldo": _como_la_escribio_opus(origen.fecha_respaldo),
        "elegido": elegido,
        "destinos": destinos,
        "ya_tiene": tipo_de_presupuesto.en_cada_tipo(lista.agrupados),
        # Con este tipo marcado, la obra pasaría a traer vivienda y urbanización.
        "suma_el_tipo": (
            tipo_de_presupuesto.el_que_falta(lista.agrupados) if revision.es_base else None
        ),
        "form": form,
        "conflictos": _conflictos(revision),
        "con_el_almacen": _conflictos_con_el_almacen(revision),
    }
    return render(request, "presupuesto/revisar.html", contexto)


def _lo_que_cambio(version: Version) -> str:
    """«: 4 renglones nuevos y 0 retirados», respecto de la versión anterior; vacío en la base, que
    no tiene con cuál compararse."""
    if version.es_base:
        return ""
    nuevos = versiones.nuevos_en(version).count()
    renglones = "1 renglón nuevo" if nuevos == 1 else f"{nuevos} renglones nuevos"
    return f": {renglones} y {_contar(versiones.retirados_en(version).count(), 'retirado')}"


def _como_la_escribio_opus(fecha_respaldo: str) -> datetime.datetime | None:
    """La fecha y hora del respaldo como la escribió Opus, sin zona: es la hora local de la
    máquina del respaldo, y `|date` no corre un datetime sin zona a la de la obra. None si el
    texto del archivo no es una fecha ISO (`opus.armado` deja pasar lo que Opus dé): la revisión
    lo pinta tal cual."""
    try:
        return datetime.datetime.fromisoformat(fecha_respaldo).replace(tzinfo=None)
    except ValueError:
        return None


def _conflictos(revision) -> list[dict]:
    """Cada conflicto de la revisión con sus costos. No pregunta por `VER_COSTOS` (ADR 0002): elegir
    entre conservar y tomar una clave es parte de publicar y esos costos son lo que delata un cambio
    de medida, así que quien publica los ve aquí aunque no tenga rol en la obra. Es solo esta tabla,
    y la de los que chocan con el almacén (`_conflictos_con_el_almacen`): en el resto de la obra,
    ver costos sigue siendo de un rol."""
    return [
        {
            "conflicto": conflicto,
            "de_la_obra": conflicto.insumo.costo,
            "del_archivo": conflicto.costo,
        }
        for conflicto in revision.conflictos_en_la_obra
    ]


def _conflictos_con_el_almacen(revision) -> list[dict]:
    """Los de otra unidad que en el almacén, con el costo de la clave en cada obra que la tiene: las
    demás y, si ya está en ella, esta. Sin preguntar por `VER_COSTOS`, como `_conflictos`."""
    return [
        {
            "conflicto": conflicto,
            "de_las_obras": [
                {"insumo": insumo, "costo": insumo.costo}
                for insumo in [*conflicto.de_otras_obras, conflicto.insumo]
                if insumo is not None
            ],
            "del_archivo": conflicto.costo,
        }
        for conflicto in revision.conflictos_con_el_almacen
    ]


def presupuesto(request, pk):
    elegido = get_object_or_404(Presupuesto.objects.select_related("obra"), pk=pk)
    PRESUPUESTOS.exigir(request.user, elegido.obra)
    ve = PARTIDAS.abre(request.user, elegido.obra)
    publica = PUBLICACION.abre(request.user, elegido.obra)
    version = _version(request, elegido)
    contexto = {
        "presupuesto": elegido,
        "la_ve": puede(request.user, Accion.VER_OBRA, elegido.obra),
        "version": version,
        "es_vigente": version.pk == elegido.vigente_id,
        "historia": versiones.cambios_por_version(elegido),
        "ve_arbol": ve,
        "publica": publica,
        "hijos": [],
        "nuevos": [],
        "retirados": [],
        "lotes": vigente.lotes(elegido),
        "lotes_retirados": vigente.lotes_retirados(elegido),
        "partidas": vigente.cuantas_partidas(elegido),
    }
    if ve:
        arbol = versiones.arbol_de(version)
        # Aquí no se muestran montos: solo los nombres y los enlaces a cada renglón.
        contexto["hijos"] = [_fila(n, costos=False) for n in arbol.hijos(arbol.raiz)]
        contexto["nuevos"] = [_fila(n, costos=False) for n in arbol.nuevos()]
        contexto["retirados"] = versiones.retirados_en(version).order_by("opus_id")
        contexto["conceptos_sin_partida"] = vigente.cuantos_conceptos_sin_partida(elegido)
    return render(request, "presupuesto/presupuesto.html", contexto)


def nivel_de_lotificacion(request, pk):
    """Cambiar el nivel de lotificación (administrador), mientras el presupuesto no tenga
    partidas de control y ningún lote, ni retirado, tenga algo cargado: el recuadro «Hoy no se
    puede cambiar» pinta esas causas (`lotificacion.por_que_no_se_cambia`)."""
    exigir(request.user, Accion.PUBLICAR_PRESUPUESTOS)
    elegido = get_object_or_404(
        Presupuesto.objects.select_related("obra", "vigente"), pk=pk, vigente__isnull=False
    )
    # Los niveles salen del árbol de la vigente, sin volver a leer su archivo de Opus.
    niveles = versiones.arbol_de(elegido.vigente).niveles()
    form = FormularioDeNivel(
        request.POST or None, niveles=niveles, actual=elegido.nivel_de_lotificacion
    )
    if request.method == "POST" and form.is_valid():
        try:
            lotificacion.cambiar_nivel(
                request.user, elegido, form.cleaned_data["nivel_de_lotificacion"]
            )
        except lotificacion.CambioDeNivelRechazado as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Nivel de lotificación de {elegido} cambiado.")
            return redirect("presupuesto:presupuesto", pk=elegido.pk)
    contexto = {
        "presupuesto": elegido,
        "la_ve": puede(request.user, Accion.VER_OBRA, elegido.obra),
        "causas": lotificacion.por_que_no_se_cambia(elegido),
        "form": form,
    }
    return render(request, "presupuesto/lotificacion.html", contexto)


def partidas_de_control(request, pk):
    """Control de obra elige las partidas (agrupadores o conceptos) en la rama modelo (o en un
    lote, o en todo el árbol sin lotes), o de una vez los conceptos sin partida en la rama modelo
    o sin lotes, junta conceptos de un agrupador en una partida de varios conceptos y le cambia
    sus conceptos, confirma o corrige su etiqueta de ubicación, les pone, cambia o borra su
    nombre corto, las quita y ve sus pendientes. Sin montos: no hace falta ver costos."""
    elegido = get_object_or_404(
        Presupuesto.objects.select_related("obra"), pk=pk, vigente__isnull=False
    )
    edita = PARTIDAS.exigir(request.user, elegido.obra)
    lote = enviados.elegido(
        Lote.objects.filter(renglon__presupuesto=elegido), request.GET.get("lote")
    )
    if request.method == "POST":
        PARTIDAS.exigir(request.user, elegido.obra, envia=True)
        if "quitar" in request.POST:
            _quitar_partida(request, elegido)
        elif "conceptos_sin_partida" in request.POST:
            _elegir_los_conceptos_sin_partida(request, elegido, lote)
        elif "juntar" in request.POST:
            _juntar(request, elegido)
        elif "cambiar_conceptos" in request.POST:
            _cambiar_conceptos(request, elegido)
        else:
            _guardar_partidas(request, elegido)
        return redirect(request.get_full_path())
    # El árbol y las partidas vigentes, leídos una vez para toda la pantalla.
    lectura = partidas.Lectura(elegido)
    pendientes = partidas.pendientes(elegido, lectura)
    rama = partidas.rama(elegido, lote, para_editar=edita, lectura=lectura)
    lotes = vigente.lotes(elegido)

    # Su «Quitar» también anticipa el rechazo, aunque no estén en la rama.
    def impide_quitar(partida):
        return rama.impedimentos.quitar(partida) if edita else ""

    fuera_de_los_lotes = [
        {"partida": p, "impide_quitar": impide_quitar(p)} for p in pendientes.fuera_de_los_lotes
    ]
    comparten_lote, llegaron_con_su_lote = (
        [
            {"partida": f.partida, "enlace": f.enlace, "impide_quitar": impide_quitar(f.partida)}
            for f in filas
        ]
        for filas in (pendientes.comparten_lote, pendientes.llegaron_con_su_lote)
    )
    contexto = {
        "presupuesto": elegido,
        "rama": rama,
        "agrupadores": rama.agrupadores,
        "lotes": lotes,
        "de_una_vez": _de_una_vez(rama, len(lotes)) if edita else None,
        "etiquetas": vigente.etiquetas(elegido, lectura.la_rama),
        "niveles": partidas.NIVELES,
        "edita": edita,
        "conceptos_sin_partida": len(pendientes.conceptos),
        "sin_partida": _sin_partida_sin_montos(pendientes.por_lote),
        "retiradas": pendientes.retiradas,
        "fuera_de_la_rama_modelo": pendientes.fuera_de_la_rama_modelo,
        "de_la_rama_sin_lote": pendientes.de_la_rama_sin_lote,
        "fuera_de_los_lotes": fuera_de_los_lotes,
        "comparten_lote": comparten_lote,
        "llegaron_con_su_lote": llegaron_con_su_lote,
        "anidadas": pendientes.anidadas,
        "sin_partida_en_la_rama": pendientes.sin_partida_en_la_rama,
    }
    return render(request, "presupuesto/partidas.html", contexto)


def _guardar_partidas(request, elegido: Presupuesto) -> None:
    """Las etiquetas que control de obra cambió (`etiqueta-partida-<pk>`), los nombres cortos que
    puso, cambió o borró (`nombre-partida-<pk>`) y los agrupadores y conceptos que marcó
    (`renglon`), con la etiqueta que confirmó para cada uno (`etiqueta-renglon-<pk>`). Todo o
    nada. Si con eso cambian los niveles del prototipo y cuántas viviendas cuentan, lo avisa."""
    ids = enviados.enteros(request.POST.getlist("renglon"))
    renglones = list(Renglon.objects.filter(presupuesto=elegido, pk__in=ids))
    confirmadas = {
        r.pk: enviados.texto(request.POST[f"etiqueta-renglon-{r.pk}"])
        for r in renglones
        if f"etiqueta-renglon-{r.pk}" in request.POST
    }
    cambios = _por_partida(request.POST, "etiqueta-partida-")
    nombres = _por_partida(request.POST, "nombre-partida-")
    try:
        with transaction.atomic():
            # Las partidas, leídas una vez con el presupuesto ya bloqueado: las comparten quién
            # manda, la etiqueta, el nombre corto, los avisos y, si se marcó algo, la elección,
            # que además arma el árbol. Las que crea `elegir` son de posiciones nuevas, que esta
            # lectura no conoce: de ellas `es_replica` responde por su modelo, sin releer.
            lectura = partidas.lectura_para_guardar(elegido, con_el_arbol=bool(renglones))
            la_rama = lectura.la_rama
            niveles = vigente.etiquetas(lectura.presupuesto, la_rama)  # antes de cambiarlas
            cambiadas = (
                partidas.etiquetar(request.user, elegido, cambios, lectura) if cambios else []
            )
            nombradas = partidas.nombrar(request.user, elegido, nombres, lectura) if nombres else []
            eleccion = (
                partidas.elegir(request.user, elegido, renglones, confirmadas, lectura=lectura)
                if renglones
                else None
            )
            # Las etiquetas cambiaron en la misma lectura, que no trae lo elegido: con ello, los
            # niveles son los de la rama modelo de ahora, que pudo nacer al elegir. Lo elegido a
            # mano en otro lote no le pone niveles al prototipo.
            queda = la_rama
            if eleccion is not None:
                queda = vigente.rama_modelo(
                    lectura.presupuesto, [*la_rama.vigentes, *eleccion.creadas]
                )
            quedan = vigente.etiquetas(lectura.presupuesto, queda)
            de_las_viviendas = viviendas.al_cambiar_los_niveles(
                lectura.presupuesto, niveles, quedan
            )
    except (
        partidas.EtiquetaRechazada,
        partidas.NombreRechazado,
        partidas.EleccionRechazada,
    ) as error:
        messages.error(request, str(error))
        return
    if not cambiadas and not nombradas and eleccion is None:
        messages.error(
            request,
            "Marca al menos un agrupador o un concepto, o cambia una etiqueta o un nombre corto.",
        )
        return
    if cambiadas:
        _avisar_guardadas(
            request,
            la_rama,
            cambiadas,
            "etiqueta de ubicación cambiada",
            "etiquetas de ubicación cambiadas",
        )
    if nombradas:
        _avisar_guardadas(
            request, la_rama, nombradas, "nombre corto cambiado", "nombres cortos cambiados"
        )
    if eleccion is not None:
        _avisar_guardadas(
            request,
            la_rama,
            eleccion.creadas,
            "partida de control elegida",
            "partidas de control elegidas",
        )
        _avisar_sin_casar(request, eleccion.sin_casar)
    if de_las_viviendas:
        messages.warning(request, de_las_viviendas)


def _avisar_los_que_vuelven_con_excepcion(request, lotes: list[Lote]) -> None:
    """Los lotes que la versión trajo de vuelta con excepciones en sus viviendas, que conservan las
    suyas: como «Guardar» las viviendas del prototipo, pero dicho para el administrador que publica,
    que de serie no edita los lotes."""
    if not lotes:
        return
    messages.warning(
        request,
        f"No se replicaron las viviendas del prototipo en {_contar(len(lotes), 'lote')} "
        "con excepciones: "
        f"{', '.join(lote.nombre for lote in lotes)}. Control de obra los ajusta en su ficha o "
        "los vuelve al prototipo.",
    )


def _avisar_lo_que_no_se_replico(request, replica: partidas.LoQueNoSeReplico) -> None:
    """Lo que la réplica no pudo hacer, siempre en este orden: las réplicas que no casaron y los
    conceptos que una réplica de varios conceptos no lleva."""
    _avisar_sin_casar(request, replica.sin_casar)
    _avisar_ya_ocupados(request, replica.ya_ocupados)


def _avisar_sin_casar(request, sin_casar: list[tuple[Lote, PartidaDeControl]]) -> None:
    """Las réplicas que no casaron: con nombre si son pocas y, si no, solo cuántas y en cuántos
    lotes. No quedan en los pendientes cuando a ese lote le falta el renglón: se dice cómo
    elegirlas."""
    if not (n := len(sin_casar)):
        return
    cuantos_lotes = len({lote.pk for lote, _ in sin_casar})
    if n <= partidas.AVISOS_CON_NOMBRE:
        detalle = "; ".join(f"«{p.nombre}» en «{lote.nombre}»" for lote, p in sin_casar)
        texto = f"No {'casó' if n == 1 else 'casaron'}: {detalle}."
    else:
        texto = f"No casaron {n} réplicas, en {_contar(cuantos_lotes, 'lote')}."
    donde = "ese lote" if cuantos_lotes == 1 else "esos lotes"
    messages.warning(request, f"{texto} Lo que haga falta se elige a mano en {donde}.")


def _avisar_ya_ocupados(request, ya_ocupados: list[partidas.ConceptoYaOcupado]) -> None:
    """Los conceptos que una réplica de varios conceptos no lleva porque en su lote ya son de
    otra partida: cada uno con su lote y la partida que lo ocupa si son pocos y, si no, solo
    cuántos y en cuántos lotes."""
    if not (n := len(ya_ocupados)):
        return
    if n <= partidas.AVISOS_CON_NOMBRE:
        messages.warning(request, "; ".join(map(str, ya_ocupados)) + ".")
        return
    lotes = _contar(len({aviso.lote.pk for aviso in ya_ocupados}), "lote")
    messages.warning(
        request,
        f"{n} conceptos ya son de otra partida en su lote, en {lotes}: sus réplicas quedan sin"
        " ellos.",
    )


def _avisar_guardadas(
    request,
    la_rama: vigente.RamaModelo,
    guardadas: list[PartidaDeControl],
    en_singular: str,
    en_plural: str,
) -> None:
    """El mensaje de las partidas que guardó control de obra (`_las_guardadas`)."""
    messages.success(request, _las_guardadas(la_rama, guardadas, en_singular, en_plural))


def _las_guardadas(
    la_rama: vigente.RamaModelo,
    guardadas: list[PartidaDeControl],
    en_singular: str,
    en_plural: str,
) -> str:
    """«2 etiquetas de ubicación cambiadas y 4 réplicas en los demás lotes.»: las partidas que
    guardó control de obra (`en_singular` o `en_plural`, lo que se hizo con ellas) y, aparte,
    sus réplicas, que se guardan con ellas."""
    n = sum(1 for p in guardadas if not la_rama.es_replica(p))
    texto = f"{n} {en_singular if n == 1 else en_plural}"
    if replicas := len(guardadas) - n:
        texto += f" y {_contar(replicas, 'réplica')} en los demás lotes"
    return texto + "."


def _por_partida(datos, prefijo: str) -> dict[int, str]:
    """{pk de la partida: valor} de los campos `<prefijo><pk>` del formulario."""
    return {
        pk: enviados.texto(valor)
        for nombre, valor in datos.items()
        if nombre.startswith(prefijo)
        and (pk := enviados.entero(nombre.removeprefix(prefijo))) is not None
    }


def _de_una_vez(rama: partidas.Rama, cuantos_lotes: int) -> dict | None:
    """El botón para elegir de una vez los conceptos sin partida (`boton`) y lo que dice la
    ventana emergente que lo confirma (`confirmacion`), o None si no falta ninguno o la rama no
    es la modelo."""
    n = len(rama.conceptos_sin_partida)
    if not n:
        return None
    replicas = ""
    if cuantos_lotes > 1:
        otros = "el otro lote" if cuantos_lotes == 2 else f"los otros {cuantos_lotes - 1} lotes"
        suyas = "su réplica" if n == 1 and cuantos_lotes == 2 else "sus réplicas"
        replicas = f", con {suyas} en {otros}"
    if n == 1:
        boton, crea = "Elegir el concepto sin partida", "Se creará 1 partida de control"
    else:
        boton, crea = f"Elegir los {n} conceptos sin partida", f"Se crearán {n} partidas de control"
    return {"boton": boton + replicas, "confirmacion": crea + replicas + "."}


def _avisa_las_viviendas(operacion):
    """La operación de Partidas de control que crea o quita partidas y con eso puede cambiar los
    niveles del prototipo, con el mismo aviso que «Guardar» (`_guardar_partidas`) después de sus
    mensajes: cuántas viviendas dejan de contar. Los niveles de antes y de después se leen aquí para
    todas, en la misma transacción y con el presupuesto ya bloqueado. Una operación rechazada no
    los cambia, así que no avisa. Sin lotes no hay viviendas ni aviso: no se leen.

    La operación no pone sus mensajes, ni el de su rechazo: devuelve la función que los pone, y se
    llama aquí al terminar la transacción. Si algo truena antes, la base se deshace y no queda el
    mensaje de algo que no se guardó."""

    @wraps(operacion)
    def con_su_aviso(request, elegido: Presupuesto, *args) -> None:
        de_las_viviendas = ""
        with transaction.atomic():
            # Con el candado: el de `elegido` se leyó antes y pudo cambiar.
            bloqueado = Presupuesto.objects.select_for_update(of=("self",)).get(pk=elegido.pk)
            if bloqueado.nivel_de_lotificacion is None:
                pone_sus_mensajes = operacion(request, elegido, *args)
            else:
                lectura = partidas.lectura_para_guardar(elegido)
                niveles = vigente.etiquetas(lectura.presupuesto, lectura.la_rama)
                pone_sus_mensajes = operacion(request, elegido, *args)
                quedan = vigente.etiquetas(lectura.presupuesto)
                de_las_viviendas = viviendas.al_cambiar_los_niveles(
                    lectura.presupuesto, niveles, quedan
                )
        pone_sus_mensajes()
        if de_las_viviendas:
            messages.warning(request, de_las_viviendas)

    return con_su_aviso


@_avisa_las_viviendas
def _elegir_los_conceptos_sin_partida(
    request, elegido: Presupuesto, lote: Lote | None
) -> Callable[[], None]:
    try:
        eleccion = partidas.elegir_los_conceptos_sin_partida(request.user, elegido, lote)
    except partidas.EleccionRechazada as error:
        return partial(messages.error, request, str(error))
    # Aquí y no al ponerlo: lee las partidas.
    texto = _las_guardadas(
        vigente.rama_modelo(elegido),
        eleccion.creadas,
        "partida de control elegida",
        "partidas de control elegidas",
    )

    def sus_mensajes() -> None:
        messages.success(request, texto)
        _avisar_sin_casar(request, eleccion.sin_casar)

    return sus_mensajes


@_avisa_las_viviendas
def _juntar(request, elegido: Presupuesto) -> Callable[[], None]:
    """Los conceptos marcados (`renglon`, en el orden de la rama) del agrupador cuya ventana de
    juntar se envió (`juntar`) en una partida de varios conceptos, con lo que se escribió en
    ella: su nombre corto (`nombre-juntar-<pk>`) y su etiqueta (`etiqueta-juntar-<pk>`). Lo
    marcado en otro agrupador, para elegirlo, no va."""
    agrupador = enviados.entero(request.POST.get("juntar"))
    conceptos = _del_agrupador(elegido, agrupador, _marcados(request, elegido, "renglon"))
    etiqueta = request.POST.get(f"etiqueta-juntar-{agrupador}")
    try:
        eleccion = partidas.juntar(
            request.user,
            elegido,
            conceptos,
            enviados.texto(request.POST.get(f"nombre-juntar-{agrupador}")),
            etiqueta=None if etiqueta is None else enviados.texto(etiqueta),
        )
    except partidas.EleccionRechazada as error:
        return partial(messages.error, request, str(error))
    juntada, *replicas = eleccion.creadas
    texto = f"Partida de control «{juntada.nombre}» creada con {len(conceptos)} conceptos"
    if replicas:
        texto += f" y {_contar(len(replicas), 'réplica')} en los demás lotes"

    def sus_mensajes() -> None:
        messages.success(request, texto + ".")
        _avisar_lo_que_no_se_replico(request, eleccion)

    return sus_mensajes


@_avisa_las_viviendas
def _cambiar_conceptos(request, elegido: Presupuesto) -> Callable[[], None]:
    """Los conceptos de una partida de varios conceptos (`cambiar_conceptos`, su pk): los que
    quedaron marcados en su renglón (`conceptos-partida-<pk>`), suyos o de su agrupador."""
    partida = get_object_or_404(
        PartidaDeControl,
        presupuesto=elegido,
        pk=enviados.entero(request.POST.get("cambiar_conceptos")),
    )
    conceptos = _marcados(request, elegido, f"conceptos-partida-{partida.pk}")
    try:
        cambio = partidas.cambiar_conceptos(request.user, partida, conceptos)
    except partidas.EleccionRechazada as error:
        return partial(messages.error, request, str(error))
    modelo, *replicas = cambio.cambiadas
    texto = f"«{modelo.nombre}» queda con {len(conceptos)} conceptos"
    if replicas:
        texto += f" y {_contar(len(replicas), 'réplica')} en los demás lotes"

    def sus_mensajes() -> None:
        messages.success(request, texto + ".")
        _avisar_lo_que_no_se_replico(request, cambio)

    return sus_mensajes


def _del_agrupador(
    elegido: Presupuesto, agrupador: int | None, conceptos: list[Renglon]
) -> list[Renglon]:
    """De esos conceptos, los que cuelgan de `agrupador` (su pk) en la vigente
    (`Arbol.agrupador_de`), en el mismo orden."""
    arbol = versiones.arbol_de(versiones.vigente_de(elegido))
    return [
        concepto
        for concepto in conceptos
        if concepto in arbol
        and (suyo := arbol.agrupador_de(concepto)) is not None
        and suyo.renglon_id == agrupador
    ]


def _marcados(request, elegido: Presupuesto, campo: str) -> list[Renglon]:
    """Los renglones del presupuesto marcados en las casillas `campo`, en el orden de la rama y
    sin repetir."""
    ids = enviados.enteros(request.POST.getlist(campo))
    por_pk = Renglon.objects.filter(presupuesto=elegido).in_bulk(ids)
    return [por_pk[i] for i in dict.fromkeys(ids) if i in por_pk]


@_avisa_las_viviendas
def _quitar_partida(request, elegido: Presupuesto) -> Callable[[], None]:
    partida = get_object_or_404(
        PartidaDeControl, presupuesto=elegido, pk=enviados.entero(request.POST.get("quitar"))
    )
    try:
        quitadas = partidas.quitar(request.user, partida)
    except partidas.QuitarRechazado as error:
        return partial(messages.error, request, str(error))
    # En los vigentes, como lo dijo la ventana (`Opcion.lotes_al_quitar`).
    lotes = len(vigente.lotes(elegido, solo=[p.lote_id for p in quitadas if p.lote_id]))
    donde = f" en {lotes} lotes" if lotes > 1 else ""
    return partial(messages.success, request, f"{partida.nombre} quitada{donde}.")


def renglon(request, pk, renglon_pk):
    elegido, version, estable = _renglon_visible(request, pk, renglon_pk)
    arbol = versiones.arbol_de(version)
    costos = puede(request.user, Accion.VER_COSTOS, elegido.obra)
    bolsa = puede(request.user, Accion.VER_BOLSA, elegido.obra)
    es_vigente = version.pk == elegido.vigente_id
    contexto = {
        "presupuesto": elegido,
        "version": version,
        "es_vigente": es_vigente,
        "renglon": estable,
        "costos": costos,
        "nodo": None,
        "ancestros": [],
        "hijos": [],
    }
    if estable in arbol:
        nodo, hijos = arbol.nodo(estable), arbol.hijos(estable)
        # De qué partida es cada fila: un hecho de la vigente, que no se afirma de otra versión.
        marcas = partidas.marcas(elegido, arbol, nodo) if es_vigente else {}
        if costos and not bolsa:
            # Como en la explosión: sin lo que va en porcentaje (`(%)mo`, la bolsa de la obra),
            # que se deduciría restando la explosión del importe de Opus.
            nodo, *hijos = versiones.sin_porcentaje(version, [nodo, *hijos])
        contexto["nodo"] = _fila(nodo, costos, marcas.get(nodo.renglon_id))
        # Los ancestros solo van en la miga de pan: sin montos.
        contexto["ancestros"] = [_fila(n, costos=False) for n in arbol.ancestros(estable)]
        contexto["hijos"] = [_fila(n, costos, marcas.get(n.renglon_id)) for n in hijos]
    return render(request, "presupuesto/renglon.html", contexto)


def explosion(request, pk, renglon_pk):
    contexto = _explosion_del_renglon(request, pk, renglon_pk)
    return render(request, "presupuesto/explosion.html", contexto)


def explosion_de_la_obra(request, obra_pk):
    """La explosión de insumos de la obra: la de las versiones vigentes de los presupuestos que
    se marquen (todos al entrar). La abre quien ve los presupuestos en la obra."""
    contexto = _explosion_de_la_obra(request, obra_pk)
    return render(request, "presupuesto/explosion_de_la_obra.html", contexto)


def explosion_excel(request, pk, renglon_pk):
    """El Excel de la explosión de un renglón, con las opciones de la URL (las de la pantalla).
    Si el renglón no está en la versión o no trae insumos, no hay archivo: redirige a la
    pantalla, con la misma consulta, que lo dice (la liga tecleada o de una pestaña vieja)."""
    contexto = _explosion_del_renglon(request, pk, renglon_pk)
    elegido, version, estable = contexto["presupuesto"], contexto["version"], contexto["renglon"]
    if not contexto["explosion"].con_insumos:
        pantalla = reverse("presupuesto:explosion", args=[elegido.pk, estable.pk])
        consulta = request.GET.urlencode()
        return redirect(f"{pantalla}?{consulta}" if consulta else pantalla)
    encabezado = en_excel.Encabezado(
        obra=elegido.obra.nombre,
        alcance=f"{elegido.nombre} › {estable}",
        version=(
            f"vigente ({version.numero})"
            if contexto["es_vigente"]
            else f"{version.numero}, no vigente"
        ),
        fecha=timezone.localdate(),
        numero=version.numero,
        insumos_de_hoy=contexto["insumos_de_hoy"],
    )
    libro = en_excel.libro(contexto["explosion"], encabezado)
    return descarga(libro, f"explosion-{slugify(elegido.nombre)}-{slugify(str(estable))[:60]}.xlsx")


def explosion_de_la_obra_excel(request, obra_pk):
    """El Excel de la explosión de la obra, con las opciones de la URL (las de la pantalla)."""
    contexto = _explosion_de_la_obra(request, obra_pk)
    obra = contexto["obra"]
    encabezado = en_excel.Encabezado(
        obra=obra.nombre,
        alcance="La obra",
        version="Las vigentes de sus presupuestos",
        fecha=timezone.localdate(),
    )
    libro = en_excel.libro(contexto["explosion"], encabezado)
    return descarga(libro, f"explosion-{slugify(obra.nombre)}.xlsx")


def explosion_impresa(request, pk, renglon_pk):
    """La explosión de un renglón para imprimir o guardar como PDF desde el navegador: la misma
    de la pantalla, con las opciones de la URL, en una página sin menú ni controles (`_impresa`).
    El documento para los maistros es esta vista con solo mano de obra, a salario base y
    dividida."""
    contexto = _impresa(_explosion_del_renglon(request, pk, renglon_pk))
    return render(request, "presupuesto/explosion_impresa.html", contexto)


def explosion_de_la_obra_impresa(request, obra_pk):
    """La explosión de la obra para imprimir, como `explosion_impresa`: la misma de la pantalla,
    con los presupuestos marcados y las opciones de la URL, sin menú ni controles."""
    contexto = _impresa(_explosion_de_la_obra(request, obra_pk))
    return render(request, "presupuesto/explosion_de_la_obra_impresa.html", contexto)


def _impresa(contexto: dict) -> dict:
    """Lo que la hoja de impresión pinta distinto de la pantalla: cada lote de la división por
    partida de control abierto (`abiertos`) y, con «salario base», sin las columnas de FSR y a
    salario real (`sin_columnas_de_salario_real`)."""
    return {
        **contexto,
        "abiertos": True,
        "sin_columnas_de_salario_real": not contexto["explosion"].opciones.a_salario_real,
    }


def _explosion_del_renglon(request, pk, renglon_pk) -> dict:
    """Lo que pintan la pantalla, el Excel y la impresión de la explosión de un renglón (403 a
    quien no ve los presupuestos de la obra): la explosión con las opciones de la URL, como la ve
    quien consulta."""
    elegido, version, estable = _renglon_visible(request, pk, renglon_pk)
    quien = explosiones.QuienConsulta.en(request.user, elegido.obra)
    alcance = explosiones.DeUnRenglon(elegido, version, estable)
    opciones = explosiones.Opciones.de_la_consulta(request.GET)
    es_vigente = version.pk == elegido.vigente_id
    return {
        "presupuesto": elegido,
        "version": version,
        "es_vigente": es_vigente,
        "insumos_de_hoy": "" if es_vigente else notas.insumos_de_hoy(version.numero),
        "renglon": estable,
        "costos": quien.costos,
        "explosion": explosiones.explotar(alcance, opciones, quien),
    }


def _explosion_de_la_obra(request, obra_pk) -> dict:
    """Lo que pintan la pantalla, el Excel y la impresión de la explosión de la obra (403 a quien
    no ve sus presupuestos): la de los presupuestos marcados con las opciones de la URL, como la
    ve quien consulta."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    PARTIDAS.exigir(request.user, obra)
    quien = explosiones.QuienConsulta.en(request.user, obra)
    alcance = explosiones.DeLaObra.de_la_consulta(obra, request.GET)
    opciones = explosiones.Opciones.de_la_consulta(request.GET)
    return {
        "obra": obra,
        "costos": quien.costos,
        "explosion": explosiones.explotar(alcance, opciones, quien),
    }


def _renglon_visible(request, pk, renglon_pk) -> tuple[Presupuesto, Version, Renglon]:
    elegido = get_object_or_404(Presupuesto.objects.select_related("obra"), pk=pk)
    PARTIDAS.exigir(request.user, elegido.obra)
    estable = get_object_or_404(Renglon, presupuesto=elegido, pk=renglon_pk)
    return elegido, _version(request, elegido), estable


def _version(request, elegido: Presupuesto) -> Version:
    numero = enviados.entero(request.GET.get("version"))
    if numero is None:
        if elegido.vigente is None:
            raise Http404
        return elegido.vigente
    return get_object_or_404(Version, presupuesto=elegido, numero=numero)


def _sin_partida_sin_montos(por_lote: list[partidas.LoteSinPartida]) -> list[dict]:
    """Los pendientes sin partida como los pinta la pantalla de partidas: sin el nodo de cada
    concepto ni el importe del lote o del agrupador (quien la abre puede no ver costos)."""
    return [
        {
            "lote": del_lote.lote,
            "etiqueta": del_lote.etiqueta,
            "cuenta": del_lote.cuenta,
            "agrupadores": [
                {
                    "renglon_id": agrupador.agrupador and agrupador.agrupador.renglon_id,
                    "etiqueta": agrupador.etiqueta,
                    "cuenta": agrupador.cuenta,
                    "enlace": agrupador.enlace,
                    "conceptos": [_fila(c.nodo, costos=False) for c in agrupador.conceptos],
                }
                for agrupador in del_lote.agrupadores
            ],
        }
        for del_lote in por_lote
    ]


def _fila(nodo, costos: bool, marca: partidas.Marca | None = None) -> dict:
    """Lo que la plantilla puede saber de un renglón: sin montos si no puede ver costos. `marca`:
    de qué partida de control es (solo en la versión vigente)."""
    return {
        "renglon_id": nodo.renglon_id,
        "tipo": nodo.tipo,
        "es_concepto": nodo.es_concepto,
        "nivel": nodo.nivel,
        "clave": nodo.clave,
        "descripcion": nodo.descripcion,
        "unidad": nodo.unidad,
        "cantidad": nodo.cantidad if nodo.es_concepto else None,
        "precio_unitario": nodo.precio_unitario if costos and nodo.es_concepto else None,
        "total": nodo.total if costos else None,
        "nuevo": nodo.nuevo,
        "marca": marca,
    }


def _contar(n: int, palabra: str) -> str:
    return f"{n} {palabra}{'' if n == 1 else 's'}"
