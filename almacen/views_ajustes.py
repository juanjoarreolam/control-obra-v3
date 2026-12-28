"""Pantallas de ajustes de inventario y conteos físicos (también el inventario inicial).

Ver la bandeja y los conteos, y solicitar ajustes: la familia «Ajustes de inventario y conteos
físicos» (`almacen.acceso.AJUSTES`). Autorizar o rechazar: `AUTORIZAR_AJUSTES`, salvo lo propio
(dirección sí): del ajuste, lo que solicitó; del conteo, lo que abrió, contó o envió
(`conteos.le_toca_autorizar`); a quien tiene el permiso pero es su autor, la pantalla del conteo
le dice por qué no (`conteos.no_autoriza_por_autor`). Importes solo con `VER_COSTOS`.

La pantalla del conteo le pregunta a la familia de su clase (`almacen.acceso.del_conteo`): la ve
quien la abre, la captura quien la edita y regresa a la pantalla de esa familia. El inventario
inicial (`INVENTARIO_INICIAL`) lo ve además quien ve el almacén, lo abre, captura y envía a
autorizar quien edita el almacén, y regresa a Existencias (o a Ajustes, para quien no abre el
almacén: lo autoriza quien autoriza ajustes); el conteo físico (`AJUSTES`), a Ajustes.
"""

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import NamedTuple

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.forms import BoundField
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from almacen import acceso, ajustes, conteos, libro, otra_unidad, unidades
from almacen.acceso import AJUSTES, ALMACEN, INVENTARIO_INICIAL
from almacen.cifras import cifra, con_sus_decimales, exacta, sin_coma_de_miles
from almacen.forms import elegibles_al_reabrir
from almacen.forms_ajustes import FormularioDeAjuste, UnidadesDelConteo, lo_contado
from almacen.models import (
    Ajuste,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    RenglonDeConteo,
    TipoDeDocumento,
    UnidadDeCompra,
)
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.lo_mostrado import NO_SE_SABE, Juicio, aviso_de_cambios
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto.buscar_insumos import que_casan
from presupuesto.models import Insumo, que_se_compran

# Cuántos ajustes resueltos y cuántos conteos anteriores muestra la bandeja; si hay más, lo dice.
_RECIENTES = 30
# Cuántos insumos ofrece la búsqueda de «¿Qué insumo se ajusta?» y de «Agregar al conteo».
_TOPE_DE_LA_BUSQUEDA = 30
# Lo contado se valida como cualquier cantidad de un formulario: sin NaN, infinitos ni más
# dígitos de los que cabe en el renglón.
_CONTADO = forms.DecimalField(required=False, max_digits=24, decimal_places=10)
_GUARDADO = "Se guardó lo contado."
# La pantalla a la que regresa cada conteo: la de su familia (su vista y su nombre en la miga).
_PANTALLA_DE_LA_FAMILIA = {
    INVENTARIO_INICIAL: ("almacen:existencias", "Existencias"),
    AJUSTES: ("almacen:ajustes", "Ajustes"),
}


@dataclass
class _Ajuste:
    ajuste: Ajuste
    importe: Decimal | None = None
    autoriza: bool = False


