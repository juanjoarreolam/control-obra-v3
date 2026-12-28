"""Pantallas del programa semanal, pensadas para el celular del residente.

Las ve quien tiene «ver el programa»; capturan, además, quienes tienen «capturar el programa»
(`programa.pantallas`). Ninguna muestra importes, a nadie (ADR 0004).

    obra        -> los presupuestos de la obra, cada uno con su tipo y cuántas actividades que
                   cuentan tiene en las semanas visibles («sin actividades» si ninguna cuenta), y
                   qué semanas siguientes aún no tienen ninguna. Si la
                   obra trae de los dos tipos, agrupados bajo «Vivienda» y «Urbanización»
                   (`vigente.lista_de_presupuestos`); si no, en el mismo orden y sin banda
    presupuesto -> sus lotes con cuántas actividades que cuentan tiene cada uno en las semanas
                   visibles y cuántas de ellas son de contratistas; el lote con actividades de
                   las que ninguna cuenta lo dice («ninguna cuenta: retiradas o pendientes»).
                   Filtrados por etapa y manzana y agrupados según «Agrupar por» (sin lotes, su
                   hoja). Aparte, los lotes retirados con actividades, con el total de todas
                   las suyas
    lote        -> la hoja del lote: cada partida con la semana en curso en solo lectura y las 4
                   siguientes por pasos; se guarda toda junta, menos la partida que otra persona
                   cambió mientras se capturaba: esa no se guarda, y la hoja vuelve con lo escrito
                   y, junto a cada semana, lo que dice ahora
    en_masa     -> varias partidas de control, cada una a su paso, en la misma semana y en los
                   lotes que se marquen (`programa.varios_lotes`), con un solo guardado: «—» no
                   toca la partida y lo que se rechaza en un lote no detiene a los demás. Lo
                   guardado se dice en un mensaje y lo que no se pudo, en un aviso por partida;
                   vuelve con los mismos lotes y la misma semana marcados. Las partidas van por
                   etiqueta de ubicación y, dentro, por agrupador; los lotes son todos los del
                   presupuesto, agrupados según «Agrupar por», y cada uno dice solo su nombre.
                   La partida que una versión dejó fuera de los lotes no se programa: se dice
                   bajo su nombre

Las dos listas cuentan como el aviso de obra sin programa (`actividades.que_cuentan`): sin las de
partidas pendientes, retiradas o movidas de lote ni las de lotes retirados (ADR 0013).
"""

import datetime
from collections import Counter, defaultdict
from typing import NamedTuple
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from avance import alcance
from cuentas import enviados
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, aviso_de_cambios
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente
from presupuesto.models import Lote, Presupuesto
from programa import actividades, hoja, pantallas, reglas, semanas, sugerencia, varios_lotes
from programa.actividades import ProgramaRechazado
from programa.avisos import sin_programa
from programa.reglas import Cambio


class LoteDelPrograma(NamedTuple):
    """Un renglón de la lista de lotes del presupuesto (`programa/_lote_del_programa.html`)."""

    lote: Lote
    cuantas: int  # sus actividades que cuentan en las semanas visibles
    de_contratistas: int  # de ellas, las de contratistas
    alguna: bool  # si tiene alguna actividad, aunque no cuente


def obra(request, obra_pk):
    elegida = get_object_or_404(Obra, pk=obra_pk)
    captura = pantallas.lo_captura(request.user, elegida)
    visibles = semanas.visibles(elegida)
    cuentan = actividades.que_cuentan(elegida, actividades.de_la_obra(elegida, visibles))
    cuantas = Counter(a.presupuesto_id for a in cuentan)
    lista = vigente.lista_de_presupuestos(elegida)
    presupuestos = lista.en_orden
    contexto = {
        "obra": elegida,
        "semanas": visibles,
        "presupuestos": presupuestos,
        "grupos": lista.agrupando(lambda p: (p, cuantas.get(p.pk, 0))),
        "por_tipo": lista.con_los_dos_tipos,
        "faltan": sin_programa(elegida) if presupuestos else [],
        "captura": captura,
    }
    return render(request, "programa/obra.html", contexto)


