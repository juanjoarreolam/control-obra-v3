"""Pantallas de traspasos, que van de un almacén a otro: el permiso basta en una de las obras que
surte cada uno (`traspasos.sus_obras`).

La lista y el envío se piden desde una obra, la de la dirección, y exigen el permiso en ella:
`VER_ALMACEN` o `EDITAR_ALMACEN` para la lista y `EDITAR_ALMACEN` para enviar, a cualquier otro
almacén aunque no se tenga rol en él. Ver un traspaso: en cualquiera de las obras de los dos lados.
Recibirlo: `EDITAR_ALMACEN` en una de las del destino. Los costos, con `VER_COSTOS` en cualquiera de
las de los dos.

El traspaso y su recepción van por una obra que quien los pide abra (`acceso.su_obra`): la de
`?obra=`, que ponen las ligas (`traspasos.enlace`), o la primera suya, las del destino antes. Esa es
la del menú y a la que se regresa."""

from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.forms import BoundField
from django.shortcuts import get_object_or_404, redirect, render

from almacen import almacenes, libro, otra_unidad, topes, traspasos, unidades
from almacen.acceso import ALMACEN, puede_en_alguna, su_obra
from almacen.cifras import cifra
from almacen.forms import FormularioDeEnvio, FormularioDeRecepcionDeTraspaso
from almacen.models import RenglonDeTraspaso, TipoDeDocumento, Traspaso
from cuentas import doble_envio, enviados
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from obras.familias import Regla
from obras.models import Obra
from presupuesto.models import Insumo


