"""Pantallas de proveedores, cotizaciones y comparativo, pensadas para el celular de compras.

Quién abre la lista y el comparativo, y quién elige proveedor y ve el enlace a pedir
cotización: `compras.acceso.PEDIDOS`. Quién captura y corrige una cotización:
`compras.acceso.COTIZACIONES` (la abre quien abre los pedidos; la edita quien edita pedidos y ve
costos, porque capturar un precio es verlo); quien la abre sin editarla la consulta sin
formulario y, si envía algo, 403. Los proveedores son de todas las obras: los ve quien abra los
pedidos en alguna obra y los da de alta y los edita quien los edite en alguna, o el administrador
con «Subir facturas» (`compras.acceso.exigir_proveedores`). Precios y costo de Opus son montos:
solo llegan a la plantilla de quien puede `VER_COSTOS` (`_vista`).

Al capturar y al corregir, cada insumo se cotiza en la de Opus o en una unidad de compra que le
aplica, con el selector de unidad y «Otra unidad…» (`almacen/_selector_de_unidad.html`, con la
ventana para quien da de alta unidades; al cambiar de unidad, el almacén convierte el precio).
Arranca en la unidad de compra de lo que se pide, si aún le aplica (si no, en la de Opus), o en la
ya capturada al corregir, rotulada si ya no aplica (`almacen.forms.selector_al_reabrir`): la
cotización ni lee ni anota la unidad por omisión. Los artículos de la bolsa van en su unidad.
"""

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
from almacen.cifras import exacta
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
from compras.models import ArticuloDeLaBolsa, Cotizacion, Proveedor, TipoDeComprobante
from cuentas import enlaces, enviados
from cuentas.acciones import Accion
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
            return redirect(siguiente or reverse("compras:proveedores"))
    contexto = {
        "proveedores": proveedores.todos(),
        "form": form if edita else None,
        "siguiente": siguiente,
    }
    return render(request, "compras/proveedores.html", contexto)


def proveedor(request, pk):
    elegido = get_object_or_404(Proveedor, pk=pk)
    exigir_proveedores(request.user, envia=True)
    form = FormularioDeProveedor(
        request.POST or None,
        initial={"nombre": elegido.nombre, "correo": elegido.correo, "rfc": elegido.rfc},
    )
    if request.method == "POST" and form.is_valid():
        anterior = elegido.rfc
        try:
            ocultos = proveedores.cambiar(
                request.user,
                elegido,
                form.cleaned_data["nombre"],
                correo=form.cleaned_data["correo"],
                rfc=form.cleaned_data["rfc"],
            )
        except proveedores.ProveedorRechazado as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{elegido} guardado.")
            if any(ocultos.values()):
                messages.warning(request, _mensaje_de_los_ocultos(ocultos, anterior))
            return redirect("compras:proveedores")
    contexto = {
        "proveedor": elegido,
        "form": form,
        "valida": SUBEN_FACTURAS.en_alguna(request.user),
    }
    return render(request, "compras/proveedor.html", contexto)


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


# Cómo dice el mensaje cada tipo de comprobante que deja de mostrarse: uno y varios.
_UNO_Y_VARIOS = {
    TipoDeComprobante.FACTURA: ("factura", "facturas"),
    TipoDeComprobante.EGRESO: ("egreso", "egresos"),
    TipoDeComprobante.COMPLEMENTO_DE_PAGO: ("complemento de pago", "complementos de pago"),
}


def _mensaje_de_los_ocultos(ocultos: dict[TipoDeComprobante, int], rfc: str) -> str:
    """«3 facturas, 2 egresos y 1 complemento de pago del RFC … dejan de mostrarse…»: cada tipo
    que haya, en el orden de `TipoDeComprobante`; en singular si es uno solo."""
    partes = []
    for tipo in TipoDeComprobante:
        uno, varios = _UNO_Y_VARIOS[tipo]
        if n := ocultos[tipo]:
            partes.append(f"{n} {uno if n == 1 else varios}")
    cuales = partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"
    n = "" if sum(ocultos.values()) == 1 else "n"
    return (
        f"{cuales} del RFC {rfc} deja{n} de mostrarse en la bandeja de facturas: vuelve{n} en "
        "cuanto un proveedor tenga ese RFC."
    )


# Cotizaciones.


def lista_de_cotizaciones(request, obra_pk):
    """Lo por pedir de la obra con lo que ya se cotizó de cada cosa, y las cotizaciones."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    pide_cotizacion = PEDIDOS.exigir(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    capturadas = (
        Cotizacion.objects.filter(obra=obra)
        .select_related("proveedor", "capturada_por")
        .annotate(precios=Count("renglones"))
        # Con GROUP BY, Django no aplica `Meta.ordering`: sin esto serían 50 cualesquiera.
        .order_by("-fecha", "-pk")
    )
    contexto = {
        "obra": obra,
        "pide_cotizacion": pide_cotizacion,
        "captura": COTIZACIONES.edita(request.user, obra),
        "pendientes": [_vista(r, ve_costos) for r in comparativo.por_cotizar(obra)],
        "capturadas": capturadas[:50],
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
    form = None
    if edita:
        capturados = list(comparativo.de_varios(obra, [r.item for r in renglones]).values())
        ya = {(type(c.item), c.item.pk) for c in capturados}
        pendientes = capturados + [
            c for c in comparativo.por_cotizar(obra) if (type(c.item), c.item.pk) not in ya
        ]
        inicial = FormularioDeCotizacion.iniciales(elegida)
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
    """El comparativo con los montos solo si quien lo ve puede ver costos."""
    ofertas = [
        _OfertaVisible(
            proveedor=o.proveedor,
            cotizacion=o.cotizacion,
            fecha=o.fecha,
            unidad=o.unidad,
            elegida=o == resultado.elegida,
            vencida=o.vencida,
            precio=o.precio if ve_costos else None,
            costo_de_opus=o.costo_de_opus if ve_costos else None,
            precio_comparable=o.precio_comparable if ve_costos else None,
            importe=o.importe if ve_costos else None,
            diferencia=o.diferencia if ve_costos else None,
        )
        for o in resultado.ofertas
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
