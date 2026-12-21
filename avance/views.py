"""Pantallas del avance, pensadas para el celular del residente.

Las abre y las edita la familia «Avance» (`avance.acceso.AVANCE`): consultan quienes consultan
los presupuestos o capturan avance; capturan solo los segundos. Todas muestran el % físico
ponderado por el importe de Opus (`avance.porcentajes`). Los importes, solo la obra y el
presupuesto, a quien ve costos y, sin la bolsa, sin lo que va en porcentaje; la hoja de captura,
solo en el encabezado de cada grupo, con la misma regla; la partida y las posiciones no los
muestran a nadie (ADR 0004).

    obra        -> arriba, la cifra de vivienda y aparte la de urbanización (ADR 0024); los
                   presupuestos vigentes de la obra con su %, filtrados por etapa y manzana (con
                   un filtro puesto, solo los que tienen lotes y su cifra), y el % de sus lotes
                   por etapa o por manzana («Agrupar por»)
    presupuesto -> sus lotes con su %, con los mismos filtros y agrupados igual, cada grupo con
                   su % (o, sin lotes, su hoja de avance)
    lote        -> la hoja del lote: la rejilla de captura (`avance.rejilla`), por etiqueta con
                   su %; en «Hoy» de cada renglón, lo que cambió (cantidad contra su medida o
                   %), y un solo envío que registra solo lo que cambia, con fotos que quedan en
                   cada una
    partida     -> una partida en un lote: captura con fotos (un atajo u «Otra», un % entero
                   escrito o, si tiene medida del avance, la cantidad hecha contra ella) y su
                   historial, con la cantidad de cada captura que la trae
    subida      -> la URL firmada para subir una foto de avance de la obra (la hoja y la partida)
    posiciones  -> cada partida en todos los lotes con su %, solo de consulta
    posicion    -> una partida en todos los lotes, solo de consulta, agrupados como en el
                   presupuesto y cada grupo con su %; la que una versión dejó sin lote, en su
                   propio grupo, sin %

Subir el avance pide de una a cinco fotos; bajarlo, motivo (`avance.capturas.capturar`).

Lo que no es de un contratista se captura con el maistro mayor que hizo el trabajo (#233): uno
para toda la hoja, de los activos de la obra, con el de la última captura con maistro en el lote
propuesto. Si todo lo que se captura en la pantalla es de un contratista, el selector no sale.

Mientras el saldo inicial de avance de la obra está abierto, nadie captura y las pantallas lo
dicen; el saldo tiene sus propias pantallas (`avance.views_saldo`).
"""

from dataclasses import dataclass, field

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from avance import acceso, capturas, hoja, pantallas, porcentajes, reglas, rejilla, saldo_inicial
from avance.porcentajes import Montos
from avance.porciento import porciento
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras import maistros
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente
from presupuesto.agrupar import por_etiqueta
from presupuesto.models import Lote, PartidaDeControl, Presupuesto


def obra(request, obra_pk):
    elegida = get_object_or_404(Obra, pk=obra_pk)
    acceso.AVANCE.exigir(request.user, elegida)
    saldo = saldo_inicial.de(elegida)
    filtros = _Filtros(request, elegida)
    de_la_obra = porcentajes.de_la_obra(
        elegida, **filtros.elegidos, montos=_montos(request.user, elegida)
    )
    contexto = {
        "obra": elegida,
        "de_la_obra": de_la_obra,
        # Los lotes de todos sus presupuestos, por etapa o por manzana.
        "grupos": filtros.por_grupo([f for p in de_la_obra.presupuestos for f in p.lotes]),
        **filtros.contexto,
        "saldo": saldo,
        "abre_saldo": acceso.SALDO_INICIAL.edita(request.user, elegida)
        and saldo_inicial.se_puede_abrir(elegida),
    }
    return render(request, "avance/obra.html", contexto)


def presupuesto(request, pk):
    elegido = get_object_or_404(Presupuesto.objects.filter(vigente__isnull=False), pk=pk)
    if elegido.nivel_de_lotificacion is None:
        return _hoja(request, elegido, None)
    acceso.AVANCE.exigir(request.user, elegido.obra)
    filtros = _Filtros(request, elegido.obra)
    del_presupuesto = porcentajes.del_presupuesto(
        elegido, **filtros.elegidos, montos=_montos(request.user, elegido.obra)
    )
    contexto = {
        "obra": elegido.obra,
        "presupuesto": elegido,
        "del_presupuesto": del_presupuesto,
        "grupos": filtros.por_grupo(del_presupuesto.lotes),
        "retirados": [lote for lote in vigente.lotes_retirados(elegido) if hoja.con_avance(lote)],
        **filtros.contexto,
    }
    return render(request, "avance/presupuesto.html", contexto)


