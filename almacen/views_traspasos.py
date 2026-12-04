"""Pantallas de traspasos. Ver: `VER_ALMACEN` o `EDITAR_ALMACEN` en el origen o en el destino.
Enviar: `EDITAR_ALMACEN` en el origen (el destino es cualquier otra obra, aunque no se tenga rol
en ella). Recibir: `EDITAR_ALMACEN` en el destino. Los costos, con `VER_COSTOS` en cualquiera de
las dos."""

from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import BoundField
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from almacen import libro, otra_unidad, topes, traspasos, unidades
from almacen.acceso import ALMACEN, ve_almacen
from almacen.cifras import cifra
from almacen.forms import FormularioDeEnvio, FormularioDeRecepcionDeTraspaso
from almacen.models import RenglonDeTraspaso, TipoDeDocumento, Traspaso
from cuentas.acciones import Accion
from cuentas.permisos import exigir, puede
from obras.models import Obra
from presupuesto.models import Insumo


def lista(request, obra_pk):
    """Los traspasos que la obra envió o le enviaron: primero los que están en tránsito."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = ALMACEN.exigir(request.user, obra)
    todos = list(traspasos.de_la_obra(obra))
    contexto = {
        "obra": obra,
        "en_transito": [t for t in todos if t.en_transito],
        "recibidos": [t for t in todos if not t.en_transito],
        "envia": edita,
    }
    return render(request, "almacen/traspasos.html", contexto)


def enviar(request, obra_pk):
    origen = get_object_or_404(Obra, pk=obra_pk)
    ALMACEN.exigir(request.user, origen, envia=True)
    cantidades = libro.existencias(origen)
    # Al enviar, los campos son los de los insumos que el formulario mostró y no los que hoy
    # tienen existencia: lo capturado de uno que se quedó sin existencia lo rechaza el libro
    # («sale más de la existencia») en vez de perderse en silencio.
    mostrados = _mostrados(request.POST) if request.method == "POST" else cantidades
    insumos = list(
        Insumo.objects.filter(pk__in=mostrados, obra=origen).order_by("descripcion", "clave")
    )
    unidades_por_insumo = unidades.por_insumo(insumos)
    form = FormularioDeEnvio(
        request.POST or None,
        destinos=Obra.objects.exclude(pk=origen.pk),
        insumos=insumos,
        unidades=unidades_por_insumo,
        por_omision=unidades.por_omision(insumos, TipoDeDocumento.ENVIO_DE_TRASPASO),
    )
    if request.method == "POST" and form.is_valid():
        try:
            traspaso = traspasos.enviar(
                request.user,
                origen,
                form.cleaned_data["destino"],
                form.por_enviar(),
                nota=form.cleaned_data["nota"],
            )
        except (traspasos.TraspasoRechazado, libro.MovimientoRechazado) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{traspaso} enviado a {traspaso.destino}.")
            return redirect(_liga_desde(traspaso, traspaso.origen))
    enlaces = otra_unidad.enlaces(request, insumos)
    filas = [
        _fila(
            insumo,
            cantidad,
            unidad,
            existencia=cantidades.get(insumo.pk, Decimal(0)),
            suyas=unidades_por_insumo.get(insumo.pk, []),
            otra=enlaces[insumo.pk],
        )
        for insumo, cantidad, unidad in form.filas()
    ]
    contexto = {
        "obra": origen,
        "form": form,
        "filas": filas,
        "da_de_alta_unidades": any(enlaces.values()),
    }
    return render(request, "almacen/enviar_traspaso.html", contexto)


@dataclass
class _Fila:
    """Un insumo del envío: su existencia, su tope (el libro no deja sacar más) y lo que acepta el
    libro, contra lo que avisa, en cada unidad y en la que se dé de alta (`molde`), sus campos y
    «Otra unidad…» (vacío si no da de alta unidades)."""

    insumo: Insumo
    en_unidades: list[topes.EnUnidad]
    molde: topes.Molde
    cantidad: BoundField
    unidad: BoundField
    otra_unidad: str


def _fila(insumo, cantidad, unidad, *, existencia, suyas, otra) -> _Fila:
    en_unidades, molde = topes.contra_la_existencia(
        insumo, suyas, existencia, decimales=cantidad.field.decimal_places
    )
    return _Fila(insumo, en_unidades, molde, cantidad, unidad, otra)


def _mostrados(datos) -> set[int]:
    """Los insumos (pk) cuyos campos `cantidad-<pk>` trae el envío: los que el formulario
    mostró."""
    prefijo = "cantidad-"
    return {
        int(nombre.removeprefix(prefijo))
        for nombre in datos
        if nombre.startswith(prefijo) and nombre.removeprefix(prefijo).isdigit()
    }


@dataclass
class _Renglon:
    renglon: RenglonDeTraspaso
    enviada: str
    en_opus: str  # lo enviado en unidad de Opus, si se envió en una unidad de compra
    recibida: str
    faltante: str
    fuera_de_presupuestos: bool
    costo_unitario: Decimal | None = None  # por unidad de Opus
    importe: Decimal | None = None  # de lo enviado


def traspaso(request, pk):
    elegido = _traspaso(pk)
    if not (ve_almacen(request.user, elegido.origen) or ve_almacen(request.user, elegido.destino)):
        raise PermissionDenied
    contexto = {
        "obra": _obra_de_la_liga(request, elegido),
        "traspaso": elegido,
        "renglones": _renglones(request.user, elegido),
        "recibe": elegido.en_transito
        and puede(request.user, Accion.EDITAR_ALMACEN, elegido.destino),
    }
    return render(request, "almacen/traspaso.html", contexto)


def recibir(request, pk):
    elegido = _traspaso(pk)
    exigir(request.user, Accion.EDITAR_ALMACEN, elegido.destino)
    if not elegido.en_transito:
        messages.info(request, f"El {elegido} ya se recibió.")
        return redirect(_liga_desde(elegido, elegido.destino))
    renglones = _renglones(request.user, elegido)
    form = FormularioDeRecepcionDeTraspaso(
        request.POST or None, renglones=[r.renglon for r in renglones]
    )
    if request.method == "POST" and form.is_valid():
        try:
            traspasos.recibir(
                request.user, elegido, form.recibidas(), nota=form.cleaned_data["nota"]
            )
        except (traspasos.TraspasoRechazado, libro.MovimientoRechazado) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{elegido} recibido en {elegido.destino}.")
            return redirect(_liga_desde(elegido, elegido.destino))
    filas = [(r, form.campo(r.renglon)) for r in renglones]
    contexto = {"traspaso": elegido, "form": form, "filas": filas}
    return render(request, "almacen/recibir_traspaso.html", contexto)


def _obra_de_la_liga(request, elegido: Traspaso) -> Obra | None:
    """La obra que la liga trae en `?obra=`, si es el origen o el destino del traspaso: la de la
    lista de donde se viene, que el menú pinta si el usuario la ve. Sin ella, ninguna, y el menú
    toma su respaldo (`config.navegacion`). La ponen `_liga_desde`, la liga de cada traspaso en
    `_traspaso_en_lista.html` y la miga de `recibir_traspaso.html`."""
    pk = request.GET.get("obra")
    return next((o for o in (elegido.origen, elegido.destino) if str(o.pk) == pk), None)


def _liga_desde(elegido: Traspaso, obra: Obra) -> str:
    """La liga al traspaso desde `obra`, una de sus dos: la lleva en `?obra=`, que lee
    `_obra_de_la_liga`."""
    return f"{reverse('almacen:traspaso', args=[elegido.pk])}?obra={obra.pk}"


def _traspaso(pk) -> Traspaso:
    return get_object_or_404(
        Traspaso.objects.select_related("origen", "destino", "enviado_por", "recibido_por"), pk=pk
    )


def _renglones(usuario, elegido: Traspaso) -> list[_Renglon]:
    ve_costos = puede(usuario, Accion.VER_COSTOS, elegido.origen) or puede(
        usuario, Accion.VER_COSTOS, elegido.destino
    )
    fuera = traspasos.fuera_de_presupuestos(elegido)
    filas = []
    for renglon in traspasos.renglones(elegido):
        fila = _Renglon(
            renglon,
            enviada=cifra(renglon.enviada),
            en_opus="" if renglon.su_unidad.es_de_opus else cifra(renglon.salida.cantidad),
            recibida=cifra(renglon.recibida) if renglon.recibida else "",
            faltante=cifra(renglon.faltante) if renglon.faltante else "",
            fuera_de_presupuestos=renglon.pk in fuera,
        )
        if ve_costos:
            fila.costo_unitario = renglon.salida.costo_unitario
            fila.importe = renglon.salida.cantidad * renglon.salida.costo_unitario
        filas.append(fila)
    return filas
