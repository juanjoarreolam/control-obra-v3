"""Traspasos de material de un almacén a otro, en dos pasos y sin autorización.

    enviar(quien, origen, destino, [PorEnviar(insumo, cantidad, unidad=None)], nota="",
           surtia=None, token=None) -> Traspaso  # sale del origen al costo promedio. `origen`: la
                                               # obra desde la que se envía; `destino`: el almacén
    cambio_el_destino(destino, surtia) -> str  # el rechazo si ya no surte a las obras que se vieron
    formulario_del_envio(origen) -> Formulario # el suyo en el registro común del doble envío
    recibir(quien, traspaso, {renglon: cantidad}, nota="")   # entra al destino a ese costo; si
                                               # llegó menos, la nota es el motivo y se avisa
    llego_menos(renglon, cantidad) -> bool     # la regla del faltante, también del formulario
    POR_QUE_LLEGO_MENOS                        # el rechazo sin el motivo
    enlace_para_recibir(traspaso_pk, destino, obra) -> str  # la pantalla, vista desde `obra`
    de_la_obra(obra) -> QuerySet[Traspaso]     # los que envió o le enviaron a su almacén
    en_transito(obra) -> QuerySet[Traspaso]    # de esos, los que aún no se reciben
    renglones(traspaso) -> [RenglonDeTraspaso] # con `faltante` (enviada - recibida)
    fuera_de_presupuestos(traspaso) -> {renglon_pk}   # las que ninguna obra del destino
                                               # presupuesta
    TraspasoRechazado                          # mensaje para el usuario

**De un almacén a otro** (ADR 0038). El origen y el destino son almacenes, cada uno con las obras
que surte; entre dos obras del mismo no hay nada que mover. Envía quien edita el almacén en la obra
desde la que entra, y puede enviar todo lo que hay en él, también lo que compró otra obra; recibe
quien lo edita en alguna del destino. Lo recibido entra a la existencia común, sin ser de ninguna
obra. Si entre que se eligió el destino y se envió, el destino cambió de obras, se quedó sin
ninguna o pasó a ser el que surte al origen, el envío se rechaza: no va a donde no se quiso. El
traspaso guarda la obra desde la que se envió (`enviado_desde`), que no cambia de almacén mientras
va en tránsito (`almacenes.con_traspaso_en_camino`): los del origen se siguen enterando.

**Enviar** registra una salida del libro por renglón (sin partida y sin obra) y deja el
traspaso en tránsito; nunca rebasa la existencia (si la cubre salvo el residuo de convertir, se la
lleva toda, como una salida). Su formulario lleva el token del registro común de formularios ya
enviados (`cuentas.doble_envio`, ADR 0032): es «el traspaso que envía esa obra», con cualquier
destino (`formulario_del_envio`). Enviar lo aparta como lo primero, porque no tiene documento que
bloquear, y anota el traspaso: un token que ese formulario ya apartó no envía otro traspaso
(`doble_envio.YaSeEnvio`, con el traspaso del primer envío); el de otro formulario, caducó
(`doble_envio.Caduco`). Sin token envía como siempre.

**Recibir** se hace una vez, con lo que llegó de cada renglón en la misma unidad en que se envió
(nunca más de lo enviado): si llegó todo, entra lo que salió del origen; si llegó menos, lo
recibido convertido. Lo que no llegó queda como faltante a la vista de los dos lados y no vuelve a
ningún almacén. Si de algún renglón llegó menos de lo enviado (en su unidad, sin tolerancia; el
que no se dice llegó en 0), la nota de recepción es obligatoria: es el motivo, y se avisa a quienes
autorizan ajustes en alguna obra del origen, que es el que perdió el material, una vez a cada quien
(`almacen.avisos_del_almacen`) y con la liga al traspaso desde una obra suya. No se vuelve ajuste ni
pide autorización, y no cambia el cuadre. Si llegó todo, la nota sigue opcional y no se avisa. Su
formulario no lleva token: recibirlo dos veces dice que ya se recibió, también antes de pedir el
motivo. Ambos movimientos tienen al `Traspaso` como origen en el libro. Lo que el libro rechaza, al
enviar o al recibir, llega tal cual (`libro.MovimientoRechazado`, con el insumo que se mueve y la
causa).

**El insumo en el destino**: los insumos son por obra y clave, así que cada renglón apunta también
al insumo con que el destino conoce esa clave (`almacenes.representantes`). Si ninguna de sus obras
la tiene, el envío la da de alta en una (`almacenes.donde_dar_de_alta`) como la del origen
(descripción, unidad, tipo, costo de Opus); si después se publica ahí un presupuesto con esa clave,
la publicación lo toma como suyo. Mientras no esté en los presupuestos vigentes de ninguna de las
obras del destino, el renglón se señala (`fuera_de_presupuestos`). Si alguna tiene la clave en otra
unidad de Opus, el envío se rechaza (`claves.en_otra_unidad`): no hay cómo convertir lo que llega.

**Candados** (ADR 0010): enviar aparta su token, que no entra a ese orden, y abre la unidad de
trabajo del almacén con el origen y todas las obras del destino, los insumos del origen y los que ya
existen en el destino, todos de entrada (la unidad de Opus del destino se compara con su fila ya
tomada: publicar no la cambia mientras tanto). Comparte también los dos almacenes (`altas_en`), por
pk y a la vez, como los toma quien conecta una obra: el del destino, para que ninguna obra entre ni
salga de él hasta el final, y con eso tomado se revisa que siga siendo el que se eligió; el del
origen, porque el traspaso lleva llave a él, que se pide al confirmar: pedirlo hasta entonces se
traba con quien pasa una obra de un almacén al otro. Las altas en el destino se crean al final, por
clave, y su existencia no entra a la unidad (nada se mueve ahí hasta recibir), para que dos envíos
que dan de alta las mismas claves no se esperen uno al otro desde el principio; se aparta en ese
momento (`libro.apartar_claves`), para que el que llegue después use la del primero.
Recibir bloquea el traspaso y luego abre la unidad con los insumos del destino que llegaron.
"""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from almacen import almacenes, avisos_del_almacen, claves, libro, unidades
from almacen.acceso import ALMACEN
from almacen.cifras import exacta
from almacen.models import (
    Almacen,
    RenglonDeTraspaso,
    TipoDeDocumento,
    Traspaso,
    UnidadDeCompra,
)
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Insumo