def lote(request, pk, lote_pk):
    elegido = get_object_or_404(Presupuesto, pk=pk)
    return _hoja(request, elegido, _lote_del_presupuesto(elegido, lote_pk))


def _hoja(request, presupuesto: Presupuesto, lote: Lote | None):
    captura = acceso.AVANCE.exigir(request.user, presupuesto.obra, envia=request.method == "POST")
    la_hoja = hoja.de(presupuesto, lote)
    vuelta = _Vuelta()
    if request.method == "POST":
        aqui = (
            reverse("avance:lote", args=[presupuesto.pk, lote.pk])
            if lote
            else reverse("avance:presupuesto", args=[presupuesto.pk])
        )
        vuelta = _registrar_la_hoja(request, la_hoja)
        if vuelta is None:
            return redirect(aqui)
        if vuelta.cambiaron:
            la_hoja = hoja.de(presupuesto, lote)  # con lo que se registró y lo que cambió
    saldo_abierto = saldo_inicial.abierto(presupuesto.obra)
    de_la_hoja = porcentajes.de_la_hoja(la_hoja, montos=_montos(request.user, presupuesto.obra))
    contexto = {
        "obra": presupuesto.obra,
        "presupuesto": presupuesto,
        "hoja": la_hoja,
        "de_la_hoja": de_la_hoja,
        "rejilla": rejilla.de(la_hoja, de_la_hoja, vuelta.envio, vuelta.cambiaron),
        "saldo_abierto": saldo_abierto,
        "captura": captura and bool(la_hoja.capturables) and not saldo_abierto,
        "error": vuelta.error,
        "motivo": vuelta.motivo,
        "comentario": vuelta.comentario,
        "fotos": vuelta.fotos,
        "maximo_de_fotos": capturas.FOTOS,
        "pasos": reglas.ATAJOS,
        **_selector_de_maistro(
            presupuesto.obra,
            [(fila.partida, fila.lote) for fila in la_hoja.capturables],
            lote or presupuesto,
            elegido=vuelta.maistro,
        ),
    }
    return render(request, "avance/hoja.html", contexto)


def partida(request, pk):
    """La partida en un lote (`?lote=`; si no, el de hoy): su paso, la captura con fotos si se
    puede y su historial. Si tiene medida del avance (`vigente.medidas`), se captura en cantidad
    contra ella o en %; la medida con que se registra la pone la captura, no el formulario."""
    elegida = get_object_or_404(_partidas(), pk=pk)
    obra = elegida.presupuesto.obra
    captura = acceso.AVANCE.exigir(request.user, obra, envia=request.method == "POST")
    lote = _lote(request, elegida)
    fila = hoja.de(elegida.presupuesto, lote).fila(elegida)
    if fila is None:
        raise Http404
    aqui = reverse("avance:partida", args=[elegida.pk])
    if lote and lote.pk != elegida.lote_id:
        aqui += f"?lote={lote.pk}"
    saldo_abierto = saldo_inicial.abierto(obra)
    se_captura = captura and fila.capturable and not saldo_abierto
    par = vigente.par_de_pk((elegida, lote))
    medida = vigente.medidas([par])[par] if se_captura else None
    error, fotos = "", []
    eleccion, otro = request.POST.get("paso", ""), request.POST.get("otro", "")
    cantidad = request.POST.get("cantidad", "")
    if request.method == "POST":
        fichas = [f for f in request.POST.getlist("foto") if f]
        try:
            valor = reglas.valor_elegido(eleccion, otro, cantidad)
            if valor is None:
                raise capturas.CapturaRechazada(
                    "Escribe la cantidad o elige el %." if medida else "Elige el %."
                )
            creadas = capturas.capturar_valores(
                request.user,
                obra,
                {(elegida, lote): valor},
                motivo=enviados.texto(request.POST.get("motivo")),
                comentario=enviados.texto(request.POST.get("comentario")),
                fotos=fichas,
                maistro=maistros.del_formulario(obra, request.POST.get("maistro")),
            )
        except reglas.ValorInvalido as rechazo:
            error = str(rechazo)
        except capturas.SinAlmacenamiento as rechazo:
            error, fichas = str(rechazo), []  # no se le vuelve a preguntar por las fotos
        except capturas.CapturaRechazada as rechazo:
            error = str(rechazo)
        else:
            _avisar_de_la_partida(request, creadas, valor, elegida, par)
            return redirect(aqui)
        fotos = pantallas.fotos_subidas(obra, fichas)
    contexto = {
        "obra": obra,
        "partida": elegida,
        "fila": fila,
        "saldo_abierto": saldo_abierto,
        "captura": se_captura,
        "medida": medida,
        "cantidad": cantidad,
        "pasos": reglas.ATAJOS,
        "otra": reglas.OTRA,
        "error": error,
        "paso_elegido": eleccion,
        "otro": otro,
        "motivo": enviados.texto(request.POST.get("motivo")),
        "comentario": enviados.texto(request.POST.get("comentario")),
        "fotos": fotos,
        "maximo_de_fotos": capturas.FOTOS,
        "historial": pantallas.con_fotos(capturas.historial(elegida, lote)),
        "otros_lotes": lote is not None and vigente.posicion(elegida) is not None,
        **_selector_de_maistro(
            obra,
            [(elegida, lote)],
            lote or elegida.presupuesto,
            elegido=request.POST.get("maistro") if request.method == "POST" else None,
        ),
    }
    return render(request, "avance/partida.html", contexto)