def ajustes_de_la_obra(request, obra_pk):
    """Bandeja: el conteo abierto, los ajustes por autorizar y lo resuelto hace poco, de lo último
    que se resolvió hacia atrás: el aviso de un ajuste resuelto lleva a su renglón, y ahí está
    aunque se haya solicitado hace mucho."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    solicita = AJUSTES.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    sueltos = Ajuste.objects.filter(insumo__obra=obra, conteo=None).select_related(
        "insumo", "solicitado_por", "resuelto_por"
    )
    pendientes = list(sueltos.filter(estado=EstadoDeAjuste.POR_AUTORIZAR))
    resueltos, hay_mas_resueltos = _los_recientes(
        sueltos.exclude(estado=EstadoDeAjuste.POR_AUTORIZAR).order_by("-resuelto_en", "-pk")
    )
    anteriores, hay_mas_conteos = _los_recientes(
        Conteo.objects.filter(obra=obra)
        .exclude(estado__in=[EstadoDeConteo.CAPTURANDO, EstadoDeConteo.POR_AUTORIZAR])
        .select_related("enviado_por")
    )
    importes = ajustes.importes(pendientes + resueltos) if ve_costos else {}
    contexto = {
        "obra": obra,
        "solicita": solicita,
        "abierto": conteos.abierto(obra),
        "pendientes": [_fila(request.user, a, importes) for a in pendientes],
        "resueltos": [_fila(request.user, a, importes, para_autorizar=False) for a in resueltos],
        "hay_mas_resueltos": hay_mas_resueltos,
        "conteos": anteriores,
        "hay_mas_conteos": hay_mas_conteos,
    }
    return render(request, "almacen/ajustes.html", contexto)


def nuevo_ajuste(request, obra_pk):
    """Elegir el insumo a ajustar: los que tienen existencia o, con `q`, los que se almacenan."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    AJUSTES.exigir(request.user, obra, envia=True)
    buscado = enviados.texto(request.GET.get("q")).strip()
    insumos, hay_mas = _para_elegir(obra, buscado)
    contexto = {
        "obra": obra,
        "buscado": buscado,
        "insumos": insumos,
        "hay_mas": hay_mas,
        "volver": reverse("almacen:ajustes", args=[obra.pk]),
    }
    return render(request, "almacen/elegir_insumo.html", contexto)


def solicitar_ajuste(request, insumo_pk):
    insumo = get_object_or_404(Insumo.objects.select_related("obra"), pk=insumo_pk)
    obra = insumo.obra
    AJUSTES.exigir(request.user, obra, envia=True)
    _exigir_que_pase_por_el_almacen(insumo)
    de_compra = unidades.de(insumo)
    en_un_conteo = ""
    if request.method == "POST":
        form = FormularioDeAjuste(request.POST, insumo=insumo, unidades=de_compra)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                ajuste = ajustes.solicitar(
                    request.user,
                    insumo,
                    datos["cantidad"],
                    en_mas=datos["en_mas"],
                    motivo=datos["motivo"],
                    detalle=datos["detalle"],
                    unidad=datos["unidad"],
                )
            except ajustes.AjusteRechazado as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Se solicitó el {ajuste}. Falta que lo autoricen.")
                return redirect(_en_la_bandeja(ajuste))
    else:
        en_un_conteo = ajustes.por_el_conteo(insumo)
        ultima = unidades.por_omision([insumo], TipoDeDocumento.AJUSTE).get(insumo.pk)
        form = FormularioDeAjuste(
            insumo=insumo,
            unidades=de_compra,
            initial={"unidad": str(ultima.pk) if ultima else ""},
        )
    contexto = {
        "obra": obra,
        "insumo": insumo,
        "existencia": cifra(libro.existencia(insumo)),
        "form": form,
        # Al abrirla, antes de llenarla: si está en un conteo, no se va a poder solicitar.
        "en_un_conteo": en_un_conteo,
        "otra_unidad": otra_unidad.enlaces(request, [insumo])[insumo.pk],
    }
    return render(request, "almacen/solicitar_ajuste.html", contexto)


@require_POST
def autorizar_ajuste(request, pk):
    ajuste = _ajuste_que_resuelve(request.user, pk)
    try:
        ajustes.autorizar(request.user, ajuste)
    except (ajustes.AjusteRechazado, libro.MovimientoRechazado) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Se autorizó el {ajuste}.")
    return redirect(_en_la_bandeja(ajuste))


@require_POST
def rechazar_ajuste(request, pk):
    ajuste = _ajuste_que_resuelve(request.user, pk)
    try:
        ajustes.rechazar(request.user, ajuste, enviados.texto(request.POST.get("motivo")))
    except ajustes.AjusteRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Se rechazó el {ajuste}.")
    return redirect(_en_la_bandeja(ajuste))