# La clase de su formulario en el registro común de formularios ya enviados.
_ENVIO_DE_TRASPASO = "enviar un traspaso"

# El rechazo de la recepción que llegó incompleta sin su motivo (`recibir`); el formulario lo pone
# en la nota.
POR_QUE_LLEGO_MENOS = "Escribe por qué llegó menos de lo enviado."


class TraspasoRechazado(Exception):
    """El traspaso no se puede enviar o recibir; el mensaje es para quien lo intentó."""


@dataclass(frozen=True)
class PorEnviar:
    """Un insumo del origen y cuánto se envía, en `unidad` (None = unidad de Opus)."""

    insumo: Insumo
    cantidad: Decimal
    unidad: UnidadDeCompra | None = None


@transaction.atomic
def enviar(
    quien,
    origen: Obra,
    destino: Almacen | Obra,
    renglones: list[PorEnviar],
    nota: str = "",
    *,
    surtia: Collection[int] | None = None,
    token=None,
) -> Traspaso:
    """Envía `renglones` del almacén de `origen`, la obra desde la que se envía, a `destino` (una
    obra vale por el almacén que la surte) y deja el traspaso en tránsito.

    `surtia`: las obras (pk) que el destino surtía según quien lo eligió. Si ya no son esas, o si
    el destino dejó de existir o es el que surte a `origen`, no se envía.

    `token`: el de su formulario (`formulario_del_envio`), que se aparta en el registro común
    como lo primero y se anota con el traspaso; si ese formulario ya lo apartó, lanza
    `doble_envio.YaSeEnvio` sin enviar nada, y si lo apartó otro, `doble_envio.Caduco`. Un
    rechazo deshace lo apartado. Sin token no aparta nada."""
    doble_envio.apartar(token, formulario_del_envio(origen), quien)
    if isinstance(destino, Obra):
        destino = almacenes.de(destino)
    _validar_envio(renglones)
    suyas = almacenes.obras(destino)
    enviados = [renglon.insumo for renglon in renglones]
    claves_enviadas = {insumo.clave for insumo in enviados}
    ya_estan = list(Insumo.objects.filter(obra__in=suyas, clave__in=claves_enviadas))
    with libro.unidad_de_trabajo(enviados + ya_estan, altas_en=[origen, *suyas]) as trabajo:
        # Con los candados tomados: mientras se esperaba, una obra pudo cambiar de almacén o la
        # publicación de una del destino, cambiar un insumo.
        # Las leídas también cuentan: son las que tomaron el almacén del destino.
        leidas = {obra.pk for obra in suyas}
        suyas = _exigir_lados(origen, destino, [surtia or leidas, leidas], enviados)
        en_destino = almacenes.representantes(destino, claves_enviadas)
        for insumo in enviados:
            _exigir_misma_unidad(insumo, origen, suyas[0])
        releidos = Insumo.objects.in_bulk([insumo.pk for insumo in enviados])
        traspaso = Traspaso.objects.create(
            origen_id=almacenes.ligas([origen.pk])[origen.pk],
            destino=destino,
            enviado_desde=origen,
            nota=nota,
            enviado_por=quien,
        )
        por_guardar = []
        for renglon in renglones:
            sale = unidades.Cantidad.en(renglon.cantidad, renglon.unidad)
            renglon_de_traspaso = RenglonDeTraspaso(
                traspaso=traspaso,
                insumo=renglon.insumo,
                unidad=sale.unidad.nombre,  # vacía si es la de Opus
                factor=sale.unidad.factor,
                enviada=renglon.cantidad,
            )
            renglon_de_traspaso.salida = trabajo.salida(
                renglon.insumo, sale, origen=traspaso, quien=quien
            )
            unidades.anotar(renglon.insumo, TipoDeDocumento.ENVIO_DE_TRASPASO, renglon.unidad)
            por_guardar.append(renglon_de_traspaso)
    # Las altas al final y por clave (fuera de la unidad: no se mueven aquí).
    nuevas = [releidos[i.pk] for i in enviados if i.clave not in en_destino]
    en_destino |= _dar_de_alta(destino, nuevas)
    for renglon_de_traspaso in por_guardar:
        renglon_de_traspaso.insumo_destino = en_destino[renglon_de_traspaso.insumo.clave]
        renglon_de_traspaso.save()
    doble_envio.anotar(token, traspaso.pk)
    return traspaso


