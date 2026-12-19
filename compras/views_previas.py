"""Pantallas de compras previas a la fecha de corte.

Quién las abre y quién descarga la plantilla, la sube, captura, corrige y quita:
`compras.acceso.COMPRAS_PREVIAS` (la abre quien abre los pedidos; la edita quien edita pedidos y
ve costos, porque se captura el precio). Precios e importes solo llegan a la plantilla de quien
puede `VER_COSTOS`. Quien la abre sin editarla la consulta sin formulario; si envía algo, 403.

Capturar pide primero la clave del insumo (`?clave=`, por GET, sin JavaScript) y con ella pinta el
formulario con el selector de unidad de ese insumo (`almacen/_selector_de_unidad.html`): la de
Opus, las unidades de compra que le aplican y, para quien da de alta unidades, «Otra unidad…»,
con la ventana; al cambiar de unidad, el almacén convierte la cantidad y el precio. Corregir lo
pinta con el insumo de la compra (o con otro, con `?clave=`). Arranca en la última unidad con que
se capturaron compras previas del insumo en la obra (`almacen.unidades.por_omision`); al
corregir, en la capturada, rotulada si dejó de aplicar (`almacen.forms.selector_al_reabrir`).

La captura nueva se guarda una sola vez (ADR 0032): su formulario lleva el token del registro común
(`cuentas.doble_envio`), la marca de enviar una vez y el script del botón; el segundo envío del
mismo formulario lleva a la lista de la obra con un mensaje informativo. Corregir y la carga por
plantilla no lo llevan: corregir escribe sobre la misma compra y la carga se hace una vez por obra.
"""