@require_POST
def nuevo_conteo(request, obra_pk):
    """Abre un conteo; con `todos`, con todos los insumos que tienen existencia."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    AJUSTES.exigir(request.user, obra, envia=True)
    try:
        conteo = conteos.crear(request.user, obra, todos=bool(request.POST.get("todos")))
    except conteos.ConteoRechazado as error:
        messages.error(request, str(error))
        return redirect("almacen:ajustes", obra.pk)
    return redirect("almacen:conteo", conteo.pk)


@require_POST
def inventario_inicial(request, obra_pk):
    """Abre el inventario inicial de la obra (o lleva al que se captura o espera autorización)."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    INVENTARIO_INICIAL.exigir(request.user, obra, envia=True)
    abierto = conteos.inventario_inicial(obra)
    if abierto and abierto.estado in (EstadoDeConteo.CAPTURANDO, EstadoDeConteo.POR_AUTORIZAR):
        return redirect(conteos.enlace(abierto))
    try:
        conteo = conteos.crear_inventario_inicial(request.user, obra)
    except conteos.ConteoRechazado as error:
        messages.error(request, str(error))
        return redirect("almacen:existencias", obra.pk)
    return redirect(conteos.enlace(conteo))


@dataclass
class _Renglon:
    renglon: RenglonDeConteo
    unidad: BoundField  # el selector de la unidad en que se captura
    otra_unidad: str  # «Otra unidad…» sin JavaScript; vacío si no da de alta unidades
    contado: str  # lo contado, ya formateado para el campo
    tenia: str | None  # lo que muestra, para el campo oculto (`_lo_que_tenia`); None: no se sabe
    cambio: str = ""  # qué dice ahora, si otra persona lo cambió mientras se capturaba
    ajuste: Ajuste | None = None
    importe: Decimal | None = None


@dataclass(frozen=True)
class _Enviado:
    """Un renglón como lo manda la pantalla: sus tres campos (`c-<pk>`, `u-<pk>` y `tenia-<pk>`),
    leídos una sola vez."""

    pk: int  # con el que lo pintó la pantalla
    escrito: str | None  # lo contado, tal como se escribió; None: su casilla no vino
    unidad_pk: str  # la opción elegida en su selector: vacía, la de Opus
    tenia: str | None  # el campo oculto tal como llegó, para volver a pintarlo
    insumo_pk: int | None  # el insumo que nombra el oculto; None si no se lee
    mostraba: object  # lo que decía (`conteos.lo_que_dice`), o `NO_SE_SABE`

    @classmethod
    def de(cls, enviado, pk: int) -> "_Enviado":
        tenia = enviado.get(f"tenia-{pk}")
        insumo_pk, mostraba = _leer_lo_que_tenia(tenia)
        return cls(
            pk, enviado.get(f"c-{pk}"), enviado.get(f"u-{pk}", ""), tenia, insumo_pk, mostraba
        )

    @property
    def texto(self) -> str:
        return sin_coma_de_miles(self.escrito)

    def cantidad(self) -> Decimal | None:
        """Lo contado; None si está vacío y `ValidationError` si no se lee."""
        return _CONTADO.clean(self.texto)

    def mostraba_de(self, insumo: Insumo):
        """Lo que mostraba, si el oculto es de ese insumo."""
        return self.mostraba if self.insumo_pk == insumo.pk else NO_SE_SABE

    @property
    def tocado(self) -> bool:
        """¿La persona lo cambió? Lo que no se lee también es cambiarlo; sin su casilla, no."""
        if self.escrito is None:
            return False
        try:
            dice = conteos.lo_que_dice(self.cantidad(), enviados.entero(self.unidad_pk))
        except ValidationError:
            return True
        return dice != self.mostraba


@dataclass
class _Escrito:
    """Lo que una persona mandó en un renglón que no se guardó, para volver a pintarlo."""

    contado: str
    unidad: UnidadDeCompra | None
    tenia: str | None
    cambio: bool = False  # no se guardó porque otra persona lo cambió


class _Leido(NamedTuple):
    """Lo capturado en la pantalla, ya leído (`_leer_lo_capturado`)."""

    capturado: dict[RenglonDeConteo, tuple[Decimal | None, UnidadDeCompra | None]]
    mostrado: dict[RenglonDeConteo, conteos.LoQueDice]  # sin los que no se saben
    escritos: dict[int, _Escrito]  # pk del renglón -> lo que mandó, también si no se lee
    errores: list[str]  # lo que no se lee, con el nombre del insumo al frente


