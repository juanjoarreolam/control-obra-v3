"""Pantallas de traspasos. Lista y envío: con `VER_ALMACEN` o `EDITAR_ALMACEN` (el envío, con
`EDITAR_ALMACEN`) en la obra desde la que se entra; el destino es cualquier otro almacén, aunque no
se tenga rol en ninguna de sus obras. Por traspaso, basta el permiso en alguna de las obras que
surte el almacén (`acceso.desde_cual`): verlo, `VER_ALMACEN` o `EDITAR_ALMACEN` en una de cualquiera
de los dos; recibirlo, `EDITAR_ALMACEN` en una del destino; los costos, `VER_COSTOS` en una de
cualquiera de los dos."""

from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.forms import BoundField
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from almacen import acceso, almacenes, libro, otra_unidad, topes, traspasos, unidades
from almacen.acceso import ALMACEN, VEN_COSTOS
from almacen.almacenes import Surtido
from almacen.cifras import cifra
from almacen.forms import FormularioDeEnvio, FormularioDeRecepcionDeTraspaso
from almacen.models import Almacen, RenglonDeTraspaso, TipoDeDocumento, Traspaso
from cuentas import doble_envio, enviados
from cuentas.listas import en_lista
from obras.models import Obra
from presupuesto.models import Insumo


@dataclass
class _EnLista:
    """Un traspaso en la lista de una obra: `sale`, si lo envió su almacén."""

    traspaso: Traspaso
    origen: Surtido
    destino: Surtido
    sale: bool