def cambio_el_destino(destino: almacenes.Surtido, surtia: Collection[int]) -> str:
    """Lo que se le dice a quien eligió `destino` cuando surtía a otras obras (`surtia`, pks) que
    hoy: vacío si son las mismas."""
    if {obra.pk for obra in destino.obras} == set(surtia):
        return ""
    ahora = en_lista([obra.nombre for obra in destino.obras])
    return (
        f"El almacén «{destino}» ya no surte a las mismas obras que cuando abriste esta pantalla: "
        f"ahora surte a {ahora}. Revisa el destino y vuelve a enviar."
    )


def formulario_del_envio(origen) -> doble_envio.Formulario:
    """El formulario del traspaso que envía `origen`, con cualquier destino, en el registro
    común."""
    return doble_envio.Formulario(_ENVIO_DE_TRASPASO, origen.pk)


@transaction.atomic
def recibir(quien, traspaso: Traspaso, recibidas: dict[RenglonDeTraspaso, Decimal], nota=""):
    """Lo que llegó de cada renglón, en su unidad (lo que no se diga no llegó); entra al
    destino al costo con que salió del origen. Si llegó todo, entra lo que salió. Si de alguno
    llegó menos, `nota` es el motivo, obligatorio, y avisa a quienes autorizan ajustes en el
    origen."""
    traspaso = Traspaso.objects.select_for_update(of=("self",)).get(pk=traspaso.pk)
    if not traspaso.en_transito:
        raise TraspasoRechazado(f"El {traspaso} ya se recibió.")
    llegadas = {renglon.pk: cantidad for renglon, cantidad in recibidas.items()}
    lista = list(traspaso.renglones.select_related("insumo", "insumo_destino", "salida"))
    incompletos = sum(1 for r in lista if llego_menos(r, llegadas.get(r.pk)))
    nota = (nota or "").strip()
    if incompletos and not nota:
        raise TraspasoRechazado(POR_QUE_LLEGO_MENOS)
    llegaron = [renglon.insumo_destino for renglon in lista if llegadas.get(renglon.pk)]
    with libro.unidad_de_trabajo(llegaron) as trabajo:
        for renglon in lista:
            renglon.recibida = llegadas.get(renglon.pk) or Decimal(0)
            if renglon.recibida < 0:
                raise TraspasoRechazado(
                    f"{renglon.insumo.descripcion}: no puede llegar menos de 0."
                )
            if renglon.recibida > renglon.enviada:
                raise TraspasoRechazado(
                    f"{renglon.insumo.descripcion}: llegó más de lo enviado "
                    f"({exacta(renglon.enviada)} {renglon.nombre_de_unidad})."
                )
            if renglon.recibida:
                renglon.entrada = trabajo.entrada(
                    renglon.insumo_destino,
                    _lo_que_entra(renglon),
                    costo_unitario=renglon.salida.costo_unitario,
                    origen=traspaso,
                    quien=quien,
                )
                _anotar_la_recibida(renglon)
            renglon.save(update_fields=["recibida", "entrada"])
    traspaso.recibido_por = quien
    traspaso.recibido_en = timezone.now()
    traspaso.nota_de_recepcion = nota
    traspaso.save(update_fields=["recibido_por", "recibido_en", "nota_de_recepcion"])
    if incompletos:
        _avisar_del_faltante(quien, traspaso, incompletos, nota)
    return traspaso