def conteo(request, pk):
    """Captura del conteo (mientras se captura y quien lo captura) o sus diferencias. Al capturar,
    cada renglón manda lo que mostraba (`tenia-<renglón>`, `_lo_que_tenia`), también si estaba sin
    contar: lo que la persona no tocó no se reescribe y, si otra cambió o quitó lo mismo, no se
    guarda ni se quita ese renglón y la pantalla vuelve con lo escrito (`_capturar`)."""
    conteo = get_object_or_404(Conteo.objects.select_related("obra"), pk=pk)
    obra = conteo.obra
    edita = acceso.del_conteo(conteo).exigir(request.user, obra)
    if request.method == "POST":
        if not (conteo.estado == EstadoDeConteo.CAPTURANDO and edita):
            raise PermissionDenied
        return _capturar(request, conteo)
    return _pantalla(request, conteo, edita=edita)


def _pantalla(
    request,
    conteo: Conteo,
    *,
    edita: bool,
    escritos: dict[int, _Escrito] | None = None,
    sin_quitar: int | None = None,
):
    """La pantalla del conteo como está ahora. `escritos` ({pk del renglón: lo que se mandó}), al
    volver de un envío: esos renglones conservan lo escrito y lo que mostraban al abrir; el que otra
    persona cambió dice lo de ahora y lo da por mostrado, así que reenviado gana lo escrito.
    `sin_quitar` (pk del renglón): el que no se quitó porque otra lo cambió; también dice lo de
    ahora, y su casilla lo muestra, para que «Guardar» sin escribir nada no lo cambie."""
    obra = conteo.obra
    captura = conteo.estado == EstadoDeConteo.CAPTURANDO and edita
    escritos = escritos or {}
    renglones = list(conteo.renglones.select_related("insumo", "unidad_de_compra"))
    insumos = [r.insumo for r in renglones]
    # Uno ya contado arranca en su unidad, aunque haya dejado de aplicar; uno sin contar, en la
    # última con que se contó; uno que vuelve sin guardarse, en la que se mandó.
    ultimas = unidades.por_omision(insumos, TipoDeDocumento.CONTEO)
    elegidas = {
        r.pk: r.unidad_de_compra if r.contado is not None else ultimas.get(r.insumo_id)
        for r in renglones
    } | {pk: escrito.unidad for pk, escrito in escritos.items()}
    selectores = UnidadesDelConteo(
        renglones=renglones,
        unidades=unidades.por_insumo(insumos),
        elegidas=elegidas,
    )
    enlaces = otra_unidad.enlaces(request, insumos) if captura else {}
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    hechos = {a.insumo_id: a for a in conteo.ajustes.select_related("insumo")}
    importes = conteos.importes(conteo) if ve_costos and hechos else None
    filas = []
    for r in renglones:
        escrito = escritos.get(r.pk)
        fila = _Renglon(
            r,
            selectores[f"u-{r.pk}"],
            enlaces.get(r.insumo_id, ""),
            # Tal cual se guardó: redondeado, guardarlo otra vez lo contaría de nuevo.
            contado=escrito.contado if escrito else exacta(r.contado),
            tenia=escrito.tenia if escrito and not escrito.cambio else _lo_que_tenia(r),
            cambio=_lo_de_ahora(r) if r.pk == sin_quitar or (escrito and escrito.cambio) else "",
            ajuste=hechos.get(r.insumo_id),
        )
        if fila.ajuste and importes is not None:
            fila.importe = importes.por_ajuste[fila.ajuste.pk]
        filas.append(fila)
    por_autorizar = conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    autoriza = por_autorizar and conteos.le_toca_autorizar(request.user, conteo)
    volver, volver_a = _volver(conteo, request.user)
    contexto = {
        "obra": obra,
        "conteo": conteo,
        "volver": volver,
        "volver_a": volver_a,
        "captura": captura,
        "renglones": filas,
        "decimales": _CONTADO.decimal_places,
        "da_de_alta_unidades": any(enlaces.values()),
        "con_diferencia": len(hechos),
        "autoriza": autoriza,
        # Tiene el permiso, pero lo creó, lo contó o lo envió: la pantalla le dice por qué no.
        "es_su_autor": conteos.no_autoriza_por_autor(request.user, conteo),
        "importe": importes.neto if importes is not None else None,
    }
    return render(request, "almacen/conteo.html", contexto)