def presupuesto(request, pk):
    elegido = pantallas.presupuesto(pk)
    if elegido.nivel_de_lotificacion is None:
        return _hoja(request, elegido, None)
    captura = pantallas.lo_captura(request.user, elegido.obra)
    filtros = ficha_del_lote.FiltroDeLotes(elegido.obra, request.GET)
    visibles = semanas.visibles(elegido.obra)
    del_presupuesto = list(
        actividades.de_la_obra(elegido.obra, visibles).filter(presupuesto=elegido)
    )
    todas = Counter(a.lote_id for a in del_presupuesto)
    pares = [
        (a.partida_id, a.lote_id) for a in actividades.que_cuentan(elegido.obra, del_presupuesto)
    ]
    de_quien = alcance.contratistas(pares)
    cuantas = Counter(lote for _, lote in pares)
    de_contratistas = Counter(lote for partida, lote in pares if (partida, lote) in de_quien)
    retirados = [lote for lote in vigente.lotes_retirados(elegido) if lote.pk in todas]
    lotes = [
        LoteDelPrograma(lote, cuantas[lote.pk], de_contratistas[lote.pk], lote.pk in todas)
        for lote in vigente.lotes(elegido)
        if filtros.pasa(lote)
    ]
    contexto = {
        "obra": elegido.obra,
        "presupuesto": elegido,
        "semanas": visibles,
        "lotes": lotes,
        "grupos": filtros.grupos(lotes, lote=lambda fila: fila.lote),
        "retirados": [(lote, todas[lote.pk]) for lote in retirados if filtros.pasa(lote)],
        "captura": captura,
        **filtros.contexto,
    }
    return render(request, "programa/presupuesto.html", contexto)


def lote(request, pk, lote_pk):
    elegido = pantallas.presupuesto(pk)
    return _hoja(request, elegido, pantallas.lote_del_presupuesto(elegido, lote_pk))


def _hoja(request, presupuesto: Presupuesto, lote: Lote | None):
    obra = presupuesto.obra
    captura = pantallas.lo_captura(request.user, obra)
    la_hoja = hoja.de(presupuesto, lote)
    errores: list[str] = []
    if request.method == "POST":
        pantallas.exigir_que_lo_capture(request.user, obra)
        mostrado = _mostrado(request, la_hoja)
        try:
            guardado = actividades.guardar(
                request.user, obra, _cambios(request, la_hoja), mostrado=mostrado
            )
        except ProgramaRechazado as rechazo:
            errores = rechazo.porques
            _como_se_mando(request, la_hoja, mostrado, {})
        else:
            _avisar(request, guardado)
            if not guardado.cambiaron:
                aqui = (
                    reverse("programa:lote", args=[presupuesto.pk, lote.pk])
                    if lote
                    else reverse("programa:presupuesto", args=[presupuesto.pk])
                )
                return redirect(aqui)
            la_hoja = hoja.de(presupuesto, lote)  # con lo que dice ahora
            _como_se_mando(request, la_hoja, mostrado, guardado.juicios)
    contexto = {
        "obra": obra,
        "presupuesto": presupuesto,
        "hoja": la_hoja,
        "aviso_del_saldo": reglas.aviso_del_saldo(la_hoja.avance_conocido),
        "captura": captura and bool(la_hoja.editables),
        "errores": errores,
        # Lo no cumplido la semana pasada (#215): se ve con «ver» y se acepta con «capturar».
        "sugerencia": sugerencia.de(presupuesto, lote, avance_conocido=la_hoja.avance_conocido),
        "acepta": captura,
    }
    return render(request, "programa/hoja.html", contexto)