def lista(request, obra_pk):
    """Los traspasos que envió o recibe el almacén de la obra: primero los que están en tránsito."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = ALMACEN.exigir(request.user, obra)
    todos = list(traspasos.de_la_obra(obra))
    lados = almacenes.surtidos({pk for t in todos for pk in (t.origen_id, t.destino_id)})
    filas = [
        _EnLista(
            t,
            lados[t.origen_id],
            lados[t.destino_id],
            sale=obra in lados[t.origen_id].obras,
        )
        for t in todos
    ]
    comun = almacenes.comun(obra)
    contexto = {
        "obra": obra,
        "almacen_comun": comun,
        "a_otro": _a_otro(comun),
        "en_transito": [f for f in filas if f.traspaso.en_transito],
        "recibidos": [f for f in filas if not f.traspaso.en_transito],
        "envia": edita,
        # Quien no comparte ni trata con quien comparte no nota que hay almacenes.
        "entre_almacenes": any(lado.comun for lado in lados.values()),
    }
    return render(request, "almacen/traspasos.html", contexto)


def enviar(request, obra_pk):
    """Envía un traspaso del almacén de `origen`, de todo lo que hay en él, a otro. Su formulario
    lleva el token del registro común (ADR 0032): después del permiso, la pantalla pregunta por
    él antes que por la existencia y por los insumos que el formulario mostró; si ya se envió,
    lleva al traspaso del primer envío con el mensaje, sin validar nada más. Sin token, con uno
    ilegible o con el de otro formulario, se vuelve a pintar con «caducó» entre los errores. Un
    rechazo se vuelve a pintar con el mismo token y lo capturado, salvo que para entonces el
    formulario ya se haya enviado: un rechazo nunca le gana al mensaje."""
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
    insumos = list(
        Insumo.objects.filter(pk__in=mostrados, obra__in=almacenes.obras_del_de(origen))
        .select_related("obra")
        .order_by("descripcion", "clave")
    )
    unidades_por_insumo = unidades.por_insumo(insumos)
    form = FormularioDeEnvio(
        request.POST or None,
        destinos=almacenes.otros(origen),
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
                    form.cleaned_data["destino"],
                    form.por_enviar(),
                    nota=form.cleaned_data["nota"],
                    surtia=form.surtia,
                    token=form.cleaned_data["token"],
                )
            except doble_envio.YaSeEnvio as ya:
                return _al_traspaso_ya_enviado(request, ya, origen)
            except doble_envio.Caduco as caduco:
                form.add_error(None, str(caduco))
            except (traspasos.TraspasoRechazado, libro.MovimientoRechazado) as error:
                form.add_error(None, str(error))
                # El destino pudo cambiar después de leer el formulario.
                form.ofrecer(almacenes.otros(origen))
            else:
                _, destino = _lados(traspaso)
                messages.success(request, f"{traspaso} enviado a {destino}.")
                return redirect(_liga_desde(traspaso.pk, origen))
        # Antes de volver a pintar el rechazo: si otro envío del mismo formulario terminó mientras
        # tanto, el mensaje le gana.
        ya = doble_envio.preguntar(token, formulario)
        if isinstance(ya, doble_envio.YaSeEnvio):
            return _al_traspaso_ya_enviado(request, ya, origen)
    cantidades = _por_insumo(cantidades, insumos)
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
    comun = almacenes.comun(origen)
    contexto = {
        "obra": origen,
        "almacen_comun": comun,
        "a_otro": _a_otro(comun),
        "las_que_surte": en_lista([o.nombre for o in almacenes.obras(comun)]) if comun else "",
        "form": form,
        "filas": filas,
        "da_de_alta_unidades": any(enlaces.values()),
    }
    return render(request, "almacen/enviar_traspaso.html", contexto)


def _a_otro(comun: Almacen | None) -> str:
    """A dónde se dice que envía una obra, según `almacenes.comun`: quien no comparte almacén no
    nota que hay almacenes."""
    return "otro almacén" if comun else "otra obra"


def _por_insumo(existencias: dict[int, Decimal], insumos: list[Insumo]) -> dict[int, Decimal]:
    """`existencias` (`libro.existencias`) con las llaves de `insumos`: en un almacén común, el que
    representa a una clave pudo cambiar desde que se abrió la pantalla."""
    if all(insumo.pk in existencias for insumo in insumos):
        return existencias
    claves = Insumo.objects.filter(pk__in=existencias).values_list("clave", "pk")
    hay = {clave: existencias[pk] for clave, pk in claves}
    return {insumo.pk: hay.get(insumo.clave, Decimal(0)) for insumo in insumos}


def _al_traspaso_ya_enviado(request, ya: doble_envio.YaSeEnvio, origen: Obra):
    """El segundo envío del formulario: el mensaje informativo y el traspaso que envió el
    primero, visto desde `origen`."""
    doble_envio.informar(
        request, "no se envió otro traspaso. Para enviar otro, abre el formulario de nuevo."
    )
    return redirect(_liga_desde(ya.registrado, origen))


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
    lados = [elegido.destino, elegido.origen]
    pedida = request.GET.get("obra")
    obra = acceso.exigir_desde_cual(ALMACEN.quien_abre, request.user, lados, pedida)
    origen, destino = _lados(elegido)
    renglones = _renglones(request.user, elegido)
    recibe = None
    if elegido.en_transito:
        recibe = acceso.desde_cual(ALMACEN.quien_edita, request.user, lados[:1], pedida)
    contexto = {
        "obra": obra,
        "traspaso": elegido,
        "origen": origen,
        "destino": destino,
        "lista_del_origen": _su_lista(request.user, origen, obra),
        "lista_del_destino": _su_lista(request.user, destino, obra),
        "renglones": renglones,
        # Con faltante, la nota de recepción es el motivo (`traspasos.recibir`).
        "con_faltante": any(r.renglon.faltante for r in renglones),
        "recibir": recibe and traspasos.enlace_para_recibir(elegido.pk, destino, recibe),
    }
    return render(request, "almacen/traspaso.html", contexto)


def recibir(request, pk):
    elegido = _traspaso(pk)
    obra = acceso.exigir_desde_cual(
        ALMACEN.quien_edita, request.user, [elegido.destino], request.GET.get("obra")
    )
    if not elegido.en_transito:
        messages.info(request, f"El {elegido} ya se recibió.")
        return redirect(_liga_desde(elegido.pk, obra))
    origen, destino = _lados(elegido)
    entre_almacenes = origen.comun or destino.comun
    renglones = _renglones(request.user, elegido)
    form = FormularioDeRecepcionDeTraspaso(
        request.POST or None,
        renglones=[r.renglon for r in renglones],
        entre_almacenes=entre_almacenes,
    )
    if request.method == "POST" and form.is_valid():
        try:
            traspasos.recibir(
                request.user, elegido, form.recibidas(), nota=form.cleaned_data["nota"]
            )
        except (traspasos.TraspasoRechazado, libro.MovimientoRechazado) as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"{elegido} recibido en {destino}.")
            return redirect(_liga_desde(elegido.pk, obra))
    contexto = {
        "obra": obra,
        "traspaso": elegido,
        "origen": origen,
        "destino": destino,
        "entre_almacenes": entre_almacenes,
        "form": form,
        "filas": [(r, form.campo(r.renglon)) for r in renglones],
    }
    return render(request, "almacen/recibir_traspaso.html", contexto)


def _lados(elegido: Traspaso) -> tuple[Surtido, Surtido]:
    """Su origen y su destino, cada uno con las obras que surte."""
    lados = almacenes.surtidos([elegido.origen_id, elegido.destino_id])
    return lados[elegido.origen_id], lados[elegido.destino_id]


def _su_lista(usuario, lado: Surtido, mira: Obra) -> Obra:
    """La obra de `lado` cuya lista de traspasos se liga: desde la que se mira, si es de ese lado;
    si no, la primera donde la abre."""
    if mira in lado.obras:
        return mira
    if not lado.comun:
        return lado.obras[0]
    return acceso.desde_cual(ALMACEN.quien_abre, usuario, [lado.almacen]) or lado.obras[0]


def _liga_desde(traspaso_pk: int, obra: Obra) -> str:
    """La liga al traspaso vista desde `obra`, una de las de sus dos almacenes: la lleva en
    `?obra=`, la de la lista de donde se viene, que es la que pinta el menú."""
    return f"{reverse('almacen:traspaso', args=[traspaso_pk])}?obra={obra.pk}"


def _traspaso(pk) -> Traspaso:
    return get_object_or_404(
        Traspaso.objects.select_related("origen", "destino", "enviado_por", "recibido_por"), pk=pk
    )


def _renglones(usuario, elegido: Traspaso) -> list[_Renglon]:
    ve_costos = any(
        acceso.en_el_almacen(VEN_COSTOS, usuario, lado)
        for lado in (elegido.origen, elegido.destino)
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