def agregar_al_conteo(request, pk):
    """Elegir un insumo de la obra (buscándolo con `q`) y agregarlo al conteo."""
    conteo = get_object_or_404(Conteo.objects.select_related("obra"), pk=pk)
    acceso.del_conteo(conteo).exigir(request.user, conteo.obra, envia=True)
    if request.method == "POST":
        insumo = get_object_or_404(
            Insumo, pk=enviados.entero(request.POST.get("insumo")), obra=conteo.obra
        )
        _exigir_que_pase_por_el_almacen(insumo)
        try:
            conteos.agregar(request.user, conteo, insumo)
        except conteos.ConteoRechazado as error:
            messages.error(request, str(error))
        return redirect(f"{conteos.enlace(conteo)}#insumo-{insumo.pk}")
    buscado = enviados.texto(request.GET.get("q")).strip()
    ya = conteo.renglones.values("insumo")
    insumos, hay_mas = _para_elegir(conteo.obra, buscado, sin_estos=ya)
    contexto = {
        "obra": conteo.obra,
        "conteo": conteo,
        "buscado": buscado,
        "insumos": insumos,
        "hay_mas": hay_mas,
        "volver": conteos.enlace(conteo),
    }
    if buscado:
        # Los del conteo que casan, se almacenen o no: un conteo de todo el almacén trae lo que
        # tiene existencia sin mirar su tipo.
        contexto["ya_en_el_conteo"] = que_casan(Insumo.objects.filter(pk__in=ya), buscado).count()
    elif not insumos:
        # Sin buscar se ofrece lo que tiene existencia y no se cuenta: si no queda nada y hay
        # existencias, todas están en el conteo.
        contexto["todo_en_el_conteo"] = bool(libro.existencias(conteo.obra))
    return render(request, "almacen/elegir_insumo.html", contexto)


@require_POST
def descartar_conteo(request, pk):
    conteo = get_object_or_404(Conteo.objects.select_related("obra"), pk=pk)
    acceso.del_conteo(conteo).exigir(request.user, conteo.obra, envia=True)
    try:
        conteos.descartar(conteo)
    except conteos.ConteoRechazado as error:
        messages.error(request, str(error))
        return redirect(conteos.enlace(conteo))
    messages.success(request, f"Se descartó el {conteo}.")
    return redirect(_volver(conteo, request.user)[0])


@require_POST
def autorizar_conteo(request, pk):
    conteo = _conteo_que_resuelve(request.user, pk)
    try:
        conteos.autorizar(request.user, conteo)
    except (ajustes.AjusteRechazado, libro.MovimientoRechazado) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Se autorizó el {conteo}: las existencias ya cambiaron.")
    return redirect(conteos.enlace(conteo))


@require_POST
def rechazar_conteo(request, pk):
    conteo = _conteo_que_resuelve(request.user, pk)
    try:
        conteos.rechazar(request.user, conteo, enviados.texto(request.POST.get("motivo")))
    except ajustes.AjusteRechazado as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Se rechazó el {conteo}.")
    return redirect(conteos.enlace(conteo))


def _lo_que_tenia(r: RenglonDeConteo) -> str:
    """Lo que muestra un renglón, en un solo campo oculto: `insumo:cantidad:pk de la unidad`
    («31:40:7»; en la de Opus, «31:40:»; sin contar, «31::»)."""
    cantidad = exacta(r.contado)
    return f"{r.insumo_id}:{cantidad}:{(r.unidad_de_compra_id or '') if cantidad else ''}"


def _leer_lo_que_tenia(tenia: str | None) -> tuple[int | None, object]:
    """El insumo que nombra un campo oculto (None si no se lee) y lo que mostraba su renglón
    (`conteos.lo_que_dice`): `NO_SE_SABE` si no llegó (una pantalla abierta antes de que existiera)
    o no se lee."""
    partes = (tenia or "").split(":")
    if len(partes) != 3:
        return None, NO_SE_SABE
    insumo_pk, unidad_pk = enviados.entero(partes[0]), enviados.entero(partes[2])
    try:
        cantidad = _CONTADO.clean(partes[1])
    except ValidationError:
        return insumo_pk, NO_SE_SABE
    if partes[2] and unidad_pk is None:
        return insumo_pk, NO_SE_SABE
    return insumo_pk, conteos.lo_que_dice(cantidad, unidad_pk)


