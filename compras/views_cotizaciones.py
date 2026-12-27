"""Pantallas de proveedores, cotizaciones y comparativo, pensadas para el celular de compras.

Quién abre la lista y el comparativo, y quién elige proveedor y ve el enlace a pedir
cotización: `compras.acceso.PEDIDOS`. Quién captura y corrige una cotización:
`compras.acceso.COTIZACIONES` (la abre quien abre los pedidos; la edita quien edita pedidos y ve
costos, porque capturar un precio es verlo); quien la abre sin editarla la consulta sin
formulario y, si envía algo, 403. Los proveedores son de todas las obras: los ve quien abra los
pedidos en alguna obra y los da de alta y los edita quien los edite en alguna, o el administrador
con «Subir facturas» (`compras.acceso.exigir_proveedores`). Su ficha dice si está validado (ADR
0033); solo el administrador lo valida o le quita la validación, que saca de la app sus
comprobantes, y solo él cambia o quita el RFC de uno validado, con una confirmación antes de
guardar que dice cuántos comprobantes saldrán; el de uno sin validar lo cambia quien lo edita.
Precios y costo de Opus son montos: solo llegan a la plantilla de quien puede `VER_COSTOS`
(`_vista`), y a quien no puede, las ofertas le salen por nombre del proveedor y no de la más
barata a la más cara.

Al capturar y al corregir, cada insumo se cotiza en la de Opus o en una unidad de compra que le
aplica, con el selector de unidad y «Otra unidad…» (`almacen/_selector_de_unidad.html`, con la
ventana para quien da de alta unidades; al cambiar de unidad, el almacén convierte el precio).
Arranca en la unidad de compra de lo que se pide, si aún le aplica (si no, en la de Opus), o en la
ya capturada al corregir, rotulada si ya no aplica (`almacen.forms.selector_al_reabrir`): la
cotización ni lee ni anota la unidad por omisión. Los artículos de la bolsa van en su unidad.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from django.contrib import messages
from django.db.models import Count
from django.forms import BoundField
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from almacen import otra_unidad, unidades
from almacen.cifras import equivale, exacta
from compras import comparativo, comprometido, cotizaciones, proveedores
from compras.acceso import (
    COTIZACIONES,
    PEDIDOS,
    SUBEN_FACTURAS,
    abre_la_requisicion,
    exigir_proveedores,
    exigir_que_suba_facturas,
)
from compras.forms import FormularioDeCotizacion, FormularioDeProveedor, clave_del_item
from compras.models import ArticuloDeLaBolsa, Cotizacion, Proveedor
from cuentas import enlaces, enviados
from cuentas.acciones import Accion
from cuentas.lo_mostrado import Cambiaron
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto.models import Insumo

# Proveedores.


def lista_de_proveedores(request):
    edita = exigir_proveedores(request.user, envia=request.method == "POST")
    siguiente = enlaces.siguiente(request)
    form = FormularioDeProveedor(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            proveedor = proveedores.dar_de_alta(
                request.user,
                form.cleaned_data["nombre"],
                correo=form.cleaned_data["correo"],
                rfc=form.cleaned_data["rfc"],
            )
        except proveedores.ProveedorRechazado as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{proveedor} dado de alta.")
            if siguiente:
                return redirect(enlaces.con(siguiente, proveedor=proveedor.pk))
            return redirect("compras:proveedores")
    contexto = {
        "proveedores": proveedores.todos(),
        "form": form if edita else None,
        "siguiente": siguiente,
    }
    return render(request, "compras/proveedores.html", contexto)


def proveedor(request, pk):
    """La ficha del proveedor: sus datos, para quien los edita, y su validación. El RFC de uno
    validado solo lo cambia o lo quita el administrador (la facultad «Subir facturas»): a quien
    edita pedidos le sale deshabilitado, con la razón (`rfc_fijo`), y lo que mande a mano con
    otro RFC se rechaza en el campo; el nombre y el correo sí los guarda. Al administrador,
    cambiarlo o quitarlo no se guarda sin confirmar (`proveedores.PideConfirmar`): la ficha vuelve
    con la confirmación, que dice que pierde la validación y cuántos de sus comprobantes salen de
    la app, y lleva lo capturado para enviarlo otra vez con `confirmar`. Las reglas de siempre del
    nombre, del RFC y de las facturas ligadas o con pagos rechazan antes de pedirla. Si lo validan
    entre abrir la ficha y enviarla, la ficha ya llega con el RFC fijo, y si lo validan mientras se
    guarda, `proveedores.cambiar` lo lee validado: se rechaza igual. Guarda solo lo que cambió
    quien la envía; si otra persona cambió el mismo dato mientras tanto, no guarda nada y dice lo
    que dice ahora."""
    elegido = get_object_or_404(Proveedor, pk=pk)
    exigir_proveedores(request.user, envia=True)
    valida = SUBEN_FACTURAS.en_alguna(request.user)
    form = FormularioDeProveedor(
        request.POST or None,
        initial={"nombre": elegido.nombre, "correo": elegido.correo, "rfc": elegido.rfc},
        rfc_fijo=elegido.rfc if elegido.validado and not valida else None,
    )
    confirmacion = ""
    if request.method == "POST" and form.is_valid():
        try:
            salieron = proveedores.cambiar(
                request.user,
                elegido,
                form.cleaned_data["nombre"],
                correo=form.cleaned_data["correo"],
                rfc=form.cleaned_data["rfc"],
                confirmado=bool(request.POST.get("confirmar")),
                puede_cambiar_el_rfc=valida,
                mostrado=form.lo_mostrado(),
            )
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        except proveedores.PideConfirmar as falta:
            confirmacion = _antes_de_cambiar_el_rfc(elegido, falta.saldrian)
        except proveedores.ProveedorRechazado as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{elegido} guardado.")
            if salieron is not None:
                messages.warning(request, _al_perder_la_validacion(elegido, salieron))
            return redirect("compras:proveedores")
    contexto = {
        "proveedor": elegido,
        "form": form,
        "valida": valida,
        "confirmacion": confirmacion,
    }
    return render(request, "compras/proveedor.html", contexto)


def _antes_de_cambiar_el_rfc(proveedor: Proveedor, saldrian: int) -> str:
    """La confirmación de cambiar o quitar el RFC de `proveedor`, validado, al administrador (el
    único que lo cambia), con cuántos comprobantes saldrían."""
    pide = (
        f"Cambiar el RFC le quita la validación a «{proveedor}» y sus comprobantes salen de la "
        "app. Vuelven si el administrador lo valida de nuevo."
    )
    if not saldrian:
        return f"{pide} No tiene comprobantes en la app."
    if saldrian == 1:
        return f"{pide} Saldrá de la app 1 comprobante."
    return f"{pide} Saldrán de la app {saldrian} comprobantes."


def _al_perder_la_validacion(proveedor: Proveedor, salieron: int) -> str:
    """El aviso al administrador de que `proveedor` perdió la validación al cambiar su RFC, con
    cuántos comprobantes salieron."""
    if not salieron:
        return (
            f"«{proveedor}» perdió la validación; no tenía comprobantes en la app. Sus "
            "comprobantes llegan si lo validas de nuevo."
        )
    vuelven = "vuelve" if salieron == 1 else "vuelven"
    return (
        f"«{proveedor}» perdió la validación y {proveedores.salieron_de_la_app(salieron)}: "
        f"{vuelven} si lo validas de nuevo."
    )


@require_POST
def validar_proveedor(request, pk):
    """El administrador (la facultad de subir facturas) valida al proveedor para todas las
    empresas (`proveedores.validar`), desde su ficha o desde el pie de la bandeja de facturas, y
    vuelve a donde lo pidió (`siguiente` en lo que envía; sin él, a la ficha). 403 a cualquier
    otro. Validar a uno ya validado no cambia nada y lo dice; a uno sin RFC se rechaza con su
    motivo. No se protege contra el doble envío (ADR 0032): fija un valor."""
    exigir_que_suba_facturas(request.user)
    elegido = get_object_or_404(Proveedor, pk=pk)
    try:
        validado = proveedores.validar(request.user, elegido)
    except proveedores.ProveedorRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        if validado:
            messages.success(
                request,
                f"Validaste a «{elegido}»: desde la próxima corrida del script llegan sus "
                "comprobantes de las empresas que le emitieron pedidos.",
            )
        else:
            messages.info(request, f"«{elegido}» ya estaba validado.")
    de_vuelta = enlaces.interno(request.POST.get("siguiente", ""))
    return redirect(de_vuelta or reverse("compras:proveedor", args=[elegido.pk]))


def quitar_la_validacion(request, pk):
    """El administrador (la facultad de subir facturas) le quita la validación al proveedor para
    todas las empresas (`proveedores.quitar_la_validacion`). Abrirla muestra la confirmación, que
    dice cuántos comprobantes saldrán de la app y advierte, sin contarlo, que lo subido a mano que
    no esté en el equipo del script no regresará solo: la app no sabe qué se subió a mano.
    Enviarla la quita y vuelve a la ficha; con facturas ligadas, o con pagos que las nombran, se
    rechaza con su motivo. 403 a cualquier otro, al abrirla y al enviarla. No se protege contra el
    doble envío (ADR 0032): quita algo, y el segundo envío encuentra que ya no está validado y lo
    dice."""
    exigir_que_suba_facturas(request.user)
    elegido = get_object_or_404(Proveedor, pk=pk)
    ficha = reverse("compras:proveedor", args=[elegido.pk])
    if request.method != "POST":
        if not elegido.validado:
            messages.info(request, _YA_NO_ESTA_VALIDADO.format(elegido))
            return redirect(ficha)
        cuantos = proveedores.comprobantes(elegido).count()
        contexto = {"proveedor": elegido, "confirmacion": _antes_de_quitar(elegido, cuantos)}
        return render(request, "compras/quitar_la_validacion.html", contexto)
    try:
        salieron = proveedores.quitar_la_validacion(request.user, elegido)
    except proveedores.ProveedorRechazado as rechazo:
        messages.error(request, str(rechazo))
    else:
        if salieron is None:
            messages.info(request, _YA_NO_ESTA_VALIDADO.format(elegido))
        else:
            cuantos = proveedores.salieron_de_la_app(salieron)
            messages.success(request, f"Quitaste la validación a «{elegido}»: {cuantos}.")
    return redirect(ficha)


_YA_NO_ESTA_VALIDADO = "«{}» ya no está validado."


def _antes_de_quitar(proveedor: Proveedor, cuantos: int) -> str:
    """La confirmación de quitarle la validación a `proveedor`, con `cuantos` comprobantes en la
    app. Lo subido a mano no se cuenta: la app no lo sabe."""
    if not cuantos:
        return f"No hay comprobantes de «{proveedor}» en la app: solo pierde la validación."
    if cuantos == 1:
        saldran = "Saldrá de la app 1 comprobante"
    else:
        saldran = f"Saldrán de la app {cuantos} comprobantes"
    return (
        f"{saldran} de «{proveedor}». Los que estén en el equipo del script vuelven a resguardo; "
        "lo que se subió a mano y no esté ahí no regresará solo."
    )


# Cotizaciones.


_ULTIMAS = 50


def lista_de_cotizaciones(request, obra_pk):
    """Lo por pedir de la obra con lo que ya se cotizó de cada cosa, y las últimas cotizaciones,
    con cuántas hay en total."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = PEDIDOS.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    de_la_obra = Cotizacion.objects.filter(obra=obra)
    capturadas = (
        de_la_obra.select_related("proveedor", "capturada_por")
        .annotate(precios=Count("renglones"))
        # Con GROUP BY, Django no aplica `Meta.ordering`: sin esto serían 50 cualesquiera.
        .order_by("-fecha", "-pk")
    )
    contexto = {
        "obra": obra,
        # Pide cotización y arma el pedido de lo que ya tiene proveedor.
        "edita": edita,
        "captura": COTIZACIONES.edita(request.user, obra),
        "pendientes": [_vista(r, ve_costos) for r in comparativo.por_cotizar(obra)],
        "capturadas": capturadas[:_ULTIMAS],
        "cuantas_capturadas": de_la_obra.count(),
    }
    return render(request, "compras/cotizaciones.html", contexto)


