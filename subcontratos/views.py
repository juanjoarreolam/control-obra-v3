"""Pantallas de los contratos con contratistas (#224), internas y mobile-first.

Consulta quien tiene «ver contratos con contratistas»; los precios, montos, anticipos, saldos y
el comparativo con Opus, solo quien además ve costos. Captura quien tiene «editar» y ve costos
(capturar el alcance es ver sus montos). Autoriza quien tiene «autorizar», salvo lo propio (ADR
0002 y 0004). El formulario de autorizar un contrato o un cambio lleva la huella de lo que se
autoriza (`contratos.huella`, `contratos.huella_del_cambio`), también para quien no ve costos: si
cambió desde que se abrió la página, no se autoriza. Rechazar no la lleva.

    contratos        -> los contratos de la obra con su estado y monto, y el alta
    contrato         -> datos, alcance (con Opus), anticipos, saldos a la fecha de alta, cambios,
                        la liga a sus estimaciones (`views_estimaciones`) y las acciones que le
                        tocan al usuario
    datos            -> en borrador, los datos; autorizado, un cambio de IVA o de retenciones:
                        de cada una, otro % o quitarla, y una nueva
    empresa          -> la empresa que le paga y los días de crédito, en cualquier estado y sin
                        cambio al contrato (spec #35)
    alcance          -> elegir la posición (de cualquier presupuesto de la obra) por agregar o
                        cambiar; si los presupuestos con posiciones son de los dos tipos, bajo
                        «Vivienda» y «Urbanización» (`vigente.lista_de_presupuestos`)
    renglon          -> el precio y los lotes de una posición, con su importe de Opus por lote
                        junto al precio; autorizado, como cambio
    anticipos, quitar_anticipo, enviar, autorizar, rechazar, autorizar_cambio,
    rechazar_cambio  -> solo POST
"""

from dataclasses import dataclass
from typing import NamedTuple

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.permisos import exigir, puede
from obras.models import Obra
from presupuesto import vigente
from presupuesto.agrupar import por_etiqueta
from subcontratos import contratos, pantallas, vista_del_alcance
from subcontratos.forms import (
    FormularioDeAnticipo,
    FormularioDeCondiciones,
    FormularioDeContrato,
    FormularioDeEmpresaYDias,
    FormularioDelRenglon,
    formulario_de_retenciones,
    pide_otra_retencion,
    proponer_la_empresa,
)
from subcontratos.models import (
    AnticipoDelContrato,
    CambioAlContrato,
    EstadoDeCambio,
    EstadoDeContrato,
    RenglonDelAlcance,
)


def contratos_de_la_obra(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = pantallas.CONTRATOS.exigir(request.user, obra, envia=request.method == "POST")
    form, retenciones = _formularios(request) if edita else (None, None)
    if form is not None:
        proponer_la_empresa(form)
    if request.method == "POST" and _validos(form, retenciones):
        try:
            nuevo = contratos.dar_de_alta(request.user, obra, **_datos(form, retenciones))
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"Contrato {nuevo.folio} dado de alta en borrador.")
            return redirect("subcontratos:contrato", nuevo.pk)
    ve_montos = pantallas.ve_montos(request.user, obra)
    de_la_obra = contratos.de_la_obra(obra)
    montos = contratos.montos(de_la_obra) if ve_montos else {}
    filas = [(c, montos.get(c.pk)) for c in de_la_obra]
    contexto = {
        "obra": obra,
        "filas": filas,
        "ve_montos": ve_montos,
        "form": form,
        "retenciones": retenciones,
    }
    return render(request, "subcontratos/contratos.html", contexto)


def _formularios(request, de_hoy: dict | None = None):
    """El formulario de los datos del contrato y sus filas de retenciones, con lo enviado o, sin
    él, con `de_hoy` (`contratos.datos_de`: los del borrador). Si lo enviado pide otra retención,
    traen lo escrito tal cual, sin revisarlo ni guardarlo, y una fila vacía más."""
    datos = request.POST or None
    if pide_otra_retencion(datos):
        return FormularioDeContrato(initial=datos.dict()), formulario_de_retenciones(datos)
    de_hoy = de_hoy or {}
    return (
        FormularioDeContrato(datos, initial=de_hoy),
        formulario_de_retenciones(datos, de_hoy=de_hoy.get("retenciones", ())),
    )


def _validos(form, retenciones) -> bool:
    """El formulario y sus filas de retenciones; los dos, para que cada uno diga sus errores."""
    return all([form.is_valid(), retenciones.is_valid()])