def _lo_de_ahora(r: RenglonDeConteo) -> str:
    if r.contado is None:
        return "ahora está sin contar"
    return f"ahora dice {con_sus_decimales(r.contado)} {r.unidad}"


def _los_ya_quitados(
    enviado, conteo: Conteo, renglones: list[RenglonDeConteo]
) -> dict[Insumo, _Enviado]:
    """Los renglones que manda la pantalla y otra persona ya quitó, por su insumo. El renglón ya no
    existe, así que su insumo lo dice el campo oculto con lo que mostraba. Uno que existe en otro
    conteo, o cuyo insumo no es de la obra, no es de los quitados."""
    estan = {r.pk for r in renglones}
    ya_no_estan = {}
    for campo in enviado:
        pk = enviados.entero(campo.removeprefix("tenia-"))
        if pk is None or pk in estan or campo != f"tenia-{pk}":
            continue
        mandado = _Enviado.de(enviado, pk)
        if mandado.insumo_pk is not None:
            ya_no_estan[pk] = mandado
    if not ya_no_estan:
        return {}
    de_otro = set(RenglonDeConteo.objects.filter(pk__in=ya_no_estan).values_list("pk", flat=True))
    insumos = Insumo.objects.filter(obra=conteo.obra_id).in_bulk(
        {mandado.insumo_pk for mandado in ya_no_estan.values()}
    )
    return {
        insumos[mandado.insumo_pk]: mandado
        for pk, mandado in ya_no_estan.items()
        if pk not in de_otro and mandado.insumo_pk in insumos
    }


def _leer_lo_capturado(mandados: dict[RenglonDeConteo, _Enviado]) -> _Leido:
    """Lee la cantidad y la unidad de los renglones que vienen. Una unidad que no se puede elegir en
    el renglón (dejó de aplicar con la pantalla abierta, o no es de su insumo) no se lee como la de
    Opus: es un error, y lo escrito vuelve en ella. No lo es si es la que mostraba y otra persona lo
    contó en otra (así se juzga: sin tocar o en conflicto), ni en un renglón vacío, que no dice
    nada, tampoco su unidad."""
    leido = _Leido({}, {}, {}, [])
    de_cada_insumo = unidades.por_insumo([r.insumo for r in mandados])
    for r, mandado in mandados.items():
        if mandado.escrito is None:
            continue
        mostraba = mandado.mostraba_de(r.insumo)
        cantidad, error = None, ""
        try:
            cantidad = mandado.cantidad()
        except ValidationError:
            error = f"«{mandado.texto}» no es una cantidad."
        elegibles = elegibles_al_reabrir(de_cada_insumo.get(r.insumo_id, []), lo_contado(r))
        unidad = elegibles.get(mandado.unidad_pk)
        if unidad is None and mandado.unidad_pk and (error or cantidad is not None):
            unidad = enviados.elegido(
                UnidadDeCompra.objects.select_related("del_catalogo"), mandado.unidad_pk
            )
            if unidad is None or mostraba in (NO_SE_SABE, None) or mostraba[1] != unidad.pk:
                error = "esa unidad no es del insumo."
        leido.escritos[r.pk] = _Escrito(mandado.escrito, unidad, mandado.tenia)
        if error:
            leido.errores.append(f"{r.insumo.descripcion}: {error}")
            continue
        leido.capturado[r] = (cantidad, unidad)
        if mostraba is not NO_SE_SABE:
            leido.mostrado[r] = mostraba
    return leido