def llego_menos(renglon: RenglonDeTraspaso, recibida: Decimal | None) -> bool:
    """De `renglon` llegó menos de lo enviado, en su unidad y sin tolerancia: es faltante y pide
    el motivo (`recibir`). Lo que no se dice (None) llegó en 0."""
    return (recibida or Decimal(0)) < renglon.enviada


def _avisar_del_faltante(quien, traspaso: Traspaso, incompletos: int, motivo: str) -> None:
    """A quienes autorizan ajustes en alguna obra del origen, que es el almacén que perdió el
    material, una vez a cada quien y sin importes; quien recibe no se avisa a sí mismo. Si no hay
    nadie más, no se avisa y la recepción sigue."""
    renglones = "1 renglón" if incompletos == 1 else f"{incompletos} renglones"
    lados = almacenes.surtidos([traspaso.origen_id, traspaso.destino_id])
    liga = reverse("almacen:traspaso", args=[traspaso.pk])
    avisos_del_almacen.avisar(
        lados[traspaso.origen_id].obras[0],
        f"{quien} recibió el {traspaso} en {lados[traspaso.destino_id]} con faltante en "
        f"{renglones}: {motivo}",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
        de=quien,
        enlace=lambda obra: f"{liga}?obra={obra.pk}",
        abre=ALMACEN.abre,
    )


def _lo_que_entra(renglon: RenglonDeTraspaso) -> unidades.Cantidad:
    """Si llegó todo lo enviado, lo que salió del origen (su movimiento: la salida que se llevó
    la existencia salvo el residuo de convertir guarda la existencia); si llegó menos, lo recibido
    convertido."""
    if renglon.recibida == renglon.enviada:
        return unidades.Cantidad(renglon.salida.cantidad)
    return unidades.Cantidad(renglon.recibida, renglon.su_unidad)


def _anotar_la_recibida(renglon: RenglonDeTraspaso) -> None:
    """Anota en el destino la unidad en que llegó el renglón: la de Opus o la unidad de compra
    con su nombre que le aplica (la misma con que se envió: comparten clave y unidad de Opus).
    Si ya no hay una con ese nombre, no anota."""
    if renglon.su_unidad.es_de_opus:
        unidad = None
    else:
        unidad = next(
            (
                u
                for u in unidades.de(renglon.insumo_destino)
                if unidades.mismo_nombre(u.nombre, renglon.unidad)
            ),
            None,
        )
        if unidad is None:
            return
    unidades.anotar(renglon.insumo_destino, TipoDeDocumento.RECEPCION_DE_TRASPASO, unidad)


def enlace_para_recibir(traspaso_pk: int, destino: almacenes.Surtido, obra: Obra | None) -> str:
    """La pantalla de recibir, vista desde `obra`: la dice (`?obra=`) si es una de varias del
    destino. A quien no comparte almacén le basta la liga sola."""
    liga = reverse("almacen:recibir_traspaso", args=[traspaso_pk])
    return f"{liga}?obra={obra.pk}" if destino.comun and obra in destino.obras else liga


def de_la_obra(obra) -> QuerySet[Traspaso]:
    """Los que envió o le enviaron al almacén de la obra, los más nuevos primero; cada uno con
    `con_faltante` (llegó menos de lo enviado de algún renglón)."""
    con_faltante = RenglonDeTraspaso.objects.filter(
        traspaso=OuterRef("pk"), recibida__lt=F("enviada")
    )
    return Traspaso.objects.filter(_de_su_almacen(obra)).annotate(con_faltante=Exists(con_faltante))


def renglones(traspaso: Traspaso) -> list[RenglonDeTraspaso]:
    return list(traspaso.renglones.select_related("insumo", "insumo_destino", "salida", "entrada"))


def fuera_de_presupuestos(traspaso: Traspaso) -> set[int]:
    """Los renglones (pk) cuya clave no está en los presupuestos vigentes de ninguna obra del
    destino: se reciben igual, pero hay que señalarlos. Una consulta, más la de las obras."""
    en_presupuestos = Q()
    for obra in almacenes.obras(traspaso.destino):
        en_presupuestos |= Q(insumo_destino__clave__in=vigente.insumos(obra).values("clave"))
    return set(traspaso.renglones.exclude(en_presupuestos).values_list("pk", flat=True))