def _datos(form, retenciones) -> dict:
    """Lo que `contratos.dar_de_alta` y `contratos.cambiar_datos` reciben de la pantalla."""
    return form.cleaned_data | {"retenciones": retenciones.capturadas}


def contrato(request, pk):
    elegido = pantallas.contrato(pk)
    obra = elegido.obra
    edita = pantallas.CONTRATOS.exigir(request.user, obra)
    ve_montos = pantallas.ve_montos(request.user, obra)
    renglones = contratos.alcance(elegido)
    opus, lectura_de_opus = {}, None
    ve_bolsa = puede(request.user, Accion.VER_BOLSA, obra)
    retenciones = list(elegido.retenciones.all())
    anticipos = list(elegido.anticipos.all())
    autoriza = contratos.autorizable(request.user, elegido)
    espera_al_saldo = contratos.espera_al_saldo(elegido) if autoriza else None
    # Con los datos completos, antes de quitarle los saldos a quien no ve costos.
    huella = _huella(elegido, renglones, retenciones, anticipos) if autoriza else ""
    falta_el_anticipo = pantallas.falta_el_anticipo_original(elegido, con_montos=ve_montos)
    if ve_montos:
        lectura_de_opus = contratos.lectura_de_opus(elegido)
        opus = contratos.importes_de_opus(
            elegido, sin_porcentaje=not ve_bolsa, lectura=lectura_de_opus, renglones=renglones
        )
    else:
        pantallas.quitar_saldos(elegido, retenciones)
    autorizado = elegido.estado == EstadoDeContrato.AUTORIZADO
    cambios = _cambios(request.user, elegido, ve_montos, renglones)
    contexto = {
        "obra": obra,
        "contrato": elegido,
        "retenciones": retenciones,
        "falta_el_anticipo": falta_el_anticipo,
        "cuenta_de_renglones": len(renglones),
        "grupos": vista_del_alcance.agrupado(
            elegido, renglones, opus, con_montos=ve_montos, con_bolsa=ve_bolsa
        ),
        "ve_montos": ve_montos,
        "columnas": 5 if ve_montos else 2,
        "monto": contratos.monto(elegido, renglones) if ve_montos else None,
        "conserva_devengado": ve_montos and any(r.devengado_de_lo_que_salio for r in renglones),
        "opus": sum(opus.values(), contratos.CERO) if ve_montos else None,
        "lectura_de_opus": lectura_de_opus,
        "anticipos": anticipos if ve_montos else [{"fecha": a.fecha} for a in anticipos],
        "cambios": cambios,
        "edita": edita and elegido.estado != EstadoDeContrato.POR_AUTORIZAR,
        "cambia_la_empresa": edita and not elegido.editable,
        "en_borrador": elegido.editable,
        "autorizado": autorizado,
        "envia": edita and elegido.editable,
        "autoriza": autoriza,
        "huella": huella,
        # Tiene el permiso, pero lo creó, lo llenó o lo envió: la pantalla le dice por qué no.
        "es_su_autor": contratos.no_autoriza_por_autor(request.user, elegido),
        "espera_al_saldo": espera_al_saldo,
        "ve_estimaciones": autorizado and pantallas.ve_las_estimaciones(request.user, elegido),
        "form_de_anticipo": (
            FormularioDeAnticipo(auto_id="anticipo_%s", con_descripcion=autorizado)
            if edita and elegido.estado != EstadoDeContrato.POR_AUTORIZAR and ve_montos
            else None
        ),
    }
    return render(request, "subcontratos/contrato.html", contexto)


def _huella(elegido, renglones, retenciones, anticipos) -> str:
    """La `contratos.huella` de lo mismo que la página muestra, con la base de avance que dice de
    cada lote."""
    filas = [fila for renglon in renglones for fila in renglon.partidas]
    base = {(f.partida_id, f.lote_id): r.desde(f) for r in renglones for f in r.partidas}
    return contratos.huella(elegido, filas, base, retenciones, anticipos)


class CambioEnLaPantalla(NamedTuple):
    """Un cambio al contrato como lo pinta `subcontratos/contrato.html`, que lo desarma con estos
    mismos nombres."""

    cambio: CambioAlContrato
    textos: list  # lo que modifica (`pantallas.modificaciones`)
    autoriza_el_cambio: bool  # le toca autorizarlo a quien mira
    lo_detiene_el_saldo: bool  # lo rechaza hoy el saldo inicial abierto: no se ofrece autorizarlo
    rechazo_de_hoy: str  # por qué hoy no se autorizaría, si está por autorizar; si no, vacío
    # La de su plan, con los datos completos, si le toca autorizarlo; si no, vacía.
    huella_del_cambio: str