def _capturar(request, conteo: Conteo):
    """Lee lo capturado (`c-<renglón>`, `u-<renglón>` y lo que mostraba, `tenia-<renglón>`, de los
    renglones que vienen) y lo guarda con `conteos.capturar`. Después, con `quitar`, quita ese
    renglón (lo tecleado en él no se lee); con `accion=agregar`, lleva a «Agregar al conteo»; con
    `accion=terminar` y sin errores, lo termina (`conteos.terminar`): se envía a autorizar o, sin
    diferencias, se cierra. Lo que no se lee o no se puede guardar en otro renglón se avisa con los
    mensajes de «Guardar» y no detiene quitar ni agregar.

    Es conflicto que otra persona haya cambiado un renglón que esta cambió o quiso quitar (ese ni se
    guarda ni se quita), o que ya lo haya quitado (no se vuelve a meter; se dice que ya no está).
    Con un conflicto, lo demás se guarda, y lo que se pidió quitar se quita si el conflicto es de
    otro renglón, pero ni se termina el conteo ni se va a agregar: la pantalla vuelve sin redirigir
    (`_pantalla`), para no perder lo escrito, y al oprimir otra vez la acción sigue. Ahí «Se guardó
    lo contado.» sale solo si algo se guardó y nada dio error: con un error se dice el error, como
    sin conflicto, aunque lo demás sí se haya guardado.

    Un renglón que otra persona quitó y volvió a agregar está con otro pk: lo que llega del anterior
    se juzga contra el de ahora."""
    destino = conteos.enlace(conteo)
    renglones = list(conteo.renglones.select_related("insumo", "unidad_de_compra"))
    ya_quitados = _los_ya_quitados(request.POST, conteo, renglones)
    # Lo de uno que quitaron y volvieron a agregar llega con el pk del anterior.
    mandados = {r: ya_quitados.get(r.insumo) or _Enviado.de(request.POST, r.pk) for r in renglones}
    quitar = request.POST.get("quitar")
    quitar_pk = enviados.entero(quitar)
    por_quitar = next((r for r in renglones if quitar_pk in (r.pk, mandados[r].pk)), None)
    if quitar and por_quitar is None and quitar_pk not in {m.pk for m in ya_quitados.values()}:
        raise Http404
    leido = _leer_lo_capturado({r: m for r, m in mandados.items() if r != por_quitar})
    captura = conteos.capturar(request.user, conteo, leido.capturado, leido.mostrado)
    errores = leido.errores + captura.errores
    for error in errores:
        messages.error(request, error)
    estan = {r.insumo for r in renglones}
    ya_no_estan = [
        str(conteos.YaNoEsta(insumo))
        for insumo, mandado in ya_quitados.items()
        if insumo not in estan and (mandado.pk == quitar_pk or mandado.tocado)
    ] + captura.ya_no_estan
    cambiaron, sin_quitar = len(captura.cambiaron), None
    if por_quitar is not None:
        mostraba = mandados[por_quitar].mostraba_de(por_quitar.insumo)
        try:
            juicio = conteos.quitar(request.user, por_quitar, mostrado=mostraba)
        except conteos.YaNoEsta as error:
            ya_no_estan.append(str(error))
        except conteos.ConteoRechazado as error:
            messages.error(request, str(error))
            return redirect(destino)
        else:
            if juicio == Juicio.OTRO_LO_CAMBIO:
                cambiaron, sin_quitar = cambiaron + 1, por_quitar.pk
    for aviso in ya_no_estan:
        messages.warning(request, aviso)
    if cambiaron:
        messages.warning(request, aviso_de_cambios(cambiaron, "renglón"))
    if cambiaron or ya_no_estan:
        if captura.guardo and not errores:
            messages.success(request, _GUARDADO)
        return _pantalla(
            request,
            conteo,
            edita=True,
            escritos=_los_que_no_se_guardaron(leido.escritos, captura),
            sin_quitar=sin_quitar,
        )
    if por_quitar is not None:
        return redirect(destino)
    if request.POST.get("accion") == "agregar":
        return redirect("almacen:agregar_al_conteo", conteo.pk)
    if errores:
        return redirect(destino)
    if request.POST.get("accion") != "terminar":
        messages.success(request, _GUARDADO)
        return redirect(destino)
    try:
        conteos.terminar(request.user, conteo)
    except (ajustes.AjusteRechazado, libro.MovimientoRechazado) as error:
        messages.error(request, str(error))
        return redirect(destino)
    nombre = "inventario inicial" if conteo.inicial else "conteo"
    if conteo.estado == EstadoDeConteo.CERRADO:
        messages.success(request, f"El {nombre} no tuvo diferencias: se cerró sin ajustes.")
    else:
        messages.success(request, f"Se envió el {nombre}. Falta que lo autoricen.")
    return redirect(destino)


