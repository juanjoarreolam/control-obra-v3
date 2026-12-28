"""Pantallas del saldo inicial de avance.

Lo abren, capturan y cierran quienes completan la ficha de los lotes (`EDITAR_LOTES`: control de
obra); lo consultan quienes consultan el avance. Ninguna muestra importes (ADR 0004).

    saldo                  -> el saldo de la obra: qué lotes faltan (por etapa o por manzana,
                              «Agrupar por»), qué está pendiente, y cerrarlo
    abrir_saldo            -> abre el saldo (o lleva al que se captura)
    cerrar_saldo           -> lo cierra: sus pasos quedan como capturas a la fecha de corte
    saldo_del_lote         -> un lote, en el orden del presupuesto, con sus dos atajos; cada
                              partida con los atajos y «Otra», para un % entero libre, y si
                              tiene medida del avance, la cantidad hecha contra ella. Manda lo
                              que mostraba cada una: si otra persona cambió una mientras tanto,
                              esa no se guarda y la pantalla vuelve sin redirigir
    saldo_del_presupuesto  -> lo mismo en un presupuesto sin lotes
"""

from dataclasses import dataclass, replace

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from almacen.cifras import exacta
from avance import reglas, saldo_inicial
from avance.acceso import SALDO_INICIAL
from avance.models import PasoDelSaldoInicial
from cuentas import doble_envio, enviados
from cuentas.fechas import fecha
from cuentas.listas import en_lista
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, aviso_de_cambios
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente
from presupuesto.agrupar import agrupar
from presupuesto.models import Lote, Presupuesto

LOTES_QUE_SE_NOMBRAN = 6  # con más, los primeros 5 y cuántos faltan