def _cambios(usuario, contrato, ve_montos: bool, renglones) -> list[CambioEnLaPantalla]:
    """Los cambios del contrato, el más reciente primero. Los que están por autorizar, con lo que
    su autorización haría hoy (`contratos.planes_de_los_cambios`, que lee el saldo inicial una
    vez para todos): si hoy se rechazaría, por qué, lo vea quien lo vea. `renglones`: su
    `contratos.alcance`, que la pantalla ya leyó."""
    todos = list(
        contrato.cambios.select_related("propuesto_por", "resuelto_por").order_by("-numero")
    )
    planes = contratos.planes_de_los_cambios(
        [c for c in todos if c.estado == EstadoDeCambio.POR_AUTORIZAR],
        alcances={contrato.pk: renglones},
    )
    en_la_pantalla = []
    for cambio in todos:
        plan = planes.get(cambio.pk)
        autoriza = contratos.autorizable(usuario, cambio)
        en_la_pantalla.append(
            CambioEnLaPantalla(
                cambio,
                pantallas.modificaciones(cambio, ve_montos, plan),
                autoriza,
                plan is not None and plan.lo_detiene_el_saldo,
                plan.rechazo if plan else "",
                contratos.huella_del_cambio(cambio, plan) if autoriza else "",
            )
        )
    return en_la_pantalla


def datos(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    if elegido.estado == EstadoDeContrato.POR_AUTORIZAR:
        messages.error(request, f"El {elegido.folio} está por autorizar: no se edita.")
        return redirect("subcontratos:contrato", elegido.pk)
    retenciones = None
    if elegido.editable:
        form, retenciones = _formularios(request, contratos.datos_de(elegido))
    else:
        form = FormularioDeCondiciones(
            request.POST or None,
            initial={"iva": elegido.iva},
            retenciones=elegido.retenciones.all(),
        )
    validos = _validos(form, retenciones) if retenciones is not None else form.is_valid()
    if request.method == "POST" and validos:
        datos = form.cleaned_data
        try:
            if elegido.editable:
                contratos.cambiar_datos(request.user, elegido, **_datos(form, retenciones))
                messages.success(request, f"Datos del {elegido.folio} guardados.")
            else:
                cambio = contratos.proponer_cambio(
                    request.user,
                    elegido,
                    datos["descripcion"],
                    contratos.Iva(datos["iva"]),
                    *_de_las_retenciones(form),
                )
                messages.success(request, f"{cambio} enviado a autorización.")
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            return redirect("subcontratos:contrato", elegido.pk)
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "form": form,
        "retenciones": retenciones,
    }
    return render(request, "subcontratos/datos.html", contexto)