def _los_que_no_se_guardaron(
    escritos: dict[int, _Escrito], captura: conteos.Captura
) -> dict[int, _Escrito]:
    """Los renglones que vuelven con lo que se mandó: el que otra persona cambió, el que no se tocó
    y el que dio error. Los guardados, y los que ya decían lo mismo, vuelven como están ahora."""
    vuelven = {}
    for pk, escrito in escritos.items():
        juicio = captura.juicios.get(pk)
        if juicio not in (Juicio.SE_GUARDA, Juicio.YA_LO_DICE):
            vuelven[pk] = replace(escrito, cambio=juicio == Juicio.OTRO_LO_CAMBIO)
    return vuelven


def _fila(usuario, ajuste: Ajuste, importes: dict, *, para_autorizar=True) -> _Ajuste:
    """`importes`: los de quien ve costos (vacío para quien no)."""
    fila = _Ajuste(ajuste, importes.get(ajuste.pk))
    if para_autorizar:
        fila.autoriza = puede(
            usuario, Accion.AUTORIZAR_AJUSTES, ajuste.insumo.obra_id, autor=ajuste.solicitado_por
        )
    return fila


def _los_recientes(consulta) -> tuple[list, bool]:
    """Los primeros `_RECIENTES` de `consulta`, y si tiene más."""
    hallados = list(consulta[: _RECIENTES + 1])
    return hallados[:_RECIENTES], len(hallados) > _RECIENTES


def _para_elegir(obra, buscado: str, *, sin_estos=None) -> tuple[list[Insumo], bool]:
    """Los insumos que se ofrecen para elegir, y si la búsqueda tiene más de los que muestra.

    Sin `buscado`, todos los que tienen existencia; con él, hasta `_TOPE_DE_LA_BUSQUEDA` de los
    que se almacenan y casan. `sin_estos` (pk de insumos) se quitan en la consulta, antes del
    tope: el aviso de «hay más» cuenta solo lo que se puede ofrecer."""
    if not buscado:
        insumos = Insumo.objects.filter(pk__in=libro.existencias(obra))
    else:
        insumos = que_casan(que_se_compran(Insumo.objects.filter(obra=obra)), buscado)
    if sin_estos is not None:
        insumos = insumos.exclude(pk__in=sin_estos)
    insumos = insumos.order_by("descripcion", "clave")
    if not buscado:
        return list(insumos), False
    hallados = list(insumos[: _TOPE_DE_LA_BUSQUEDA + 1])
    return hallados[:_TOPE_DE_LA_BUSQUEDA], len(hallados) > _TOPE_DE_LA_BUSQUEDA


def _exigir_que_pase_por_el_almacen(insumo) -> None:
    """404 para el insumo que no se ajusta ni se cuenta: ninguna pantalla lo ofrece."""
    if not ajustes.pasa_por_el_almacen(insumo):
        raise Http404


def _ajuste_que_resuelve(usuario, pk) -> Ajuste:
    ajuste = get_object_or_404(Ajuste.objects.select_related("insumo__obra"), pk=pk)
    if not puede(
        usuario, Accion.AUTORIZAR_AJUSTES, ajuste.insumo.obra, autor=ajuste.solicitado_por
    ):
        raise PermissionDenied
    return ajuste


def _conteo_que_resuelve(usuario, pk) -> Conteo:
    conteo = get_object_or_404(Conteo.objects.select_related("obra"), pk=pk)
    if conteo.enviado_por is None:  # aún se captura: no hay nada que resolver
        raise PermissionDenied
    if not conteos.le_toca_autorizar(usuario, conteo):
        raise PermissionDenied
    return conteo


def _en_la_bandeja(ajuste: Ajuste) -> str:
    return f"{reverse('almacen:ajustes', args=[ajuste.insumo.obra_id])}#ajuste-{ajuste.pk}"


def _volver(conteo: Conteo, usuario) -> tuple[str, str]:
    """El enlace y el nombre de la pantalla de la familia del conteo. Del inventario inicial,
    quien no abre el almacén (lo autoriza quien autoriza ajustes) regresa a Ajustes: Existencias
    no la abre."""
    familia = acceso.del_conteo(conteo)
    if familia is INVENTARIO_INICIAL and not ALMACEN.abre(usuario, conteo.obra_id):
        familia = AJUSTES
    vista, nombre = _PANTALLA_DE_LA_FAMILIA[familia]
    return reverse(vista, args=[conteo.obra_id]), nombre
