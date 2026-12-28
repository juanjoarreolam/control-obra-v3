"""Pantallas de la mano de obra propia (ADR 0015).

    maistros       -> los maistros mayores de la constructora, activos primero, cada uno con sus
                      obras donde quien lo abre los mantiene
    maistro_nuevo  -> alta de un maistro en las obras de quien lo da de alta; si quedó sin obra o ya
                      había otro con su nombre, el mensaje lo dice
    maistro        -> edición: nombre, categoría, baja lógica y obras; su último cambio
    semanal        -> la nómina semanal de una obra en una semana (`?semana=`, por omisión la en
                      curso; nunca una futura): un renglón por maistro, guardada en masa
    previa         -> la nómina previa de la obra: fecha y monto
    cuotas         -> las cuotas de mano de obra de una obra en un mes (`?mes=AAAA-MM`, por omisión
                      el en curso; nunca uno que no ha empezado): IMSS, Infonavit e impuesto sobre
                      nómina, guardadas en masa
    comparacion    -> pagado contra valor ganado de mano de obra: las semanas en filas con cada
                      maistro, los acumulados y el total de la obra; en el celular, una semana a
                      la vez (`?semana=`, por omisión la en curso)

Los maistros los mantiene quien tiene «mantener los maistros» (`nomina.maistros`) en alguna obra
(recursos humanos y control de obra de serie); solo los pone y los quita en esas obras, y solo
abre la ficha de un maistro que esté en alguna de ellas o en ninguna obra (403 si no). Su nombre,
su categoría y su baja son de todas sus obras: los cambia quien los mantiene en todas las obras
donde está (o en alguna, si no está en ninguna); quien los mantiene solo en parte, solo lo pone o
lo quita en las suyas. La ficha dice quién lo cambió al último y cuándo. La
nómina semanal, la previa y las cuotas las captura quien tiene «capturar la nómina» en la obra
(recursos humanos de serie) y las ve, sin formulario, quien tiene «ver la nómina»; los montos
pagados no piden «ver costos» (ADR 0015). La comparación la ve quien tiene «ver la nómina»; el
valor ganado y la diferencia, solo si además ve costos. Quién abre y quién edita cada familia lo
responde `nomina.acceso`; qué maistro corrige cada quien, por registro, se decide aquí.
"""

import datetime
import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.fechas import fecha
from cuentas.permisos import puede
from nomina import acceso
from nomina import comparacion as nomina_comparacion
from nomina import cuotas as nomina_cuotas
from nomina import previa as nomina_previa
from nomina import semanal as nomina_semanal
from nomina.forms import (
    FormularioDeLaPrevia,
    FormularioDeLasCuotas,
    FormularioDeLaSemana,
    FormularioDeMaistro,
)
from obras import maistros as catalogo
from obras.models import Maistro, Obra
from programa import semanas
from programa.semanas import Semana

# Lo que dice el alta de un maistro que se quedó sin obra.
SIN_OBRA = "no sale en la nómina ni en el avance hasta que lo pongas en una."


def maistros(request):
    """El catálogo: de cada maistro, si quien lo abre lo corrige y solo las obras suyas donde
    está (las de `suyas`, donde mantiene los maistros); de las otras no dice el nombre: si solo
    está en ellas, «En otras obras». La ficha sí las nombra, con su aviso."""
    suyas = set(_obras_para_maistros(request.user).values_list("pk", flat=True))
    filas = [(m, _lo_corrige(m, suyas), _obras_suyas(m, suyas)) for m in catalogo.todos()]
    return render(request, "nomina/maistros.html", {"filas": filas})


def maistro_nuevo(request):
    obras = _obras_para_maistros(request.user)
    form = FormularioDeMaistro(request.POST or None, obras=obras, con_activo=False)
    if request.method == "POST" and form.is_valid():
        ya_habia = catalogo.homonimos(form.cleaned_data["nombre"])
        try:
            nuevo = catalogo.dar_de_alta(
                request.user,
                form.cleaned_data["nombre"],
                categoria=form.cleaned_data["categoria"],
                obras=form.cleaned_data["obras"],
            )
        except catalogo.MaistroRechazado as error:
            form.add_error("nombre", str(error))
        else:
            _decir_el_alta(request, nuevo, ya_habia, obras)
            return redirect("nomina:maistros")
    return render(request, "nomina/maistro.html", {"maistro": None, "form": form})