from dataclasses import dataclass, replace
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from almacen import otra_unidad, unidades
from almacen.cifras import exacta
from almacen.models import TipoDeDocumento
from compras import previas
from compras.acceso import COMPRAS_PREVIAS
from compras.forms import (
    FormularioDeArchivoDePrevias,
    FormularioDeCompraPrevia,
    FormularioDeCompraPreviaNueva,
    FormularioDeInsumoDePrevia,
)
from compras.models import CompraPrevia
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto.agrupar import Grupo
from presupuesto.models import Insumo
from presupuesto.por_partida import por_partida_y_lote

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def lista(request, obra_pk):
    """Las compras previas de la obra y, mientras no haya ninguna, la carga de la plantilla."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = COMPRAS_PREVIAS.exigir(request.user, obra, envia=request.method == "POST")
    form, errores = None, []
    if edita and not previas.ya_se_cargaron(obra):
        form = FormularioDeArchivoDePrevias(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if form is None:  # ya se cargaron: no hay plantilla que subir
            raise PermissionDenied
        if form.is_valid():
            try:
                cargadas = previas.cargar(request.user, obra, form.cleaned_data["archivo"])
            except previas.ArchivoConErrores as error:
                errores = error.errores
                # La carga revisó con la fecha de corte que la obra tenía ya tomada, que pudo
                # cambiar mientras se leía el archivo: la página dice la misma que sus errores.
                obra.refresh_from_db(fields=["fecha_de_corte"])
            else:
                messages.success(request, f"Se cargaron {len(cargadas)} compras previas.")
                return redirect("compras:previas", obra_pk=obra.pk)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    compras = list(previas.de(obra))
    contexto = {
        "obra": obra,
        "edita": edita,
        "form": form,
        "errores": errores,
        "cuantas": len(compras),
        "grupos": _grupos(compras, ve_costos),
        # Los montos ni siquiera llegan a la plantilla de quien no debe verlos.
        "total": sum((c.importe for c in compras), 0) if ve_costos else None,
        "columnas": 4 + (2 if ve_costos else 0) + (1 if edita else 0),
        "despues": 1 if edita else 0,  # las acciones, tras el importe
    }
    return render(request, "compras/previas.html", contexto)


def plantilla(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    COMPRAS_PREVIAS.exigir(request.user, obra, envia=True)
    respuesta = HttpResponse(previas.plantilla(obra), content_type=XLSX)
    nombre = f"compras-previas-{slugify(obra.nombre)}.xlsx"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta


def nueva(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    COMPRAS_PREVIAS.exigir(request.user, obra, envia=True)
    return _captura(request, obra, None)


def compra(request, pk):
    elegida = get_object_or_404(CompraPrevia.objects.select_related("obra"), pk=pk)
    COMPRAS_PREVIAS.exigir(request.user, elegida.obra, envia=True)
    return _captura(request, elegida.obra, elegida)


@require_POST
def quitar(request, pk):
    elegida = get_object_or_404(CompraPrevia.objects.select_related("obra", "insumo"), pk=pk)
    COMPRAS_PREVIAS.exigir(request.user, elegida.obra, envia=True)
    previas.quitar(request.user, elegida)
    messages.success(request, f"Compra previa de {elegida.insumo.descripcion} quitada.")
    return redirect("compras:previas", obra_pk=elegida.obra_id)


def _captura(request, obra, elegida: CompraPrevia | None):
    """Captura una compra previa nueva (`elegida` None) o corrige `elegida`. Solo la captura
    nueva se protege contra el doble envío (ADR 0032): después del permiso y antes de elegir el
    insumo y de validar, pregunta al registro común por su token; si el formulario ya se envió,
    lleva a la lista con el mensaje, sin validar nada más. Corregir escribe sobre la misma compra y
    no lleva token."""
    nueva = elegida is None
    envia = request.method == "POST"
    respuesta = _preguntar(request, obra) if nueva and envia else None
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _ya_enviada(request, obra)
    catalogo = previas.Catalogo.de(obra)
    eleccion = _eleccion(request, catalogo, elegida)
    contexto = {"obra": obra, "compra": elegida}
    if eleccion.insumo is None:
        contexto["eleccion"] = eleccion.form
        return _pintada(request, obra, nueva, contexto)
    insumo = eleccion.insumo
    retirada = None
    if elegida and elegida.partida and catalogo.con_nombre(elegida.partida) is None:
        retirada = elegida.partida
    # La que se corrige, si sigue en su insumo.
    capturada = elegida if elegida and elegida.insumo_id == insumo.pk else None
    clase_de_form = FormularioDeCompraPreviaNueva if nueva else FormularioDeCompraPrevia
    form = clase_de_form(
        request.POST or None,
        insumo=insumo,
        unidades=catalogo.unidades.get(insumo.pk, []),
        partidas=catalogo.partidas,
        retirada=retirada,
        capturada=capturada,
        initial=_inicial(elegida, capturada, insumo),
    )
    if isinstance(respuesta, doble_envio.Caduco):
        form.add_error(None, str(respuesta))
    elif envia and form.is_valid():
        try:
            guardada = previas.guardar(
                request.user,
                obra,
                form.datos(),
                elegida,
                catalogo=catalogo,
                token=form.cleaned_data.get("token"),
            )
        except doble_envio.YaSeEnvio:
            return _ya_enviada(request, obra)
        except doble_envio.Caduco as caduco:
            form.add_error(None, str(caduco))
        except previas.CompraRechazada as error:
            # La cantidad y el precio, bajo su campo; lo demás, con los generales.
            for e in error.errores:
                form.add_error(e.campo or None, e.mensaje)
        else:
            hecho = "corregida" if elegida else "capturada"
            messages.success(request, f"Compra previa de {guardada.insumo.descripcion} {hecho}.")
            return redirect("compras:previas", obra_pk=obra.pk)
    contexto |= {
        "insumo": insumo,
        "form": form,
        # La captura nueva: su formulario lleva el token, la marca de enviar una vez y el script.
        "protegida": nueva,
        "otra_unidad": otra_unidad.enlaces(request, [insumo])[insumo.pk],
        "otro_insumo": f"{request.path}?clave=",
        # A los que el selector convierte al cambiar de unidad: los de la regla de las dos.
        "decimales": previas.DECIMALES_DE_LA_CANTIDAD,
        "decimales_del_precio": previas.DECIMALES_DEL_PRECIO,
    }
    return _pintada(request, obra, nueva, contexto)


_OTRA_COMPRA_PREVIA = (
    "no se capturó otra compra previa. Para capturar otra, abre el formulario de nuevo."
)


def _preguntar(request, obra):
    """Lo que contesta el registro común por el token de la captura nueva de `obra`."""
    return doble_envio.preguntar(request.POST.get("token"), previas.formulario_de_la_nueva(obra))


def _ya_enviada(request, obra):
    """El segundo envío de la captura nueva: a la lista de la obra, con el mensaje informativo."""
    doble_envio.informar(request, _OTRA_COMPRA_PREVIA)
    return redirect("compras:previas", obra_pk=obra.pk)


def _pintada(request, obra, nueva: bool, contexto: dict):
    """La pantalla de captura, salvo que la captura nueva que llegó ya se haya enviado (otro envío
    del mismo formulario terminó mientras tanto): antes de mostrar un rechazo se vuelve a
    preguntar, y el mensaje le gana."""
    envia = request.method == "POST"
    if nueva and envia and isinstance(_preguntar(request, obra), doble_envio.YaSeEnvio):
        return _ya_enviada(request, obra)
    return render(request, "compras/compra_previa.html", contexto)


@dataclass(frozen=True)
class _Eleccion:
    """El insumo de la captura o, mientras no lo haya, el formulario para elegirlo por su clave
    (`form`, con el rechazo si la que trae no sirve)."""

    insumo: Insumo | None = None
    form: FormularioDeInsumoDePrevia | None = None


def _eleccion(request, catalogo: previas.Catalogo, elegida: CompraPrevia | None) -> _Eleccion:
    """El insumo sale de `?clave=` y, al corregir sin ella, es el de la compra: de él salen las
    unidades que se ofrecen, por eso se elige antes que lo demás."""
    if "clave" not in request.GET and elegida is not None:
        return _Eleccion(insumo=elegida.insumo)
    if not request.GET.get("clave", "").strip():
        return _Eleccion(form=FormularioDeInsumoDePrevia())
    form = FormularioDeInsumoDePrevia(request.GET)
    if form.is_valid():
        try:
            return _Eleccion(insumo=previas.insumo_por_clave(catalogo, form.cleaned_data["clave"]))
        except previas.CompraRechazada as error:
            for e in error.errores:
                form.add_error("clave", e.mensaje)
    return _Eleccion(form=form)


def _inicial(compra: CompraPrevia | None, capturada: CompraPrevia | None, insumo) -> dict:
    """Con qué arranca el formulario: al corregir `compra`, lo capturado (cantidad y precio como se
    escriben en el campo: «200», no «2E+2»). La unidad, la de `capturada`, la compra si sigue en
    su insumo, aunque haya dejado de aplicar; si no, la última con que se capturaron compras
    previas del insumo en la obra (sin ninguna, la de Opus)."""
    if capturada is not None:
        inicial = {"unidad": str(capturada.unidad_de_compra_id or "")}
    else:
        arranca = unidades.por_omision([insumo], TipoDeDocumento.COMPRA_PREVIA).get(insumo.pk)
        inicial = {"unidad": str(arranca.pk) if arranca else ""}
    if compra is None:
        return inicial
    return {
        **inicial,
        "cantidad": Decimal(exacta(compra.cantidad)),
        "precio": Decimal(exacta(compra.precio)),
        "fecha": compra.fecha,
        "proveedor": compra.proveedor.nombre if compra.proveedor else "",
        "referencia": compra.referencia,
        "partida": str(compra.partida_id or ""),
    }


def _grupos(compras: list[CompraPrevia], ve_costos: bool) -> list[Grupo]:
    """Las compras por presupuesto › partida › lote (el de la compra, no el de hoy de la partida),
    con `presupuesto.por_partida`: los presupuestos en su orden y, en cada uno, las partidas en el
    del árbol con sus lotes en el suyo; lo retirado al final de todo, rotulado. La banda de la
    partida lleva el nombre del presupuesto. Lo que no se carga a ninguna partida, en un grupo
    final, sin subgrupos. Dentro de cada lote, por fecha, como llegan.

    Solo a quien ve costos: el subtotal de cada partida y, si se parte en más de un lote, el de
    cada lote."""
    vistas = [_vista(c, ve_costos) for c in compras]
    grupos = []
    for grupo in por_partida_y_lote(
        [v for v in vistas if v["compra"].partida is not None],
        partida=lambda v: v["compra"].partida,
        lote=lambda v: v["compra"].lote,
    ):
        partes = len(grupo.subgrupos) > 1
        subgrupos = tuple(
            replace(lote, subtotal=_subtotal(lote.filas) if ve_costos and partes else None)
            for lote in grupo.subgrupos
        )
        presupuesto = grupo.filas[0]["compra"].partida.presupuesto
        grupos.append(
            replace(
                grupo,
                etiqueta=f"{presupuesto} · {grupo.etiqueta}",
                subtotal=_subtotal(grupo.filas) if ve_costos else None,
                subgrupos=subgrupos,
            )
        )
    sin_partida = [v for v in vistas if v["compra"].partida is None]
    if sin_partida:
        subtotal = _subtotal(sin_partida) if ve_costos else None
        grupos.append(Grupo(None, previas.A_NIVEL_OBRA, sin_partida, subtotal))
    return grupos


def _subtotal(vistas: list[dict]):
    return sum((v["importe"] for v in vistas), 0)


def _vista(compra: CompraPrevia, ve_costos: bool) -> dict:
    return {
        "compra": compra,
        "precio": compra.precio if ve_costos else None,
        "importe": compra.importe if ve_costos else None,
    }