def en_transito(obra) -> QuerySet[Traspaso]:
    return Traspaso.objects.filter(_de_su_almacen(obra), recibido_en__isnull=True)


def _de_su_almacen(obra) -> Q:
    suyo = almacenes.los_que_surten([obra])
    return Q(origen__in=suyo) | Q(destino__in=suyo)


def _validar_envio(renglones: list[PorEnviar]) -> None:
    if not renglones:
        raise TraspasoRechazado("No se envía ningún insumo.")
    repetibles = [renglon.insumo.clave for renglon in renglones]
    if len(set(repetibles)) < len(repetibles):
        raise TraspasoRechazado("Cada insumo va una sola vez en el traspaso.")
    for renglon in renglones:
        if renglon.unidad is not None and not unidades.aplica(renglon.unidad, renglon.insumo):
            raise TraspasoRechazado(f"{renglon.unidad} no es de {renglon.insumo.descripcion}.")


def _exigir_lados(
    origen: Obra, destino: Almacen, surtia: list[Collection[int]], enviados: list[Insumo]
) -> tuple[Obra, ...]:
    """Con las ligas y el almacén del destino ya tomados: que `destino` siga ahí, no sea el de
    `origen` y surta a las obras de cada `surtia`, y que lo enviado sea del almacén de `origen`. Las
    obras del destino."""
    de_cada_una = almacenes.ligas({origen.pk, *(insumo.obra_id for insumo in enviados)})
    suyo = de_cada_una[origen.pk]
    if destino.pk == suyo:
        raise TraspasoRechazado(
            "Un traspaso va a otro almacén, no a otra obra del mismo: elige el almacén de destino."
        )
    ahora = almacenes.surtidos([destino.pk]).get(destino.pk)
    if ahora is None:
        raise TraspasoRechazado(
            f"El almacén «{destino}» ya no existe: se quedó sin obras. Elige el almacén de destino."
        )
    for pks in surtia:
        if cambio := cambio_el_destino(ahora, pks):
            raise TraspasoRechazado(cambio)
    for insumo in enviados:
        if de_cada_una.get(insumo.obra_id) != suyo:
            raise TraspasoRechazado(f"{insumo.descripcion} no es de {origen}.")
    return ahora.obras


def _dar_de_alta(destino: Almacen, nuevas: list[Insumo]) -> dict[str, Insumo]:
    """Da de alta en el destino, por clave, los insumos cuya clave no tenía ninguna de sus obras:
    {clave: el suyo}. Si otro envío la da de alta a la vez, aunque eligiera otra obra, espera a que
    confirme y es la de ese (y se compara su unidad)."""
    if not nuevas:
        return {}
    libro.apartar_claves(destino, [insumo.clave for insumo in nuevas])
    suyas = almacenes.representantes(destino, [insumo.clave for insumo in nuevas])
    en_obra = almacenes.donde_dar_de_alta(destino)
    for insumo in sorted(nuevas, key=lambda insumo: insumo.clave):
        if insumo.clave not in suyas:
            suyas[insumo.clave] = claves.dar_de_alta(en_obra, insumo)
        _exigir_la_del_destino(insumo, en_obra)
    return suyas


def _exigir_misma_unidad(insumo: Insumo, origen: Obra, del_destino: Obra) -> None:
    """Que la clave de `insumo` esté en su unidad de Opus en todas las obras de los dos almacenes
    (comparadas como en el catálogo: «TON» y «Ton.» son la misma); si no, no hay cómo convertir lo
    que se mueve. La de `insumo` es la que vio quien capturó: en ella escribió la cantidad."""
    if otro := claves.en_otra_unidad(origen, insumo):
        raise TraspasoRechazado(
            f"{insumo.descripcion}: la clave {insumo.clave} está en {otro.unidad} en {otro.obra} y "
            f"en {insumo.unidad} en {insumo.obra}; no se puede traspasar."
        )
    _exigir_la_del_destino(insumo, del_destino)


def _exigir_la_del_destino(insumo: Insumo, del_destino: Obra) -> None:
    if otro := claves.en_otra_unidad(del_destino, insumo):
        raise TraspasoRechazado(
            f"{insumo.descripcion}: la clave {insumo.clave} en {otro.obra} está en "
            f"{otro.unidad} y aquí en {insumo.unidad}; no se puede traspasar."
        )