def _decir_el_alta(request, nuevo: Maistro, ya_habia: list[Maistro], obras) -> None:
    """El mensaje del alta. En ámbar si quedó sin obra o si ya había otros con su nombre: de cada
    uno, su categoría, si está de baja y las obras donde está de entre las `obras` de quien mira
    (de las demás, nada: como en el catálogo)."""
    if nuevo.obras.exists():
        dice, nivel = f"{nuevo} dado de alta.", messages.SUCCESS
    else:
        dice, nivel = f"{nuevo} dado de alta sin obra: {SIN_OBRA}", messages.WARNING
    if ya_habia:
        suyas = {obra.pk for obra in obras}
        senas = "; ".join(filter(None, (_senas(m, suyas) for m in ya_habia)))
        cuales = f" ({senas})" if senas else ""
        if len(ya_habia) > 1:
            otro, que_hacer = f"otros {len(ya_habia)}", "si alguno es él, da de baja el repetido"
        elif ya_habia[0].activo:
            otro, que_hacer = "otro", "si es el mismo, da de baja uno de los dos"
        else:
            otro, que_hacer = "otro", "si es el mismo, reactívalo y da de baja al nuevo"
        dice += f" Ya había {otro} con ese nombre{cuales}: {que_hacer}."
        nivel = messages.WARNING
    messages.add_message(request, nivel, dice)


def _senas(maistro: Maistro, suyas: set[int]) -> str:
    """«Fierrero, de baja, en Bosques Arboleda y Lomas del Sur»."""
    donde = " y ".join(obra.nombre for obra in _obras_suyas(maistro, suyas))
    partes = [
        maistro.categoria,
        "" if maistro.activo else "de baja",
        f"en {donde}" if donde else "",
    ]
    return ", ".join(filter(None, partes))


def maistro(request, pk):
    """La ficha de un maistro: su nombre, su categoría, su baja y sus obras, con su último cambio.
    Si está en alguna obra donde quien la abre no mantiene los maistros (`otras`), sus datos van
    deshabilitados y solo se le pone o se le quita en las suyas (`solo_obras`): a `cambiar` no se
    le pasan, para no comparar contra lo leído antes del candado. El rechazo de cambiar sus datos
    va como error de todo el formulario, no en el campo del nombre."""
    obras = _obras_para_maistros(request.user)
    elegido = get_object_or_404(Maistro.objects.select_related("cambiado_por"), pk=pk)
    suyas = set(obras.values_list("pk", flat=True))
    if not _lo_corrige(elegido, suyas):
        raise PermissionDenied
    otras = [o for o in elegido.obras.order_by("nombre", "pk") if o.pk not in suyas]
    inicial = {
        "nombre": elegido.nombre,
        "categoria": elegido.categoria,
        "activo": elegido.activo,
        "obras": list(elegido.obras.filter(pk__in=obras)),
    }
    form = FormularioDeMaistro(
        request.POST or None, initial=inicial, obras=obras, con_activo=True, solo_obras=otras
    )
    if request.method == "POST" and form.is_valid():
        datos = (
            {} if otras else {c: form.cleaned_data[c] for c in ("nombre", "categoria", "activo")}
        )
        try:
            catalogo.cambiar(
                request.user, elegido, **datos, obras=form.cleaned_data["obras"], entre=obras
            )
        except catalogo.MaistroRechazado as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{elegido} guardado.")
            return redirect("nomina:maistros")
    contexto = {"maistro": elegido, "form": form, "otras_obras": otras}
    return render(request, "nomina/maistro.html", contexto)


def semanal(request, obra_pk):
    obra, captura = _nomina_de_la_obra(request, obra_pk)
    hoy = timezone.localdate()
    en_curso = semanas.en_curso(obra, hoy)
    semana = _pedida(obra, request.GET.get("semana"), en_curso)
    renglones = nomina_semanal.de_la_semana(obra, semana)
    datos = request.POST if request.method == "POST" else None
    form = FormularioDeLaSemana(datos, renglones=renglones) if captura else None
    error = ""
    if datos is not None:
        if form.is_valid():
            try:
                guardado = nomina_semanal.guardar(
                    request.user,
                    obra,
                    semana,
                    form.montos(),
                    mostrado=form.mostrado(),
                    hoy=hoy,
                )
            except nomina_semanal.NominaRechazada as rechazo:
                error = str(rechazo)
            else:
                de_la_semana = f"Nómina de la semana del {fecha(semana.inicio)}"
                _avisar_lo_guardado(request, de_la_semana, "guardada", guardado)
                return redirect(_url_de_la_semana(obra, semana))
        else:
            error = "Revisa los montos marcados: no se guardó nada."
    filas = form.con_campos() if form else [(r, None) for r in renglones]
    contexto = {
        "obra": obra,
        "semana": semana,
        "en_curso": en_curso,
        "anterior": _url_de_la_semana(obra, semana.anterior()),
        "siguiente": _url_de_la_semana(obra, semana.siguiente()) if semana < en_curso else "",
        "a_la_en_curso": _url_de_la_semana(obra, en_curso) if semana < en_curso else "",
        "filas": filas,
        "total": sum(r.monto for r in renglones if r.monto is not None),
        "con_montos": any(r.monto is not None for r in renglones),
        "captura": captura,
        "error": error,
        "mantiene_maistros": acceso.MAISTROS.edita(request.user, obra),
    }
    return render(request, "nomina/semanal.html", contexto)