def en_masa(request, pk):
    """Varias partidas de control, cada una a su paso, en la misma semana y en los lotes que se
    marquen (`programa.varios_lotes`). `?posicion=` ya no significa nada."""
    elegido = pantallas.presupuesto(pk)
    if elegido.nivel_de_lotificacion is None:
        raise Http404
    obra = elegido.obra
    pantallas.exigir_que_lo_capture(request.user, obra)
    # La de fuera de los lotes no tiene ubicación y no se programa: la posición sale si le queda
    # alguna en su lote (#471).
    posiciones = [p for p in vigente.posiciones(elegido) if p.en_sus_lotes]
    lotes = vigente.lotes(elegido)
    filtros = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    # Lo que trae la dirección al volver de guardar; desde la lista de lotes, nada.
    pedido = vuelta = varios_lotes.al_volver(lotes, request.GET)
    if request.method == "POST":
        pedido = varios_lotes.leer(obra, posiciones, lotes, request.POST)
        if not pedido.error:
            guardado = actividades.guardar(
                request.user, obra, varios_lotes.cambios(posiciones, pedido), parcial=True
            )
            # Lo guardado en un solo mensaje y un aviso por partida con lo que no se pudo; si
            # nada cambió y nada falló, que ya estaba así.
            resumen = varios_lotes.resumen(posiciones, pedido, guardado)
            if resumen.guardado:
                messages.success(request, resumen.guardado)
            elif not resumen.avisos:
                messages.info(request, "Ya estaba así en esos lotes: no cambió nada.")
            for aviso in resumen.avisos:
                messages.warning(request, aviso)
            consulta = "&".join(
                c for c in (filtros.filtrado, urlencode(varios_lotes.vuelta(pedido))) if c
            )
            return redirect(f"{reverse('programa:en_masa', args=[elegido.pk])}?{consulta}")
    contexto = {
        "obra": obra,
        "presupuesto": elegido,
        "posiciones": posiciones,
        "partidas": varios_lotes.grupos(elegido, posiciones, pedido.pasos),
        "lotes": lotes,
        "grupos_de_lotes": filtros.grupos(lotes, lote=lambda lote: lote),
        "marcados": pedido.marcados,
        "semanas": semanas.editables(obra),
        "semana_elegida": pedido.semana,
        "pasos": reglas.PASOS,
        "aviso_del_saldo": reglas.aviso_del_saldo(reglas.avance_conocido(obra)),
        "error": pedido.error,
        **filtros.contexto,
        # El «Agrupar por» vuelve a mandar los lotes y la semana de la dirección. Lo elegido sin
        # guardar, y lo mandado que volvió con un error, lo vuelve a poner el navegador al recargar
        # (`static/js/recargar-al-elegir.js`; la captura con el error lleva data-trae-lo-mandado).
        "conservar": varios_lotes.vuelta(vuelta),
    }
    return render(request, "programa/en_masa.html", contexto)


def _cambios(request, la_hoja: hoja.Hoja) -> list[Cambio]:
    """Lo que se mandó de cada celda (`paso-<partida>-<semana>`): vacío borra la actividad. Las
    celdas que no se mandaron se quedan como están; las de solo lectura y la semana en curso las
    rechaza `reglas` si cambian."""
    cambios = []
    for campo, valor in request.POST.items():
        if not campo.startswith("paso-"):
            continue
        pk, semana = _partida_y_semana(campo)
        fila = la_hoja.fila(pk) if pk is not None else None
        paso = enviados.entero(valor)  # vacío: None, sin actividad
        if semana is None or (valor and paso is None):
            raise ProgramaRechazado(["Elige el paso de cada semana: 25, 50, 75 o 100 %."])
        if fila is None:
            raise ProgramaRechazado(["Esa partida no es de esta hoja."])
        cambios.append(Cambio(fila.partida, la_hoja.lote, semana, paso))
    return cambios


def _partida_y_semana(campo: str) -> tuple[int | None, datetime.date | None]:
    """Las de una celda, del nombre de su campo (`paso-…` o `tenia-<partida>-<semana>`)."""
    _, _, celda = campo.partition("-")
    partida, _, inicio = celda.partition("-")
    return enviados.entero(partida), enviados.fecha(inicio)