def saldo(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = SALDO_INICIAL.exigir(request.user, obra)
    el_saldo = saldo_inicial.de(obra)
    panorama = saldo_inicial.panorama(obra) if el_saldo else saldo_inicial.Panorama([], [])
    ubicaciones = panorama.ubicaciones
    con_partidas = [u for u in ubicaciones if u.partidas]
    abierto = el_saldo is not None and el_saldo.abierto
    # Lo que no deja cerrar, la misma pregunta que el cierre: las pendientes de cada presupuesto,
    # también la que quedó fuera de los lotes; se resuelven en sus partidas. Cerrado, ya no hay
    # qué impedir.
    no_dejan_cerrar = panorama.pendientes if abierto else []
    filtro = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    faltan = [u for u in ubicaciones if u.falta]
    contexto = {
        **filtro.contexto,
        "obra": obra,
        "saldo": el_saldo,
        "edita": edita and abierto,
        "ubicaciones": ubicaciones,
        "secciones": _secciones(ubicaciones, filtro),
        "agrupar": filtro.agrupar if any(u.lote for u in ubicaciones) else "",
        "faltan": len(faltan),
        # Lo que queda en 0 al cerrar, por nombre, para confirmarlo; y si de alguno, solo una parte.
        "lo_que_queda_en_0": lo_que_queda_en_0(faltan),
        "en_parte": any(u.en_parte for u in faltan),
        "con_partidas": len(con_partidas),
        "de_lotes": all(u.lote for u in ubicaciones),
        "no_dejan_cerrar": no_dejan_cerrar,
        "total_de_pendientes": sum(len(suyas.partidas) for suyas in no_dejan_cerrar),
        "por_que_aun_no_se_cierra": saldo_inicial.por_que_aun_no_se_cierra(obra)
        if abierto
        else None,
    }
    return render(request, "avance/saldo.html", contexto)


def lo_que_queda_en_0(faltan: list[saldo_inicial.Ubicacion]) -> str:
    """Los lotes (o los presupuestos sin lotes) por guardar, por nombre: «Lote 04, Lote 05 y Lote
    06»; con más de `LOTES_QUE_SE_NOMBRAN`, los primeros y cuántos más. Del que se guardó en parte,
    «lo que falta de Lote 04»."""
    nombres = [u.lote.nombre if u.lote else u.presupuesto.nombre for u in faltan]
    nombres = [
        f"lo que falta de {nombre}" if u.en_parte else nombre
        for u, nombre in zip(faltan, nombres, strict=True)
    ]
    if len(nombres) > LOTES_QUE_SE_NOMBRAN:
        primeros = nombres[: LOTES_QUE_SE_NOMBRAN - 1]
        nombres = [*primeros, f"{len(nombres) - len(primeros)} más"]
    return en_lista(nombres)


def _secciones(ubicaciones, filtro: ficha_del_lote.FiltroDeLotes) -> list[tuple]:
    """Cada presupuesto con sus ubicaciones y, si tiene lotes, sus lotes agrupados según
    «Agrupar por» (`presupuesto.agrupar.Grupo`; None con «ninguno» o sin lotes)."""
    return [
        (
            del_presupuesto.clave,
            del_presupuesto.filas,
            filtro.grupos(del_presupuesto.filas)
            if del_presupuesto.clave.nivel_de_lotificacion is not None
            else None,
        )
        for del_presupuesto in agrupar(ubicaciones, lambda u: u.presupuesto)
    ]


@require_POST
def abrir_saldo(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    SALDO_INICIAL.exigir(request.user, obra, envia=True)
    try:
        saldo_inicial.abrir(request.user, obra)
    except saldo_inicial.SaldoRechazado as rechazo:
        el_saldo = saldo_inicial.de(obra)
        if el_saldo is not None and el_saldo.abierto:
            return redirect("avance:saldo", obra.pk)
        messages.error(request, str(rechazo))
        return redirect("avance:obra", obra.pk)
    messages.success(
        request, "Saldo inicial de avance abierto: nadie captura avance hasta cerrarlo."
    )
    return redirect("avance:saldo", obra.pk)


@require_POST
def cerrar_saldo(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    SALDO_INICIAL.exigir(request.user, obra, envia=True)
    try:
        cierre = saldo_inicial.cerrar(request.user, obra)
    except saldo_inicial.SaldoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        n = len(cierre.capturas)
        cuantas = "1 captura" if n == 1 else f"{n} capturas"
        messages.success(
            request, f"Saldo inicial cerrado: {cuantas} al {fecha(obra.fecha_de_corte)}."
        )
        if cierre.omitidas == 1:
            messages.warning(
                request,
                "1 partida guardada se omitió: una versión nueva del presupuesto la retiró o la "
                "movió de lote. Su avance se captura donde está hoy.",
            )
        elif cierre.omitidas:
            messages.warning(
                request,
                f"{cierre.omitidas} partidas guardadas se omitieron: una versión nueva del "
                "presupuesto las retiró o las movió de lote. Su avance se captura donde están hoy.",
            )
    return redirect("avance:saldo", obra.pk)


def saldo_del_lote(request, pk, lote_pk):
    presupuesto = get_object_or_404(Presupuesto.objects.filter(vigente__isnull=False), pk=pk)
    lote = next((lote for lote in vigente.lotes(presupuesto) if lote.pk == lote_pk), None)
    if lote is None:
        raise Http404
    return _captura(request, presupuesto, lote)


def saldo_del_presupuesto(request, pk):
    presupuesto = get_object_or_404(
        Presupuesto.objects.filter(vigente__isnull=False, nivel_de_lotificacion__isnull=True),
        pk=pk,
    )
    return _captura(request, presupuesto, None)


def _captura(request, presupuesto: Presupuesto, lote: Lote | None):
    obra = presupuesto.obra
    edita = SALDO_INICIAL.exigir(request.user, obra, envia=request.method == "POST")
    el_saldo = saldo_inicial.de(obra)
    if el_saldo is None:
        raise Http404
    filas = saldo_inicial.filas(presupuesto, lote)
    anterior, siguiente = saldo_inicial.vecinos(presupuesto, lote) if lote else (None, None)
    if anterior and not saldo_inicial.hay_guardado(presupuesto, anterior):
        anterior = None  # no hay qué copiar: el atajo no se ofrece
    aqui = (
        reverse("avance:saldo_del_lote", args=[presupuesto.pk, lote.pk])
        if lote
        else reverse("avance:saldo_del_presupuesto", args=[presupuesto.pk])
    )
    error, resultado = "", None
    if request.method == "POST":
        try:
            if request.POST.get("copiar") and lote and anterior is None:
                # La pantalla de hoy no ofrece copiar (el primer lote, o el anterior sin nada
                # guardado): lo que llegó no salió de ella.
                raise saldo_inicial.SaldoRechazado(doble_envio.CADUCO)
            valores, del_atajo = _valores_enviados(request, presupuesto, lote, filas)
            resultado = saldo_inicial.guardar(
                presupuesto, lote, valores, _lo_mostrado(request, filas), del_atajo
            )
        except saldo_inicial.SaldoRechazado as rechazo:
            error = str(rechazo)
        else:
            if resultado.cambiaron:
                messages.warning(request, aviso_de_cambios(len(resultado.cambiaron), "partida"))
            if resultado.guardo or not resultado.cambiaron:
                nombre = lote.nombre if lote else presupuesto.nombre
                messages.success(request, f"Guardado: {nombre}.")
            if not resultado.cambiaron:
                if request.POST.get("siguiente") and siguiente:
                    return redirect("avance:saldo_del_lote", presupuesto.pk, siguiente.pk)
                hasta = enviados.entero(request.POST.get("hasta"))
                return redirect(aqui + (f"#partida-{hasta}" if hasta is not None else ""))
            filas = saldo_inicial.filas(presupuesto, lote)  # con lo que quedó guardado
    contexto = {
        "obra": obra,
        "presupuesto": presupuesto,
        "lote": lote,
        "saldo": el_saldo,
        "captura": edita and el_saldo.abierto,
        "renglones": _renglones(request, filas, error=bool(error), resultado=resultado),
        "pasos": reglas.ATAJOS,
        "otra": reglas.OTRA,
        "anterior": anterior,
        "siguiente": siguiente,
        "error": error,
    }
    return render(request, "avance/saldo_lote.html", contexto)


def _valores_enviados(request, presupuesto, lote, filas) -> tuple[dict, set[int]]:
    """Lo que se mandó de cada partida que entra en el saldo (`reglas.valor_elegido`: un %, una
    cantidad o None, sin cambio), con el atajo aplicado: «todo al 100 hasta esta partida»
    (`hasta`: la cantidad igual al total donde hay medida, 100 % donde no) o «copiar del lote
    anterior» (`copiar`: el % de cada una de las que allá están guardadas); y los pk de las que
    llenó el atajo.
    `SaldoRechazado` con su porqué si un valor no se lee: no se guarda nada."""
    entran = [fila for fila in filas if not fila.pendiente]
    try:
        valores = {fila.partida.pk: _valor(request, fila) for fila in entran}
    except reglas.ValorInvalido as rechazo:
        raise saldo_inicial.SaldoRechazado(str(rechazo)) from None
    atajo = {}
    if hasta := request.POST.get("hasta", "").strip():
        pks = [fila.partida.pk for fila in entran]
        if (pk := enviados.entero(hasta)) not in pks:
            raise saldo_inicial.SaldoRechazado("Esa partida no es de este lote.")
        atajo |= {
            fila.partida.pk: reglas.Cantidad(fila.medida.total) if fila.medida else 100
            for fila in entran[: pks.index(pk) + 1]
        }
    if request.POST.get("copiar") and lote is not None:
        copiados = saldo_inicial.del_lote_anterior(presupuesto, lote)
        atajo |= {pk: paso for pk, paso in copiados.items() if pk in valores}
    return valores | atajo, set(atajo)


_HECHA = PasoDelSaldoInicial._meta.get_field("medida_cantidad")  # la columna de la cantidad hecha


@dataclass(frozen=True)
class _Renglon:
    """Una fila del lote con lo que trae su control del valor (`avance/_valor_de_avance.html`):
    lo elegido (el atajo, `reglas.OTRA` o vacío), lo escrito en «Otra» y la cantidad escrita."""

    fila: saldo_inicial.PartidaEnElSaldo
    elegido: str = ""
    escrito: str = ""
    cantidad: str = ""
    # Lo que la persona vio: el % y la cantidad hecha («45:18»; «45:» sin cantidad). Viaja en un
    # campo oculto, también en los que se pintan vacíos.
    tenia: str = ""
    cambio: bool = False  # otra persona la cambió mientras se capturaba: no se guardó

    @classmethod
    def de_ahora(cls, fila) -> "_Renglon":
        """Con lo guardado. La partida sin medida trae su %: un atajo si lo es y, si no, «Otra» con
        su %. La que tiene medida, y lo guardado en cantidad, van sin nada: vacío es sin cambio (lo
        guardado se lee en el renglón), así que reenviar el lote sin tocarlo no recalcula la
        cantidad con el total de hoy, y sin JavaScript, donde una opción marcada no se desmarca,
        escribir la cantidad no choca con un % (`reglas.valor_elegido`)."""
        paso, cantidad = saldo_inicial.lo_que_dice(fila.guardado)
        tenia = f"{paso}:{'' if cantidad is None else exacta(cantidad)}"
        if fila.medida or fila.en_cantidad:
            return cls(fila, tenia=tenia)
        if paso in reglas.ATAJOS:
            return cls(fila, elegido=str(paso), tenia=tenia)
        return cls(fila, elegido=reglas.OTRA, escrito=str(paso), tenia=tenia)

    @classmethod
    def mandado(cls, post, fila) -> "_Renglon":
        """Lo que se mandó en el control de la fila, `paso-<pk>`, `otro-<pk>` y `cantidad-<pk>`, y
        lo que mostraba, `tenia-<pk>`: el único lugar que lee esos nombres."""
        pk = fila.partida.pk
        return cls(
            fila,
            post.get(f"paso-{pk}", ""),
            post.get(f"otro-{pk}", ""),
            post.get(f"cantidad-{pk}", ""),
            post.get(f"tenia-{pk}", ""),
        )

    @property
    def valor(self):
        """La cantidad, el atajo o «Otra» (`reglas.valor_elegido`)."""
        return reglas.valor_elegido(self.elegido, self.escrito, self.cantidad)

    @property
    def mostrado(self):
        """Lo que la persona vio, como `saldo_inicial.lo_que_dice`; `NO_SE_SABE` si no llegó (una
        pantalla abierta antes de que se mandara) o no se lee."""
        visto, separa, hecha = self.tenia.partition(":")
        paso = enviados.entero(visto)
        cantidad = enviados.decimal(hecha, _HECHA) if hecha else None
        if not (separa and reglas.es_porcentaje(paso)) or (hecha and cantidad is None):
            return NO_SE_SABE
        return paso, cantidad

    @property
    def id_del_aviso(self) -> str:
        """El del aviso de que otra persona la cambió, que describe a cada campo de su control;
        vacío si no lo lleva."""
        return f"cambio-{self.fila.partida.pk}" if self.cambio else ""

    @property
    def tocado(self) -> bool:
        """¿Lo escribió o lo eligió la persona? No, si va vacío o trae el % que mostraba."""
        return self.valor is not None and (self.valor, None) != self.mostrado


def _valor(request, fila):
    """El valor mandado de la fila (`_Renglon.valor`)."""
    return _Renglon.mandado(request.POST, fila).valor


def _lo_mostrado(request, filas) -> dict:
    """Lo que mostraba cada partida al abrir la pantalla, de las que lo mandan."""
    mostrado = {fila.partida.pk: _Renglon.mandado(request.POST, fila).mostrado for fila in filas}
    return {pk: visto for pk, visto in mostrado.items() if visto is not NO_SE_SABE}


def _renglones(
    request, filas, *, error: bool, resultado: saldo_inicial.Resultado | None
) -> list[_Renglon]:
    """Cada fila con lo que pinta su control: al entrar, lo guardado (`_Renglon.de_ahora`). Si el
    envío vuelve con un error, lo que se mandó, para corregirlo sin escribirlo otra vez; y lo que
    mostraba sigue siendo lo del principio. Si vuelve porque otra persona cambió alguna, según lo
    que pasó con cada una (`_tras_guardar`)."""
    if error:
        return [_Renglon.mandado(request.POST, fila) for fila in filas]
    if resultado:
        return [
            _tras_guardar(request.POST, fila, resultado.juicios.get(fila.partida.pk))
            for fila in filas
        ]
    return [_Renglon.de_ahora(fila) for fila in filas]


def _tras_guardar(post, fila, juicio: Juicio | None) -> _Renglon:
    """La que no se tocó vuelve como llegó, y sigue sin tocar. Las demás, con lo de ahora; pero la
    que otra persona cambió conserva lo que la persona escribió (no lo que le puso un atajo), y si
    se reenvía gana eso."""
    mandado, de_ahora = _Renglon.mandado(post, fila), _Renglon.de_ahora(fila)
    if juicio is Juicio.SIN_TOCAR:
        return mandado
    if juicio is Juicio.OTRO_LO_CAMBIO:
        vuelve = mandado if mandado.tocado else de_ahora
        return replace(vuelve, tenia=de_ahora.tenia, cambio=True)
    return de_ahora