def previa(request, obra_pk):
    obra, captura = _nomina_de_la_obra(request, obra_pk)
    guardada = nomina_previa.de(obra)
    form = None
    if captura:
        if guardada:
            inicial = {"fecha": guardada.fecha, "monto": guardada.monto}
        else:
            inicial = {"fecha": nomina_previa.fecha_propuesta(obra)}
        datos = request.POST if request.method == "POST" else None
        form = FormularioDeLaPrevia(datos, initial=inicial)
        if datos is not None and form.is_valid():
            try:
                nomina_previa.guardar(
                    request.user, obra, form.cleaned_data["fecha"], form.cleaned_data["monto"]
                )
            except nomina_previa.NominaPreviaRechazada as rechazo:
                form.add_error(None, str(rechazo))
            else:
                messages.success(request, "Nómina previa guardada.")
                return redirect("nomina:previa", obra_pk=obra.pk)
    contexto = {
        "obra": obra,
        "guardada": guardada,
        "form": form,
        "con_saldo_inicial": nomina_previa.fecha_propuesta(obra) is not None,
    }
    return render(request, "nomina/previa.html", contexto)


def cuotas(request, obra_pk):
    obra, captura = _nomina_de_la_obra(request, obra_pk)
    en_curso = nomina_cuotas.mes_de(timezone.localdate())
    mes = _mes_pedido(request.GET.get("mes"), en_curso)
    renglones = nomina_cuotas.del_mes(obra, mes)
    datos = request.POST if request.method == "POST" else None
    form = FormularioDeLasCuotas(datos, renglones=renglones) if captura else None
    error = ""
    if datos is not None:
        if form.is_valid():
            try:
                guardado = nomina_cuotas.guardar(
                    request.user, obra, mes, form.montos(), mostrado=form.mostrado()
                )
            except nomina_cuotas.CuotasRechazadas as rechazo:
                error = str(rechazo)
            else:
                de_las_cuotas = f"Cuotas de {nomina_cuotas.escrito(mes)}"
                _avisar_lo_guardado(request, de_las_cuotas, "guardadas", guardado)
                return redirect(_url_del_mes(obra, mes))
        else:
            error = "Revisa los montos marcados: no se guardó nada."
    contexto = {
        "obra": obra,
        "mes": mes,
        "escrito": nomina_cuotas.escrito(mes),
        "en_curso": mes == en_curso,
        "anterior": _url_del_mes(obra, nomina_cuotas.anterior(mes)),
        "siguiente": _url_del_mes(obra, nomina_cuotas.siguiente(mes)) if mes < en_curso else "",
        "al_en_curso": _url_del_mes(obra, en_curso) if mes < en_curso else "",
        "filas": form.con_campos() if form else [(r, None) for r in renglones],
        "total": sum(r.monto for r in renglones if r.monto is not None),
        "con_montos": any(r.monto is not None for r in renglones),
        "captura": captura,
        "error": error,
    }
    return render(request, "nomina/cuotas.html", contexto)