def _mostrado(request, la_hoja: hoja.Hoja) -> dict[tuple, dict[datetime.date, int | None]]:
    """Lo que mostraba al abrir cada semana de cada partida (`tenia-<partida>-<semana>`), como lo
    pide `actividades.guardar`: vacío es sin actividad. Lo que no se lee no está: es como si no
    hubiera llegado."""
    lote_pk = la_hoja.lote.pk if la_hoja.lote else None
    mostrado: dict[tuple, dict[datetime.date, int | None]] = defaultdict(dict)
    for campo, valor in request.POST.items():
        if not campo.startswith("tenia-"):
            continue
        pk, semana = _partida_y_semana(campo)
        paso = enviados.entero(valor)
        if pk is not None and semana is not None and (not valor or paso in reglas.PASOS):
            mostrado[(pk, lote_pk)][semana] = paso
    return mostrado


def _como_se_mando(request, la_hoja: hoja.Hoja, mostrado: dict, juicios: dict) -> None:
    """Deja en la hoja lo que se mandó, para volver a pintarla. `juicios`: los del guardado, con
    `la_hoja` leída después de él; vacío si un error propio no dejó guardar nada.

    - La que se guardó, o ya decía lo mismo, se queda como está ahora.
    - La que otra persona cambió dice lo de ahora, que pasa a ser lo mostrado; vuelve con lo de
      ahora en las semanas que la persona no cambió y con lo suyo en las que sí.
    - Las demás vuelven con lo que se mandó y con lo mostrado tal como llegó: lo que no se tocó
      sigue sin tocarse al reenviar."""
    lote_pk = la_hoja.lote.pk if la_hoja.lote else None
    for fila in la_hoja.filas + la_hoja.otras:
        par = (fila.partida.pk, lote_pk)
        juicio, visto = juicios.get(par), mostrado.get(par, {})
        if juicio in (Juicio.SE_GUARDA, Juicio.YA_LO_DICE):
            continue
        if juicio is Juicio.OTRO_LO_CAMBIO:
            _con_lo_de_ahora(request.POST, fila, visto)
        else:
            _como_llego(request.POST, fila, visto)


def _con_lo_de_ahora(post, fila: hoja.Fila, visto: dict) -> None:
    """La partida que otra persona cambió: cada semana dice lo de ahora, y la que se edita vuelve
    con lo que se mandó si no es lo que mostraba (`visto`)."""
    for celda in fila.siguientes:
        celda.ahora = "ahora sin actividad" if celda.paso is None else f"ahora dice {celda.paso} %"
        if celda.editable and celda.campo in post:
            paso = enviados.entero(post[celda.campo])
            if paso != visto.get(celda.semana.inicio, NO_SE_SABE):
                celda.paso = paso


def _como_llego(post, fila: hoja.Fila, visto: dict) -> None:
    """La partida que no se tocó, o que un error propio dejó sin guardar: cada semana que vino en el
    envío vuelve con el paso que se mandó, o con el que mostraba (`visto`) si no llegó ninguno, y
    con lo mostrado tal como llegó. La que no vino se queda como está ahora."""
    for celda in fila.siguientes:
        llego, semana = celda.campo in post, celda.semana.inicio
        if not llego and semana not in visto:
            continue
        celda.tenia = post.get(celda.campo_de_lo_mostrado)
        if celda.editable:
            celda.paso = enviados.entero(post[celda.campo]) if llego else visto[semana]


def _avisar(request, guardado: actividades.Guardado) -> None:
    n, borradas = len(guardado.guardadas), guardado.borradas
    if guardado.cambiaron:
        messages.warning(request, aviso_de_cambios(len(guardado.cambiaron), "partida"))
        if not n and not borradas:
            return
    if not n and not borradas:
        messages.info(request, "El programa ya estaba así: no cambió nada.")
        return
    partes = []
    if n:
        partes.append("1 actividad programada" if n == 1 else f"{n} actividades programadas")
    if borradas:
        partes.append("1 quitada" if borradas == 1 else f"{borradas} quitadas")
    messages.success(request, f"Programa guardado: {' y '.join(partes)}.")