def empresa(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    form = FormularioDeEmpresaYDias(
        request.POST or None,
        initial={"empresa": elegido.empresa, "dias_de_credito": elegido.dias_de_credito},
    )
    if request.method == "POST" and form.is_valid():
        try:
            contratos.cambiar_empresa_y_dias(request.user, elegido, **form.cleaned_data)
        except contratos.ContratoRechazado as rechazo:
            form.add_error(None, str(rechazo))
        else:
            messages.success(request, f"Empresa y días de crédito del {elegido.folio} guardados.")
            return redirect("subcontratos:contrato", elegido.pk)
    contexto = {"obra": elegido.obra, "contrato": elegido, "form": form}
    return render(request, "subcontratos/empresa.html", contexto)


def _de_las_retenciones(form: FormularioDeCondiciones) -> list:
    """Lo que la pantalla del cambio pide de las retenciones, como modificaciones: el % de cada
    una que se queda, las que se quitan y la nueva."""
    modificaciones = [contratos.Retencion(porcentaje, r) for r, porcentaje in form.porcentajes]
    modificaciones += [contratos.SinRetencion(r) for r in form.se_quitan]
    if form.nueva:
        modificaciones.append(contratos.RetencionNueva(*form.nueva))
    return modificaciones


@dataclass(frozen=True)
class _FilaDeLaPosicion:
    """Un renglón de «Elige la posición»: la posición y cuántas partidas × lote suyas tiene el
    contrato (None si no la tiene). La plantilla pinta su nombre en cascada (`en_cascada`)."""

    posicion: vigente.Posicion
    lotes: int | None


def alcance(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    if elegido.estado == EstadoDeContrato.POR_AUTORIZAR:
        messages.error(request, f"El {elegido.folio} está por autorizar: no se edita.")
        return redirect("subcontratos:contrato", elegido.pk)
    lotes_por_posicion = {
        r.renglon.posicion_id: len(r.partidas) for r in contratos.alcance(elegido)
    }

    def con_sus_posiciones(presupuesto):
        """`(presupuesto, sus posiciones por etiqueta)`; None si no tiene ninguna: no sale."""
        posiciones = vigente.posiciones(presupuesto)
        if not posiciones:
            return None
        filas = [_FilaDeLaPosicion(p, lotes_por_posicion.get(p.clave)) for p in posiciones]
        grupos = por_etiqueta(filas, presupuesto, etiqueta=lambda f: f.posicion.etiqueta)
        return presupuesto, grupos

    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "tipos": vigente.lista_de_presupuestos(elegido.obra).agrupando(con_sus_posiciones),
    }
    return render(request, "subcontratos/alcance.html", contexto)


def renglon(request, pk, posicion):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    if elegido.estado == EstadoDeContrato.POR_AUTORIZAR:
        messages.error(request, f"El {elegido.folio} está por autorizar: no se edita.")
        return redirect("subcontratos:contrato", elegido.pk)
    try:
        opciones = contratos.opciones(elegido, posicion)
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
        return redirect("subcontratos:alcance", elegido.pk)
    actual = RenglonDelAlcance.objects.filter(contrato=elegido, posicion=posicion).first()
    autorizado = not elegido.editable
    form = FormularioDelRenglon(
        request.POST or None,
        initial={"precio": actual.precio} if actual else None,
        con_descripcion=autorizado,
    )
    marcadas = {o.valor for o in opciones if o.en_el_contrato}
    if request.method == "POST":
        por_valor = {o.valor: o for o in opciones}
        marcadas = {v for v in request.POST.getlist("lote") if v in por_valor}
        if form.is_valid():
            cargos = [(por_valor[v].partida, por_valor[v].lote_id) for v in sorted(marcadas)]
            try:
                _guardar_renglon(request, elegido, posicion, form.cleaned_data, cargos)
            except contratos.ContratoRechazado as rechazo:
                form.add_error(None, str(rechazo))
            else:
                return redirect("subcontratos:contrato", elegido.pk)
    opus = contratos.opus_de_la_posicion(
        elegido,
        opciones,
        sin_porcentaje=not puede(request.user, Accion.VER_BOLSA, elegido.obra),
    )
    contexto = {
        "obra": elegido.obra,
        "contrato": elegido,
        "nombre": opciones[0].partida.nombre if opciones else "",
        "opus": opus,
        "opciones_con_opus": [(o, opus.del_lote(o) if opus else None) for o in opciones],
        "presupuesto": opciones[0].partida.presupuesto if opciones else None,
        "marcadas": marcadas,
        "form": form,
        "nuevo": actual is None,
    }
    return render(request, "subcontratos/renglon.html", contexto)


def _guardar_renglon(request, elegido, posicion, datos, cargos) -> None:
    modificaciones = contratos.modificaciones_del_renglon(
        elegido, posicion, precio=datos["precio"], cargos=cargos
    )
    if elegido.editable:
        contratos.editar(request.user, elegido, *modificaciones)
        messages.success(request, f"Alcance del {elegido.folio} guardado.")
        return
    if not modificaciones:
        raise contratos.ContratoRechazado("No cambiaste nada del renglón.")
    cambio = contratos.proponer_cambio(request.user, elegido, datos["descripcion"], *modificaciones)
    messages.success(request, f"{cambio} enviado a autorización.")


@require_POST
def anticipos(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    if (no_se_modifica := _si_no_se_modifica(request, elegido)) is not None:
        return no_se_modifica
    form = FormularioDeAnticipo(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe el monto y la fecha del anticipo.")
        return redirect("subcontratos:contrato", elegido.pk)
    anticipo = contratos.Anticipo(form.cleaned_data["monto"], form.cleaned_data["fecha"])
    _modificar(request, elegido, anticipo, "Anticipo agregado.")
    return redirect("subcontratos:contrato", elegido.pk)


@require_POST
def quitar_anticipo(request, pk, anticipo):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    if (no_se_modifica := _si_no_se_modifica(request, elegido)) is not None:
        return no_se_modifica
    quitado = get_object_or_404(AnticipoDelContrato, pk=anticipo, contrato=elegido)
    _modificar(request, elegido, contratos.SinAnticipo(quitado), "Anticipo quitado.")
    return redirect("subcontratos:contrato", elegido.pk)


def _si_no_se_modifica(request, elegido):
    """Si hoy el contrato no se modifica (por autorizar), el regreso a él con su porqué, antes
    de validar lo capturado; si se modifica, None."""
    como = contratos.como_se_modifica(elegido)
    if como.modo != contratos.ModoDeModificar.NO_SE_MODIFICA:
        return None
    messages.error(request, como.porque)
    return redirect("subcontratos:contrato", elegido.pk)


def _modificar(request, elegido, modificacion, hecho: str) -> None:
    """Manda lo capturado a `contratos.modificar` y dice lo que hizo o su rechazo."""
    try:
        cambio = contratos.modificar(
            request.user, elegido, enviados.texto(request.POST.get("descripcion")), modificacion
        )
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, hecho if cambio is None else f"{cambio} enviado a autorización.")


@require_POST
def enviar(request, pk):
    elegido = pantallas.contrato(pk)
    pantallas.exigir_que_lo_edite(request.user, elegido.obra)
    try:
        contratos.enviar(request.user, elegido)
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, f"{elegido.folio} enviado a autorización.")
    return redirect("subcontratos:contrato", elegido.pk)


@require_POST
def autorizar(request, pk):
    elegido = pantallas.contrato(pk)
    _exigir_que_autorice_el_contrato(request.user, elegido)
    # Sin huella (una página abierta antes de que la llevara) va vacía: se rechaza.
    vista = enviados.texto(request.POST.get("huella"))
    _resolver(
        request,
        lambda: contratos.autorizar(request.user, elegido, huella_vista=vista),
        f"{elegido.folio} autorizado.",
    )
    return redirect("subcontratos:contrato", elegido.pk)


@require_POST
def rechazar(request, pk):
    elegido = pantallas.contrato(pk)
    _exigir_que_autorice_el_contrato(request.user, elegido)
    motivo = enviados.texto(request.POST.get("motivo"))
    _resolver(
        request,
        lambda: contratos.rechazar(request.user, elegido, motivo),
        f"{elegido.folio} rechazado: vuelve a borrador.",
    )
    return redirect("subcontratos:contrato", elegido.pk)


@require_POST
def autorizar_cambio(request, pk):
    cambio = _cambio(pk)
    _exigir_que_autorice_el_cambio(request.user, cambio)
    # Sin huella (una página abierta antes de que la llevara) va vacía: se rechaza.
    vista = enviados.texto(request.POST.get("huella"))
    _resolver(
        request,
        lambda: contratos.autorizar_cambio(request.user, cambio, huella_vista=vista),
        f"{cambio} autorizado.",
    )
    return redirect("subcontratos:contrato", cambio.contrato_id)


@require_POST
def rechazar_cambio(request, pk):
    cambio = _cambio(pk)
    _exigir_que_autorice_el_cambio(request.user, cambio)
    motivo = enviados.texto(request.POST.get("motivo"))
    _resolver(
        request,
        lambda: contratos.rechazar_cambio(request.user, cambio, motivo),
        f"{cambio} rechazado.",
    )
    return redirect("subcontratos:contrato", cambio.contrato_id)


def _cambio(pk) -> CambioAlContrato:
    return get_object_or_404(
        CambioAlContrato.objects.select_related("contrato__obra", "propuesto_por"), pk=pk
    )


def _exigir_que_autorice_el_contrato(usuario, elegido) -> None:
    """403 si no le toca autorizarlo (`contratos.le_toca_autorizar`), sin mirar su estado: el
    segundo clic de quien sí lo autoriza lo responde el dominio («no está por autorizar»)."""
    pantallas.exigir_que_lo_vea(usuario, elegido.obra)
    if not contratos.le_toca_autorizar(usuario, elegido):
        raise PermissionDenied


def _exigir_que_autorice_el_cambio(usuario, cambio) -> None:
    """403 si lo propuso (salvo dirección) o no autoriza contratos."""
    pantallas.exigir_que_lo_vea(usuario, cambio.contrato.obra)
    exigir(usuario, Accion.AUTORIZAR_SUBCONTRATOS, cambio.contrato.obra, autor=cambio.propuesto_por)


def _resolver(request, operacion, hecho: str) -> None:
    try:
        operacion()
    except contratos.ContratoRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        messages.success(request, hecho)