@require_POST
def subida(request, obra_pk):
    """La URL firmada para subir una foto de una captura de avance de la obra, desde la hoja o
    desde la partida (`avance.pantallas.subida`)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.AVANCE.exigir(request.user, obra, envia=True)
    return pantallas.subida(request, obra)


def posiciones(request, pk):
    """Cada partida en todos los lotes («Losa N1 en todos los edificios») con su %, agrupadas
    por etiqueta de ubicación como la hoja. Solo de consulta y sin importes."""
    elegido = get_object_or_404(Presupuesto.objects.filter(vigente__isnull=False), pk=pk)
    acceso.AVANCE.exigir(request.user, elegido.obra)
    grupos = por_etiqueta(
        porcentajes.por_posicion(elegido), elegido, etiqueta=lambda fila: fila[0].etiqueta
    )
    contexto = {"obra": elegido.obra, "presupuesto": elegido, "grupos": grupos}
    return render(request, "avance/posiciones.html", contexto)


def posicion(request, pk):
    """La partida en todos los lotes («Losa N1 en todos los edificios»), solo de consulta."""
    elegida = get_object_or_404(_partidas(), pk=pk)
    acceso.AVANCE.exigir(request.user, elegida.presupuesto.obra)
    la_posicion = vigente.posicion(elegida)
    if la_posicion is None:
        raise Http404
    obra = elegida.presupuesto.obra
    # Los lotes con su ficha, para agruparlos y decir su manzana y su etapa.
    lotes = {lote.pk: lote for lote in vigente.lotes(la_posicion.presupuesto)}
    de_la_posicion = porcentajes.de_la_posicion(la_posicion)
    filas = [
        _EnUnLote(lotes.get(f.partida.lote_id), f.partida, f.paso, f.avance)
        for f in de_la_posicion.filas
    ]
    filtros = _Filtros(request, obra)
    con_lotes = la_posicion.presupuesto.nivel_de_lotificacion is not None
    contexto = {
        "obra": obra,
        "posicion": la_posicion,
        "avance": de_la_posicion.avance,
        "filas": filas,
        # La que una versión dejó fuera de los lotes es una fila, pero no un lote.
        "cuantos_lotes": sum(1 for fila in filas if fila.lote) if con_lotes else len(filas),
        "con_lotes": con_lotes,
        "grupos": filtros.por_grupo(filas) if con_lotes else None,
        **filtros.contexto,
    }
    return render(request, "avance/posicion.html", contexto)


@dataclass(frozen=True)
class _EnUnLote:
    """Una fila de la partida en todos los lotes: el lote (con su ficha; None sin lotes o si una
    versión la dejó fuera de ellos)."""

    lote: Lote | None
    partida: PartidaDeControl
    paso: int
    avance: porcentajes.Avance


def _partidas():
    return PartidaDeControl.objects.select_related(*vigente.para_nombrar(partida=""))


def _lote(request, partida: PartidaDeControl) -> Lote | None:
    """El lote de `?lote=` (vigente o retirado, del presupuesto de la partida) o el de hoy."""
    pedido = request.GET.get("lote", "")
    if not pedido:
        return partida.lote
    if (pk := enviados.entero(pedido)) is None:
        raise Http404
    return _lote_del_presupuesto(partida.presupuesto, pk)


def _lote_del_presupuesto(presupuesto: Presupuesto, pk: int) -> Lote:
    """Un lote del presupuesto, vigente o retirado (404 si no es suyo)."""
    for lote in [*vigente.lotes(presupuesto), *vigente.lotes_retirados(presupuesto)]:
        if lote.pk == pk:
            return lote
    raise Http404


@dataclass(frozen=True)
class _Vuelta:
    """Con qué vuelve a pintarse la hoja tras un envío que no termina en su misma hoja limpia: el
    rechazo (`error`) con todo lo que se mandó, o los renglones que cambiaron mientras se
    capturaba (pk de sus partidas), con lo escrito en ellos."""

    error: str = ""
    envio: rejilla.Envio | None = None
    cambiaron: frozenset[int] = frozenset()
    motivo: str = ""
    comentario: str = ""
    fotos: list = field(default_factory=list)
    maistro: str | None = None  # el que se mandó; None al entrar


def _registrar_la_hoja(request, la_hoja: hoja.Hoja) -> _Vuelta | None:
    """Registra lo escrito en la hoja (`capturas.registrar`): cada renglón con su valor, en
    cantidad o en %, y el % que tenía al abrir. Vacío no cambia nada. Si se registra todo lo que
    traía, o no traía nada, deja el aviso y devuelve None: la hoja vuelve a sí misma, limpia. Si
    no, devuelve la `_Vuelta` para volver a pintar la hoja: con
    el rechazo y todo lo mandado (lo escrito en cada «Hoy», el motivo, el comentario, las fotos y
    el maistro; sin las fotos si el almacenamiento no respondió), o, si algo cambió mientras se
    capturaba, con el aviso de lo registrado y lo escrito solo en lo que cambió. Un renglón que no
    se captura (un envío armado a mano) lo rechaza la captura con su porqué."""
    obra = la_hoja.presupuesto.obra
    envio = rejilla.leer(request.POST)
    motivo, comentario = (
        enviados.texto(request.POST.get("motivo")),
        enviados.texto(request.POST.get("comentario")),
    )
    maistro = request.POST.get("maistro")
    fichas = [f for f in request.POST.getlist("foto") if f]
    try:
        valores, vistos = envio.para_capturar(la_hoja)
        if not valores:
            messages.info(request, "No escribiste ningún avance: no se registró nada.")
            return None
        registro = capturas.registrar(
            request.user,
            obra,
            valores,
            vistos=vistos,
            motivo=motivo,
            comentario=comentario,
            fotos=fichas,
            maistro=maistros.del_formulario(obra, maistro),
        )
    except rejilla.EnvioRechazado as rechazo:
        error = str(rechazo)
    except capturas.SinAlmacenamiento as rechazo:
        error, fichas = str(rechazo), []  # no se le vuelve a preguntar por las fotos
    except capturas.CapturaRechazada as rechazo:
        error = str(rechazo)
    else:
        _avisar_del_registro(request, registro)
        if not registro.cambiaron:
            return None
        cambiaron = frozenset(partida for partida, _ in registro.cambiaron)
        return _Vuelta(envio=envio.solo(cambiaron), cambiaron=cambiaron, maistro=maistro)
    return _Vuelta(
        error,
        envio,
        motivo=motivo,
        comentario=comentario,
        fotos=pantallas.fotos_subidas(obra, fichas),
        maistro=maistro,
    )


def _selector_de_maistro(obra, pares, donde, *, elegido=None) -> dict:
    """Lo que pinta el selector de maistro de una captura: si se pide (algo de los `pares` no
    es de un contratista), los activos de la obra y el elegido: el que se mandó (`elegido`) o,
    al entrar, el de la última captura con maistro en `donde` (el lote, o el presupuesto sin
    lotes) si sigue entre ellos. Y `con_maistro`, los pk de las partidas que lo llevan al
    cambiar, para que la rejilla lo pida solo si cambia una de ellas."""
    con_maistro = capturas.piden_maistro(pares)
    if not con_maistro:
        return {
            "pide_maistro": False,
            "maistros": [],
            "maistro_elegido": None,
            "con_maistro": set(),
        }
    activos = list(maistros.de_la_obra(obra))
    if elegido is None:
        ultimo = capturas.ultimo_maistro(donde)
        elegido = ultimo.pk if ultimo in activos else None
    return {
        "pide_maistro": True,
        "maistros": activos,
        "maistro_elegido": enviados.entero(elegido),
        "con_maistro": {partida for partida, _ in con_maistro},
    }


def _avisar(request, creadas, paso):
    if not creadas:
        messages.info(request, f"Ya estaba en {porciento(paso)}: no se registró nada.")
        return
    cuantas = "1 partida" if len(creadas) == 1 else f"{len(creadas)} partidas"
    messages.success(request, f"Avance registrado: {cuantas} al {porciento(paso)}.")


def _avisar_del_registro(request, registro: capturas.Registro) -> None:
    """El aviso tras registrar la hoja: cuántas partidas subieron, cuántas bajaron y cuántas
    siguieron igual («Avance registrado: 1 subió, 1 bajó y 1 siguió igual.»); si no se registró
    nada, cuántas siguieron igual. Aparte, cuántas cambiaron mientras se capturaba."""
    if registro.creadas:
        messages.success(request, f"Avance registrado: {_cuentas(registro)}.")
    elif registro.siguieron_igual:
        cuantas = _cuantas(registro.siguieron_igual, "siguió igual", "siguieron igual")
        messages.info(request, f"{cuantas}: no se registró nada.")
    if cambiaron := len(registro.cambiaron):
        cuales = "1 partida cambió" if cambiaron == 1 else f"{cambiaron} partidas cambiaron"
        messages.warning(
            request,
            f"{cuales} mientras capturabas: no se registr{'ó' if cambiaron == 1 else 'aron'}. "
            f"Vuelve a revisarla{'' if cambiaron == 1 else 's'}.",
        )


def _cuentas(registro: capturas.Registro) -> str:
    """«1 subió, 1 bajó y 1 siguió igual», «3 subieron; ninguna bajó ni siguió igual»."""
    cuentas = [
        (registro.subieron, "subió", "subieron"),
        (registro.bajaron, "bajó", "bajaron"),
        (registro.siguieron_igual, "siguió igual", "siguieron igual"),
    ]
    hechas = [_cuantas(n, una, varias) for n, una, varias in cuentas if n]
    ninguna = [una for n, una, _ in cuentas if not n]
    texto = hechas[0] if len(hechas) == 1 else f"{', '.join(hechas[:-1])} y {hechas[-1]}"
    return f"{texto}; ninguna {' ni '.join(ninguna)}" if ninguna else texto


def _cuantas(n: int, una: str, varias: str) -> str:
    return f"{n} {una if n == 1 else varias}"


def _avisar_de_la_partida(request, creadas, valor, partida, par):
    """El aviso tras registrar en la partida: el % en que quedó o, si su cantidad la dejó en el %
    que ya tenía, que sigue en él (el de hoy, que no cambió)."""
    if creadas or not isinstance(valor, reglas.Cantidad):
        _avisar(request, creadas, creadas[0].paso if creadas else valor)
        return
    sigue = capturas.pasos([par])[par]
    messages.info(
        request, f"«{partida.nombre}» sigue en {porciento(sigue)}: no hay cambio que registrar."
    )


def _montos(usuario, obra) -> Montos:
    """Qué importes ve: ninguno sin «ver costos»; sin la bolsa, sin lo que va en porcentaje."""
    if not puede(usuario, Accion.VER_COSTOS, obra):
        return Montos.NINGUNO
    return Montos.COMPLETOS if puede(usuario, Accion.VER_BOLSA, obra) else Montos.SIN_BOLSA


class _Filtros(ficha_del_lote.FiltroDeLotes):
    """El filtro de lotes de la pantalla (`ficha_del_lote.FiltroDeLotes`) con el % de cada grupo."""

    def __init__(self, request, obra: Obra):
        super().__init__(obra, request.GET)

    def por_grupo(self, filas, **como) -> list[porcentajes.DelGrupo] | None:
        """Las filas de lotes agrupadas según «Agrupar por», cada grupo con su %; None con
        «ninguno». `como`: `lote=` y `avance=` de cada fila, si no son `fila.lote` y
        `fila.avance`."""
        lote = como.pop("lote", lambda fila: fila.lote)
        grupos = self.grupos(filas, lote=lote)
        return porcentajes.por_grupo(grupos, **como)
