"""Pantallas de la ficha del lote (manzana, etapa y viviendas), de la lista de lotes de la obra
y de las viviendas del prototipo.

Las abre y las edita la familia «Lotes» (`presupuesto.acceso.LOTES`): las consulta quien ve los
presupuestos de la obra (y el administrador que los publica); la ficha, sus catálogos y las
viviendas (las del prototipo y las excepciones de cada lote) los edita quien edita los lotes.
Ninguna muestra montos.
"""

from dataclasses import dataclass

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render

from cuentas import enviados
from obras.models import Obra
from presupuesto import ficha_del_lote, vigente, viviendas
from presupuesto.acceso import LOTES, PARTIDAS
from presupuesto.forms import FormularioDeLaFichaDelLote
from presupuesto.models import Lote, Presupuesto, ViviendaDelLote

# Lo que la ficha del lote manda para ajustar sus viviendas (cada uno, su botón).
_DE_LAS_VIVIENDAS = (
    "quitar_vivienda",
    "orientar_vivienda",
    "agregar_vivienda",
    "volver_al_prototipo",
    "orientacion_del_lote",
)


def lote(request, pk):
    """La ficha de un lote: la consulta quien ve los presupuestos y la edita quien puede; desde
    aquí se dan de alta manzanas y etapas (y quedan asignadas a este lote)."""
    elegido = get_object_or_404(
        Lote.objects.select_related("renglon__presupuesto__obra", "manzana", "etapa"), pk=pk
    )
    presupuesto = elegido.renglon.presupuesto
    obra = presupuesto.obra
    edita = LOTES.exigir(request.user, obra, envia=request.method == "POST")
    ve_arbol = PARTIDAS.abre(request.user, obra)
    form = None
    if edita:
        inicial = {"manzana": elegido.manzana_id, "etapa": elegido.etapa_id}
        form = FormularioDeLaFichaDelLote(request.POST or None, obra=obra, initial=inicial)
    if request.method == "POST":
        if any(boton in request.POST for boton in _DE_LAS_VIVIENDAS):
            _ajustar_viviendas(request, elegido)
            return redirect("presupuesto:lote", pk=elegido.pk)
        if "nueva_manzana" in request.POST or "nueva_etapa" in request.POST:
            _dar_de_alta(request, elegido, obra)
            return redirect("presupuesto:lote", pk=elegido.pk)
        if form.is_valid():
            ficha_del_lote.cambiar(elegido, **form.cleaned_data)
            messages.success(request, f"Ficha de {elegido} guardada.")
            return redirect("presupuesto:lote", pk=elegido.pk)
    contexto = {
        "lote": elegido,
        "presupuesto": presupuesto,
        "obra": obra,
        "retirado": not vigente.lotes(presupuesto, solo=[elegido]),
        "ve_arbol": ve_arbol,
        "form": form,
        "edita": edita,
        "viviendas": viviendas.del_lote(elegido),
        "orientaciones": viviendas.ORIENTACIONES,
    }
    return render(request, "presupuesto/lote.html", contexto)


def _ajustar_viviendas(request, elegido: Lote) -> None:
    """Una excepción de las viviendas del lote (o la orientación de un lote horizontal)."""
    datos = request.POST
    try:
        if "quitar_vivienda" in datos:
            vivienda = _vivienda(elegido, datos["quitar_vivienda"])
            viviendas.quitar(vivienda)
            hecho = f"Vivienda {vivienda} quitada de {elegido}."
        elif "orientar_vivienda" in datos:
            vivienda = _vivienda(elegido, datos["orientar_vivienda"])
            viviendas.orientar(vivienda, enviados.texto(datos.get("orientacion")))
            hecho = f"Orientación de la vivienda {vivienda.etiqueta} de {elegido} cambiada."
        elif "agregar_vivienda" in datos:
            vivienda = viviendas.agregar(
                elegido,
                enviados.texto(datos["agregar_vivienda"]),
                enviados.texto(datos.get("orientacion")),
            )
            hecho = f"Vivienda {vivienda} agregada a {elegido}."
        elif "volver_al_prototipo" in datos:
            viviendas.volver_al_prototipo(elegido)
            hecho = f"{elegido} tiene otra vez las viviendas del prototipo."
        else:
            viviendas.orientar_el_lote(elegido, enviados.texto(datos["orientacion_del_lote"]))
            hecho = f"Orientación de {elegido} guardada."
    except viviendas.ViviendasRechazadas as error:
        messages.error(request, str(error))
        return
    messages.success(request, hecho)