def nueva_cotizacion(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    COTIZACIONES.exigir(request.user, obra, envia=True)
    pendientes = comparativo.por_cotizar(obra)
    inicial = {"fecha": timezone.localdate(), "proveedor": request.GET.get("proveedor")}
    form = _formulario(request, pendientes, inicial)
    if request.method == "POST" and form.is_valid():
        try:
            cotizacion = cotizaciones.capturar(
                request.user,
                obra,
                form.cleaned_data["proveedor"],
                form.precios(),
                fecha=form.cleaned_data["fecha"],
                condiciones=form.condiciones(),
            )
        except cotizaciones.CotizacionRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Cotización de {cotizacion.proveedor} capturada.")
            return redirect("compras:cotizaciones", obra_pk=obra.pk)
    renglones = _renglones_del_formulario(request, obra, form, pendientes)
    contexto = {
        "obra": obra,
        "form": form,
        "renglones": renglones,
        "con_la_ventana": any(r.otra_unidad for r in renglones),
        "aqui": request.get_full_path(),
    }
    return render(request, "compras/nueva_cotizacion.html", contexto)


def cotizacion(request, pk):
    """Lo que ofreció el proveedor y, a quien edita la cotización, el formulario para corregirla."""
    elegida = get_object_or_404(
        Cotizacion.objects.select_related("obra", "proveedor", "capturada_por"), pk=pk
    )
    obra = elegida.obra
    edita = COTIZACIONES.exigir(request.user, obra, envia=request.method == "POST")
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    renglones = list(elegida.renglones.select_related("insumo", "articulo", "unidad_de_compra"))
    # El proveedor que se acaba de dar de alta desde «Dar de alta otro proveedor».
    recien = request.GET.get("proveedor")
    form = None
    if edita:
        capturados = list(comparativo.de_varios(obra, [r.item for r in renglones]).values())
        ya = {(type(c.item), c.item.pk) for c in capturados}
        pendientes = capturados + [
            c for c in comparativo.por_cotizar(obra) if (type(c.item), c.item.pk) not in ya
        ]
        inicial = FormularioDeCotizacion.iniciales(elegida)
        if recien:
            inicial["proveedor"] = recien
        for r in renglones:
            clave = clave_del_item(r.item)
            # Como se escribe en el campo: «100», no «1E+2».
            inicial[f"precio-{clave}"] = Decimal(exacta(r.precio))
            inicial[f"unidad-{clave}"] = str(r.unidad_de_compra_id or "")
        en_la_cotizacion = {r.insumo_id: r for r in renglones if r.insumo_id}
        form = _formulario(request, pendientes, inicial, en_la_cotizacion)
        if request.method == "POST" and form.is_valid():
            try:
                cotizaciones.corregir(
                    request.user,
                    elegida,
                    form.precios(),
                    proveedor=form.cleaned_data["proveedor"],
                    fecha=form.cleaned_data["fecha"],
                    condiciones=form.condiciones(),
                )
            except cotizaciones.CotizacionRechazada as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Cotización corregida.")
                return redirect("compras:cotizacion", pk=elegida.pk)
    por_corregir = (
        _renglones_del_formulario(request, obra, form, pendientes) if form is not None else []
    )
    contexto = {
        "cotizacion": elegida,
        "precios": [
            {
                "nombre": f"{r.articulo.folio} · {r.articulo.descripcion}"
                if r.articulo_id
                else r.insumo.descripcion,
                "url": reverse("compras:comparativo_de_articulo", args=[r.articulo_id])
                if r.articulo_id
                else reverse("compras:comparativo_de_insumo", args=[r.insumo_id]),
                "unidad": r.unidad,
                "precio": r.precio if ve_costos else None,
                "costo_de_opus": r.su_unidad.costo_desde_opus(r.insumo.costo)
                if ve_costos and r.insumo
                else None,
            }
            for r in renglones
        ],
        "form": form,
        "renglones": por_corregir,
        "con_la_ventana": any(r.otra_unidad for r in por_corregir),
        "corrige": form is not None and bool(form.errors or recien),
        "aqui": request.get_full_path(),
    }
    return render(request, "compras/cotizacion.html", contexto)


# Comparativo.


def comparativo_de_insumo(request, insumo_pk):
    insumo = get_object_or_404(Insumo.objects.select_related("obra"), pk=insumo_pk)
    return _comparativo(request, insumo)


def comparativo_de_articulo(request, pk):
    articulo = get_object_or_404(ArticuloDeLaBolsa.objects.select_related("obra"), pk=pk)
    return _comparativo(request, articulo)


def _comparativo(request, item):
    obra = item.obra
    elige = PEDIDOS.exigir(request.user, obra, envia=request.method == "POST")
    if request.method == "POST":
        elegido = enviados.elegido(Proveedor.objects, request.POST.get("proveedor"))
        try:
            if elegido is None:
                raise comparativo.EleccionRechazada("Elige un proveedor.")
            comparativo.elegir(request.user, item, elegido)
        except comparativo.EleccionRechazada as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{elegido} elegido.")
        return redirect(request.path)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    resultado = comparativo.de(item)
    contexto = {
        "obra": obra,
        "c": _vista(resultado, ve_costos),
        # El folio de cada requisición liga solo si quien mira la abre; si no, va como texto,
        # como el de la bolsa.
        "abiertas": set()
        if resultado.es_de_la_bolsa
        else las_que_abre(request.user, [r.requisicion for r in resultado.por_pedir]),
        "elige": elige,
        "captura": COTIZACIONES.edita(request.user, obra),
        "ve_costos": ve_costos,
    }
    return render(request, "compras/comparativo.html", contexto)


# Apoyo.


def las_que_abre(usuario, requisiciones) -> set[int]:
    """Los pk de las `requisiciones` que `usuario` abre (`compras.acceso`), una pregunta por
    requisición: su folio liga a ella; el de las demás va como texto. Sin consultas: pregunta con
    los ids de la obra y del autor, y los roles ya se leyeron en la petición (#702)."""
    distintas = {q.pk: q for q in requisiciones}
    return {pk for pk, q in distintas.items() if abre_la_requisicion(usuario, q)}


@dataclass(frozen=True)
class _OfertaVisible:
    proveedor: Proveedor
    cotizacion: Cotizacion
    fecha: object
    unidad: str
    equivale: str  # «1 kilo = 0.02 bulto», si en el comparativo hay otra unidad que se llama igual
    elegida: bool
    vencida: bool  # su cotización pasó su vigencia; se puede elegir igual
    # Montos: None para quien no puede ver costos.
    precio: Decimal | None
    costo_de_opus: Decimal | None
    precio_comparable: Decimal | None
    importe: Decimal | None
    diferencia: Decimal | None


@dataclass(frozen=True)
class _ComparativoVisible:
    item: object
    es_de_la_bolsa: bool
    url: str
    unidad: str
    cantidad: Decimal
    por_pedir: list
    ofertas: list[_OfertaVisible]
    elegida: _OfertaVisible | None
    elegida_a_mano: bool
    costo_de_opus: Decimal | None  # monto


def _vista(resultado: comparativo.Comparativo, ve_costos: bool) -> _ComparativoVisible:
    """El comparativo con los montos solo si quien lo ve puede ver costos. A quien no, las ofertas
    le salen por nombre del proveedor, sin distinguir mayúsculas ni acentos, y no de la más barata
    a la más cara, como las trae `comparativo`: el orden también dice cuál cotizó más barato (ADR
    0002). Por aquí pasan el comparativo de un insumo o artículo, lo por cotizar de la obra, el
    formulario de captura y «Cotizaciones de este insumo» del pedido."""
    en_su_orden = resultado.ofertas
    if not ve_costos:
        en_su_orden = sorted(
            en_su_orden, key=lambda o: (unidades.normalizado(o.proveedor.nombre), o.proveedor.pk)
        )
    factores = defaultdict(set)  # los de cada nombre de unidad que el comparativo pone lado a lado
    for con_unidad in (resultado, *resultado.ofertas):
        factores[unidades.normalizado(con_unidad.unidad)].add(con_unidad.factor)
    ofertas = [
        _OfertaVisible(
            proveedor=o.proveedor,
            cotizacion=o.cotizacion,
            fecha=o.fecha,
            unidad=o.unidad,
            equivale=equivale(o.unidad, o.factor, resultado.item.unidad)
            if len(factores[unidades.normalizado(o.unidad)]) > 1
            else "",
            elegida=o == resultado.elegida,
            vencida=o.vencida,
            precio=o.precio if ve_costos else None,
            costo_de_opus=o.costo_de_opus if ve_costos else None,
            precio_comparable=o.precio_comparable if ve_costos else None,
            importe=o.importe if ve_costos else None,
            diferencia=o.diferencia if ve_costos else None,
        )
        for o in en_su_orden
    ]
    return _ComparativoVisible(
        item=resultado.item,
        es_de_la_bolsa=resultado.es_de_la_bolsa,
        url=url_del_comparativo(resultado.item),
        unidad=resultado.unidad,
        cantidad=resultado.cantidad,
        por_pedir=resultado.por_pedir,
        ofertas=ofertas,
        elegida=next((o for o in ofertas if o.elegida), None),
        elegida_a_mano=resultado.elegida_a_mano,
        costo_de_opus=resultado.costo_de_opus if ve_costos else None,
    )


# La pantalla del comparativo de un item, por el campo con que lo apuntan una cotización y una
# elección (`comprometido.Item.llave`).
_COMPARATIVO_POR_LLAVE = {
    "insumo": "compras:comparativo_de_insumo",
    "articulo": "compras:comparativo_de_articulo",
}


def url_del_comparativo(item) -> str:
    """La URL del comparativo de un item (un insumo o un artículo de la bolsa)."""
    ((campo, fila),) = comprometido.item(item).llave.items()
    return reverse(_COMPARATIVO_POR_LLAVE[campo], args=[fila.pk])


def _formulario(request, pendientes, inicial, capturados=None) -> FormularioDeCotizacion:
    insumos = [c.item for c in pendientes if not c.es_de_la_bolsa]
    por_insumo = unidades.por_insumo(insumos)
    items = []
    for c in pendientes:
        propuesta = None
        if not c.es_de_la_bolsa:
            # La que ya no le aplica no está entre las suyas: arranca en la de Opus.
            propuesta = next(
                (u for u in por_insumo.get(c.item.pk, []) if u.pk == c.unidad_de_compra_id), None
            )
        items.append((c.item, propuesta))
    return FormularioDeCotizacion(
        request.POST or None,
        initial=inicial,
        proveedores=proveedores.todos(),
        items=items,
        unidades_por_insumo=por_insumo,
        capturados=capturados,
    )


class _Renglon(NamedTuple):
    """Un item del formulario: su comparativo visible, la clave de sus campos (`i<pk>` o
    `a<pk>`), el campo de precio, el de unidad (None en la bolsa) y «Otra unidad…» (la página
    de unidades del insumo, de vuelta aquí; vacía en la bolsa o si no da de alta unidades)."""

    c: _ComparativoVisible
    clave: str
    precio: BoundField
    unidad: BoundField | None
    otra_unidad: str


def _renglones_del_formulario(request, obra, form, pendientes) -> list[_Renglon]:
    """Los renglones en el orden del formulario."""
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    renglones = list(zip(pendientes, form.renglones(), strict=True))
    insumos = [item for _, (item, _, unidad) in renglones if unidad is not None]
    enlaces = otra_unidad.enlaces(request, insumos)
    return [
        _Renglon(
            _vista(c, ve_costos),
            clave_del_item(item),
            precio,
            unidad,
            enlaces[item.pk] if unidad is not None else "",
        )
        for c, (item, precio, unidad) in renglones
    ]