def lista(request, obra_pk):
    """Los que envió o le enviaron al almacén de la obra: primero los que están en tránsito."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = ALMACEN.exigir(request.user, obra)
    todos = list(traspasos.del_almacen_de(obra))
    contexto = {
        "obra": obra,
        "almacen": almacenes.de(obra),
        "a_quien_surte": almacenes.a_quien_surte(obra),
        "en_transito": [t for t in todos if t.en_transito],
        "recibidos": [t for t in todos if not t.en_transito],
        "envia": edita,
    }
    return render(request, "almacen/traspasos.html", contexto)


def enviar(request, obra_pk):
    """Envía un traspaso desde `origen`. Su formulario lleva el token del registro común (ADR
    0032): después del permiso, la pantalla pregunta por él antes que por la existencia y por los
    insumos que el formulario mostró; si ya se envió, lleva al traspaso del primer envío con el
    mensaje, sin validar nada más. Sin token, con uno ilegible o con el de otro formulario, se
    vuelve a pintar con «caducó» entre los errores. Un rechazo se vuelve a pintar con el mismo
    token y lo capturado, salvo que para entonces el formulario ya se haya enviado: un rechazo
    nunca le gana al mensaje."""
    origen = get_object_or_404(Obra, pk=obra_pk)
    ALMACEN.exigir(request.user, origen, envia=True)
    token = request.POST.get("token")
    formulario = traspasos.formulario_del_envio(origen)
    respuesta = doble_envio.preguntar(token, formulario) if request.method == "POST" else None
    if isinstance(respuesta, doble_envio.YaSeEnvio):
        return _al_traspaso_ya_enviado(request, respuesta, origen)
    cantidades = libro.existencias(origen)
    # Al enviar, los campos son los de los insumos que el formulario mostró y no los que hoy
    # tienen existencia: lo capturado de uno que se quedó sin existencia lo rechaza el libro
    # («sale más de la existencia») en vez de perderse en silencio.
    mostrados = _mostrados(request.POST) if request.method == "POST" else cantidades
    # Vale la ficha de cualquiera de las obras del almacén: la clave la pudo comprar otra, y una
    # pantalla abierta antes manda la que la representaba entonces.
    insumos = list(
        almacenes.todas_las_fichas(origen)
        .filter(pk__in=mostrados)
        .order_by("descripcion", "clave", "pk")
    )
    unidades_por_insumo = unidades.por_insumo(insumos)
    form = FormularioDeEnvio(
        request.POST or None,
        destinos=almacenes.los_demas(origen),
        insumos=insumos,
        unidades=unidades_por_insumo,
        por_omision=unidades.por_omision(insumos, TipoDeDocumento.ENVIO_DE_TRASPASO),
    )
    if request.method == "POST":
        valido = form.is_valid()
        if isinstance(respuesta, doble_envio.Caduco):
            form.add_error(None, doble_envio.CADUCO)
        elif valido:
            try:
                traspaso = traspasos.enviar(
                    request.user,
                    origen,
                    form.destino(),
                    form.por_enviar(),
                    nota=form.cleaned_data["nota"],
                    token=form.cleaned_data["token"],
                )
            except doble_envio.YaSeEnvio as ya:
                return _al_traspaso_ya_enviado(request, ya, origen)
            except doble_envio.Caduco as caduco:
                form.add_error(None, str(caduco))
            except (traspasos.TraspasoRechazado, libro.MovimientoRechazado) as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"{traspaso} enviado a {traspaso.almacen_de_destino}.")
                return redirect(traspasos.enlace(traspaso.pk, origen))
        # Antes de volver a pintar el rechazo: si otro envío del mismo formulario terminó mientras
        # tanto, el mensaje le gana.
        ya = doble_envio.preguntar(token, formulario)
        if isinstance(ya, doble_envio.YaSeEnvio):
            return _al_traspaso_ya_enviado(request, ya, origen)
        cantidades = libro.existencias_de(insumos)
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
        "almacen_comun": almacenes.de(origen) if almacenes.comparte(origen) else None,
        "form": form,
        "filas": filas,
        "da_de_alta_unidades": any(enlaces.values()),
    }
    return render(request, "almacen/enviar_traspaso.html", contexto)


def _al_traspaso_ya_enviado(request, ya: doble_envio.YaSeEnvio, origen: Obra):
    """El segundo envío del formulario: el mensaje informativo y el traspaso que envió el
    primero, visto desde `origen`."""
    doble_envio.informar(
        request, "no se envió otro traspaso. Para enviar otro, abre el formulario de nuevo."
    )
    return redirect(traspasos.enlace(ya.registrado, origen))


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
    return set(enviados.enteros(n.removeprefix(prefijo) for n in datos if n.startswith(prefijo)))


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
    del_origen, del_destino = traspasos.sus_obras(elegido)
    obra = _por_que_obra(request, ALMACEN.quien_abre, [*del_destino, *del_origen])
    recibe_en = _la_suya(request, ALMACEN.quien_edita, del_destino)
    renglones = _renglones(request.user, elegido, [*del_origen, *del_destino])
    contexto = {
        "obra": obra,
        "traspaso": elegido,
        # La lista de cada lado, por una obra que la abra; sin ninguna, la que guarda el traspaso.
        "del_origen": _la_suya(request, ALMACEN.quien_abre, del_origen) or elegido.origen,
        "del_destino": _la_suya(request, ALMACEN.quien_abre, del_destino) or elegido.destino,
        "presupuestan": _presupuestan(del_destino),
        "renglones": renglones,
        # Con faltante, la nota de recepción es el motivo (`traspasos.recibir`).
        "con_faltante": any(r.renglon.faltante for r in renglones),
        "recibir": traspasos.enlace_para_recibirlo(elegido, recibe_en)
        if elegido.en_transito and recibe_en
        else "",
    }
    return render(request, "almacen/traspaso.html", contexto)


def recibir(request, pk):
    elegido = _traspaso(pk)
    del_origen, del_destino = traspasos.sus_obras(elegido)
    obra = _por_que_obra(request, ALMACEN.quien_edita, del_destino)
    if not elegido.en_transito:
        messages.info(request, f"El {elegido} ya se recibió.")
        return redirect(traspasos.enlace(elegido.pk, obra))
    renglones = _renglones(request.user, elegido, [*del_origen, *del_destino])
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
            messages.success(request, f"{elegido} recibido en {elegido.almacen_de_destino}.")
            return redirect(traspasos.enlace(elegido.pk, obra))
    filas = [(r, form.campo(r.renglon)) for r in renglones]
    contexto = {
        "obra": obra,
        "traspaso": elegido,
        "presupuestan": _presupuestan(del_destino),
        "form": form,
        "filas": filas,
    }
    return render(request, "almacen/recibir_traspaso.html", contexto)


def _la_suya(request, regla: Regla, obras: list[Obra]) -> Obra | None:
    """Por cuál de `obras` va quien lo pide: la de `?obra=`, si es una de ellas y ahí vale
    `regla`; si no, la primera donde vale. None si en ninguna."""
    return su_obra(request.user, regla, obras, pedida=enviados.entero(request.GET.get("obra")))


def _por_que_obra(request, regla: Regla, obras: list[Obra]) -> Obra:
    """`_la_suya`; 403 si no hay ninguna."""
    if (obra := _la_suya(request, regla, obras)) is None:
        raise PermissionDenied
    return obra


def _presupuestan(del_destino: list[Obra]) -> str:
    """Las obras cuyos presupuestos no llevan lo que se señala, por nombre."""
    return en_lista(sorted(obra.nombre for obra in del_destino))


def _traspaso(pk) -> Traspaso:
    return get_object_or_404(
        Traspaso.objects.select_related(
            "origen__en_su_almacen__almacen",
            "destino__en_su_almacen__almacen",
            "enviado_por",
            "recibido_por",
        ),
        pk=pk,
    )


def _renglones(usuario, elegido: Traspaso, obras: list[Obra]) -> list[_Renglon]:
    """`obras`: las de sus dos almacenes; con ver costos en una, van sus costos."""
    ve_costos = puede_en_alguna(usuario, Accion.VER_COSTOS, obras)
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