def _vivienda(elegido: Lote, pk) -> ViviendaDelLote:
    return get_object_or_404(ViviendaDelLote, lote=elegido, pk=enviados.entero(pk))


@dataclass(frozen=True)
class _FilaDeViviendas:
    lote: Lote
    viviendas: list[vigente.Vivienda]

    @property
    def cuantas(self) -> int:
        return len(self.viviendas)


def viviendas_del_prototipo(request, pk):
    """Las viviendas de cada nivel del prototipo, replicadas en sus lotes vigentes, con las de
    cada lote. Sin niveles (horizontal), cada lote es una vivienda: no hay nada que capturar
    aquí. Un presupuesto sin lotes no tiene viviendas."""
    elegido = get_object_or_404(
        Presupuesto.objects.select_related("obra"),
        pk=pk,
        vigente__isnull=False,
        nivel_de_lotificacion__isnull=False,
    )
    obra = elegido.obra
    edita = LOTES.exigir(request.user, obra, envia=request.method == "POST")
    prototipo = viviendas.prototipo(elegido)
    capturado = {n.etiqueta: ", ".join(n.orientaciones) for n in prototipo.niveles}
    if request.method == "POST" and not prototipo.horizontal:
        capturado = {e: enviados.texto(request.POST.get(f"en-{e}")) for e in capturado}
        if _guardar_el_prototipo(request, elegido, capturado):
            return redirect("presupuesto:viviendas", pk=elegido.pk)
    lotes = vigente.lotes(elegido)
    por_lote = vigente.viviendas(lotes)
    filas = [_FilaDeViviendas(lote, por_lote[lote.pk]) for lote in lotes]
    contexto = {
        "presupuesto": elegido,
        "obra": obra,
        "edita": edita,
        "prototipo": prototipo,
        "capturado": capturado.items(),
        "filas": filas,
        "total": sum(fila.cuantas for fila in filas),
        "orientaciones": viviendas.ORIENTACIONES,
    }
    return render(request, "presupuesto/viviendas.html", contexto)


def _guardar_el_prototipo(request, elegido: Presupuesto, capturado: dict[str, str]) -> bool:
    try:
        replica = viviendas.guardar_prototipo(
            request.user, elegido, {e: texto.split(",") for e, texto in capturado.items()}
        )
    except viviendas.ViviendasRechazadas as error:
        messages.error(request, str(error))
        return False
    por_lote = viviendas.prototipo(elegido).por_lote
    messages.success(
        request,
        f"Viviendas de {elegido} guardadas: {_viviendas(por_lote)} por lote en "
        f"{replica.replicados} lote{'' if replica.replicados == 1 else 's'}.",
    )
    if replica.con_excepcion:
        cuantos = len(replica.con_excepcion)
        messages.warning(
            request,
            f"No se replicaron en {cuantos} lote{'' if cuantos == 1 else 's'} con excepciones: "
            f"{', '.join(lote.nombre for lote in replica.con_excepcion)}. Ajústalos en su ficha "
            "o vuélvelos al prototipo.",
        )
    return True


def _viviendas(cuantas: int) -> str:
    return f"{cuantas} vivienda{'' if cuantas == 1 else 's'}"


def _dar_de_alta(request, elegido: Lote, obra: Obra) -> None:
    try:
        if "nueva_manzana" in request.POST:
            nueva = ficha_del_lote.nueva_manzana(
                obra, enviados.texto(request.POST["nueva_manzana"])
            )
            ficha_del_lote.cambiar(elegido, manzana=nueva, etapa=elegido.etapa)
        else:
            nueva = ficha_del_lote.nueva_etapa(obra, enviados.texto(request.POST["nueva_etapa"]))
            ficha_del_lote.cambiar(elegido, manzana=elegido.manzana, etapa=nueva)
    except ficha_del_lote.FichaRechazada as error:
        messages.error(request, str(error))
        return
    que = nueva._meta.verbose_name.capitalize()
    messages.success(request, f"{que} «{nueva}» dada de alta y asignada a {elegido}.")


def lotes(request, obra_pk):
    """Los lotes de la obra con su manzana y su etapa, filtrados por ambas y agrupados por una."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    LOTES.exigir(request.user, obra)
    filtro = ficha_del_lote.FiltroDeLotes(obra, request.GET)
    filas = ficha_del_lote.lotes_de_la_obra(obra, **filtro.elegidos)
    contexto = {**filtro.contexto, "obra": obra, "filas": filas, "grupos": filtro.grupos(filas)}
    return render(request, "presupuesto/lotes.html", contexto)