def comparacion(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.COMPARACION.exigir(request.user, obra)
    hoy = timezone.localdate()
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    de_la_obra = nomina_comparacion.de_la_obra(obra, hoy)
    if not ve_costos:  # los montos que no ve no llegan a la plantilla
        de_la_obra = nomina_comparacion.sin_costos(de_la_obra)
    filas = de_la_obra.semanas
    en_curso = semanas.en_curso(obra, hoy)
    pedida = request.GET.get("semana")
    semana = _pedida(obra, pedida, en_curso)
    elegida = next((f for f in filas if f.semana == semana), None)  # sin pedir, la en curso
    if pedida and elegida is None:
        raise Http404  # antes de la primera fila
    i = filas.index(elegida) if elegida else 0
    # A salario base, el de salario real va al lado; si la obra se compara a salario real, no.
    con_el_real = ve_costos and not de_la_obra.sin_salario_base
    contexto = {
        "obra": obra,
        "comparacion": de_la_obra,
        "con_el_real": con_el_real,
        "columnas": (5 if con_el_real else 4) if ve_costos else 2,
        "elegida": elegida,
        "anterior": _url_de_la_comparacion(obra, filas[i - 1].semana) if i > 0 else "",
        "siguiente": (
            _url_de_la_comparacion(obra, filas[i + 1].semana) if i + 1 < len(filas) else ""
        ),
        "en_curso": en_curso,
        "ve_costos": ve_costos,
    }
    return render(request, "nomina/comparacion.html", contexto)


def _url_de_la_comparacion(obra: Obra, semana: Semana) -> str:
    url = reverse("nomina:comparacion", args=[obra.pk])
    return f"{url}?semana={semana.inicio.isoformat()}"


def _obras_para_maistros(usuario):
    """Las obras en las que el usuario mantiene los maistros; 403 si en ninguna."""
    acceso.MAISTROS.exigir_en_alguna(usuario)
    return acceso.MAISTROS.obras_donde_abre(usuario)


def _obras_suyas(maistro: Maistro, suyas: set[int]) -> list[Obra]:
    """Las obras del maistro que son de `suyas` (pks), en su orden (por nombre)."""
    return [o for o in maistro.obras.all() if o.pk in suyas]


def _lo_corrige(maistro: Maistro, suyas: set[int]) -> bool:
    """Si quien mantiene los maistros en las obras `suyas` (pks) edita o da de baja a este: si
    está en alguna de ellas o en ninguna obra."""
    donde = {obra.pk for obra in maistro.obras.all()}
    return not donde or bool(donde & suyas)


def _nomina_de_la_obra(request, obra_pk) -> tuple[Obra, bool]:
    """La obra y si el usuario captura su nómina. 403 si no la ve ni la captura, o si manda
    algo sin capturarla."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    captura = acceso.NOMINA.exigir(request.user, obra, envia=request.method == "POST")
    return obra, captura


def _pedida(obra: Obra, pedida: str | None, en_curso: Semana) -> Semana:
    """La semana de `?semana=` (su día de inicio); la en curso si no viene. 404 si la fecha no
    es el inicio de una semana de la obra o si la semana aún no empieza."""
    if not pedida:
        return en_curso
    if (inicio := enviados.fecha(pedida)) is None:
        raise Http404
    semana = semanas.de(obra, inicio)
    if semana.inicio != inicio or en_curso < semana:
        raise Http404
    return semana


def _mes_pedido(pedido: str | None, en_curso: datetime.date) -> datetime.date:
    """El mes de `?mes=` (AAAA-MM), como su día 1; el en curso si no viene. 404 si no es un mes
    o si aún no empieza."""
    if not pedido:
        return en_curso
    if not re.fullmatch(r"\d{4}-\d{2}", pedido):
        raise Http404
    mes = enviados.fecha(f"{pedido}-01")
    if mes is None or mes > en_curso:
        raise Http404
    return mes


def _url_del_mes(obra: Obra, mes: datetime.date) -> str:
    return f"{reverse('nomina:cuotas', args=[obra.pk])}?mes={mes:%Y-%m}"


def _url_de_la_semana(obra: Obra, semana: Semana) -> str:
    return f"{reverse('nomina:semanal', args=[obra.pk])}?semana={semana.inicio.isoformat()}"


def _avisar_lo_guardado(request, que: str, participio: str, resultado) -> None:
    """«<que> <participio>: 2 montos y 1 borrado.», o «<que>: sin cambios.»; `resultado`, lo que
    devolvió el guardado en masa (`.guardadas` y `.borradas`)."""
    partes = []
    if n := len(resultado.guardadas):
        partes.append("1 monto" if n == 1 else f"{n} montos")
    if n := resultado.borradas:
        partes.append("1 borrado" if n == 1 else f"{n} borrados")
    if partes:
        messages.success(request, f"{que} {participio}: {' y '.join(partes)}.")
    else:
        messages.info(request, f"{que}: sin cambios.")
