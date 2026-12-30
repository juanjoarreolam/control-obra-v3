"""Traspasos de material de un almacén a otro, en dos pasos y sin autorización.

    enviar(quien, origen, destino, [PorEnviar(insumo, cantidad, unidad=None)], nota="",
           token=None) -> Traspaso             # sale del origen al costo promedio
    formulario_del_envio(origen) -> Formulario # el suyo en el registro común del doble envío
    recibir(quien, traspaso, {renglon: cantidad}, nota="")   # entra al destino a ese costo; si
                                               # llegó menos, la nota es el motivo y se avisa
    sus_obras(traspaso) -> (las del origen, las del destino)  # las que surte cada almacén
    enlace(traspaso_pk, obra) -> str           # el traspaso, entrando por `obra`, una de esas
    enlace_para_recibirlo(traspaso, obra) -> str  # la pantalla de recibirlo, por `obra`
    llego_menos(renglon, cantidad) -> bool     # la regla del faltante, también del formulario
    POR_QUE_LLEGO_MENOS                        # el rechazo sin el motivo
    de_la_obra(obra) -> QuerySet[Traspaso]     # los que envió o recibe su almacén
    en_transito(obra) -> QuerySet[Traspaso]    # de esos, los que aún no se reciben
    renglones(traspaso) -> [RenglonDeTraspaso] # con `faltante` (enviada - recibida)
    fuera_de_presupuestos(traspaso) -> {renglon_pk}   # los que ninguna obra del destino presupuesta
    TraspasoRechazado                          # mensaje para el usuario

**Entre almacenes, no entre obras** (ADR 0039). `Traspaso.origen` y `destino` son obras y su
almacén es el que las surte: un traspaso es historia de las dos, así que ya no cambian de almacén
(`almacenes.con_historia`). `origen` es la obra desde la que se envió. Quien envía dice cualquiera
de las obras del destino y `enviar` guarda una que ya tenga historia (la de pk menor si hay varias o
ninguna): así el traspaso no ata al almacén a una obra que se conectó por error y sigue vacía. Entre
dos obras del mismo almacén no hay nada que mover, y se rechaza. Lo ven todas las obras de los dos
almacenes, y basta el permiso en una de las de cada lado (`almacen.views_traspasos`).

**Enviar** registra una salida del libro por renglón (sin partida ni obra: es del almacén) y deja el
traspaso en tránsito; nunca rebasa la existencia (si la cubre salvo el residuo de convertir, se la
lleva toda, como una salida). Su formulario lleva el token del registro común de formularios ya
enviados (`cuentas.doble_envio`, ADR 0032): es «el traspaso que envía esa obra», con cualquier
destino (`formulario_del_envio`). Enviar lo aparta como lo primero, porque no tiene documento que
bloquear, y anota el traspaso: un token que ese formulario ya apartó no envía otro traspaso
(`doble_envio.YaSeEnvio`, con el traspaso del primer envío); el de otro formulario, caducó
(`doble_envio.Caduco`). Sin token envía como siempre.

**Recibir** se hace una vez, con lo que llegó de cada renglón en la misma unidad en que se envió
(nunca más de lo enviado): si llegó todo, entra lo que salió del origen; si llegó menos, lo recibido
convertido. Lo que no llegó queda como faltante a la vista de los dos lados y no vuelve a ningún
almacén. Si de algún renglón llegó menos de lo enviado (en su unidad, sin tolerancia; el que no se
dice llegó en 0), la nota de recepción es obligatoria: es el motivo, y se avisa, una vez a cada
quien, a quienes autorizan ajustes en alguna obra del almacén que lo envió, que es el que perdió el
material, con la liga al traspaso desde una suya. No se vuelve ajuste ni pide autorización, y no
cambia el cuadre. Si llegó todo, la nota sigue opcional y no se avisa. Su formulario no lleva token:
recibirlo dos veces dice que ya se recibió, también antes de pedir el motivo. Ambos movimientos
tienen al `Traspaso` como origen en el libro. Lo que el libro rechaza, al enviar o al recibir, llega
tal cual (`libro.MovimientoRechazado`, con el insumo que se mueve y la causa).

**El insumo**: los insumos son por obra y clave. Del origen vale la ficha de cualquiera de las obras
de su almacén, y enviarla no da de alta nada en la que envía. Cada renglón apunta también a la ficha
de la clave por la que entra al destino: la de la obra que se guarda o, si no la tiene, la de otra
de su almacén (primero las que tienen historia). Si ninguna la tiene, el envío la da de alta en la
que se guarda, como la del origen (descripción, unidad, tipo, costo de Opus); si después se publica
ahí un presupuesto con esa clave, la publicación la toma como suya. Mientras no esté en los
presupuestos vigentes de ninguna de las obras del destino, el renglón se señala
(`fuera_de_presupuestos`). Si alguna de ellas tiene la clave en otra unidad de Opus, el envío se
rechaza: no hay cómo convertir lo que llega.

**Candados** (ADR 0010): enviar aparta su token, que no entra a ese orden, y toma compartidas las
ligas de las obras de los dos almacenes (`almacenes.fijar_obras`): un traspaso en camino ata a su
destino, que aún no tiene ningún movimiento (`almacen.conexiones`). Si el destino surte a varias
obras y va a dar de alta una clave, toma antes ese almacén (`almacenes.tomar_el_de`), como publicar
y la primera salida: así la clave no nace en otra unidad que la que publica una de sus obras a la
vez. Luego abre la unidad de trabajo del almacén con los insumos del origen y todas las fichas de
esas claves en el destino, de entrada y por pk (las unidades de Opus se comparan con sus filas ya
bloqueadas); las altas en el destino se crean al final, por clave, para que dos envíos a un almacén
de una sola obra que dan de alta las mismas claves no se esperen uno al otro. Recibir bloquea el
traspaso y luego abre la unidad con los insumos del destino que llegaron."""

from dataclasses import dataclass, replace
from decimal import Decimal
from functools import partial, reduce
from operator import or_

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from almacen import almacenes, libro, unidades
from almacen.acceso import ALMACEN
from almacen.cifras import exacta
from almacen.models import RenglonDeTraspaso, TipoDeDocumento, Traspaso, UnidadDeCompra
from cuentas import doble_envio
from cuentas.acciones import Accion
from obras import avisos
from obras.models import Obra
from presupuesto import unidad_de_opus, vigente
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
    """Un insumo del almacén de origen y cuánto se envía, en `unidad` (None = unidad de Opus)."""

    insumo: Insumo
    cantidad: Decimal
    unidad: UnidadDeCompra | None = None


@transaction.atomic
def enviar(
    quien, origen, destino, renglones: list[PorEnviar], nota: str = "", *, token=None
) -> Traspaso:
    """Envía `renglones` del almacén de `origen` al de `destino`, cualquiera de las obras que surte
    (la que se guarda la decide `_la_que_se_guarda`), y deja el traspaso en tránsito.

    `token`: el de su formulario (`formulario_del_envio`), que se aparta en el registro común
    como lo primero y se anota con el traspaso; si ese formulario ya lo apartó, lanza
    `doble_envio.YaSeEnvio` sin enviar nada, y si lo apartó otro, `doble_envio.Caduco`. Un
    rechazo deshace lo apartado. Sin token no aparta nada."""
    doble_envio.apartar(token, formulario_del_envio(origen), quien)
    claves = {renglon.insumo.clave for renglon in renglones}
    del_origen, del_destino = _fijar_los_dos_lados(origen, destino, claves)
    _validar_envio(origen, del_origen, del_destino, renglones)
    destino, preferidas = _la_que_se_guarda(del_destino)
    ya_estan = list(Insumo.objects.filter(obra__in=del_destino, clave__in=claves))
    with libro.unidad_de_trabajo([renglon.insumo for renglon in renglones] + ya_estan) as trabajo:
        # Releídos ya bloqueados: una publicación, de cualquiera de los dos lados, pudo cambiarlos
        # mientras tanto. Los del origen, porque su unidad se compara y se copia.
        del_envio = {renglon.insumo.pk for renglon in renglones} | {i.pk for i in ya_estan}
        fichas = {i.pk: i for i in Insumo.objects.filter(pk__in=del_envio).select_related("obra")}
        renglones = [replace(r, insumo=fichas[r.insumo.pk]) for r in renglones]
        _exigir_que_apliquen(renglones)
        entra_por = _por_que_ficha_entra(renglones, [fichas[i.pk] for i in ya_estan], preferidas)
        traspaso = Traspaso.objects.create(
            origen=origen, destino=destino, nota=nota, enviado_por=quien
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
    for renglon in sorted(renglones, key=lambda renglon: renglon.insumo.clave):
        if renglon.insumo.clave not in entra_por:
            entra_por[renglon.insumo.clave] = _alta_en(destino, renglon.insumo)
    for renglon_de_traspaso in por_guardar:
        renglon_de_traspaso.insumo_destino = entra_por[renglon_de_traspaso.insumo.clave]
        renglon_de_traspaso.save()
    doble_envio.anotar(token, traspaso.pk)
    return traspaso


def formulario_del_envio(origen) -> doble_envio.Formulario:
    """El formulario del traspaso que envía `origen`, con cualquier destino, en el registro
    común."""
    return doble_envio.Formulario(_ENVIO_DE_TRASPASO, origen.pk)


@transaction.atomic
def recibir(quien, traspaso: Traspaso, recibidas: dict[RenglonDeTraspaso, Decimal], nota=""):
    """Lo que llegó de cada renglón, en su unidad (lo que no se diga no llegó); entra al
    destino al costo con que salió del origen. Si llegó todo, entra lo que salió. Si de alguno
    llegó menos, `nota` es el motivo, obligatorio, y avisa a quienes autorizan ajustes en las
    obras del origen."""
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
    material, sin importes y una vez a cada quien, por una obra suya; quien recibe no se avisa a sí
    mismo. Si no hay nadie más, no se avisa y la recepción sigue."""
    renglones = "1 renglón" if incompletos == 1 else f"{incompletos} renglones"
    del_origen, _ = sus_obras(traspaso)
    avisos.avisar_en(
        del_origen,
        f"{quien} recibió el {traspaso} en {traspaso.almacen_de_destino} con faltante en "
        f"{renglones}: {motivo}",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
        de=quien,
        enlace=partial(enlace, traspaso.pk),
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


def de_la_obra(obra) -> QuerySet[Traspaso]:
    """Los que envió o le enviaron al almacén de la obra, sea cual sea la suya que diga el traspaso,
    los más nuevos primero; cada uno con `con_faltante` (llegó menos de lo enviado de algún
    renglón) y con sus dos almacenes a la mano."""
    con_faltante = RenglonDeTraspaso.objects.filter(
        traspaso=OuterRef("pk"), recibida__lt=F("enviada")
    )
    return (
        _del_almacen_de(obra)
        .select_related("origen__en_su_almacen__almacen", "destino__en_su_almacen__almacen")
        .annotate(con_faltante=Exists(con_faltante))
    )


def _del_almacen_de(obra) -> QuerySet[Traspaso]:
    suyas = almacenes.las_que_comparten(obra)
    return Traspaso.objects.filter(Q(origen__in=suyas) | Q(destino__in=suyas))


def sus_obras(traspaso: Traspaso) -> tuple[list[Obra], list[Obra]]:
    """Las obras que surte su almacén de origen y las que surte el de destino, cada lista en el
    orden de `almacenes.las_de_su_almacen`: primero la que guarda el traspaso."""
    return (
        almacenes.las_de_su_almacen(traspaso.origen),
        almacenes.las_de_su_almacen(traspaso.destino),
    )


def enlace(traspaso_pk: int, obra) -> str:
    """El traspaso, entrando por `obra`, una de las de sus dos almacenes: es la de su menú."""
    return f"{reverse('almacen:traspaso', args=[traspaso_pk])}?obra={obra.pk}"


def enlace_para_recibirlo(traspaso: Traspaso, obra) -> str:
    """La pantalla de recibirlo, entrando por `obra`, una de las del destino. La dirección solo la
    dice si no es la que guarda el traspaso."""
    liga = reverse("almacen:recibir_traspaso", args=[traspaso.pk])
    return liga if obra.pk == traspaso.destino_id else f"{liga}?obra={obra.pk}"


def renglones(traspaso: Traspaso) -> list[RenglonDeTraspaso]:
    return list(traspaso.renglones.select_related("insumo", "insumo_destino", "salida", "entrada"))


def fuera_de_presupuestos(traspaso: Traspaso) -> set[int]:
    """Los renglones (pk) cuya clave no está en los presupuestos vigentes de ninguna obra del
    destino: se reciben igual, pero hay que señalarlos."""
    en_alguna = reduce(or_, (Q(pk__in=vigente.insumos(obra)) for obra in sus_obras(traspaso)[1]))
    presupuestadas = Insumo.objects.filter(en_alguna).values("clave")
    return set(
        traspaso.renglones.exclude(insumo_destino__clave__in=presupuestadas).values_list(
            "pk", flat=True
        )
    )


def en_transito(obra) -> QuerySet[Traspaso]:
    return _del_almacen_de(obra).filter(recibido_en__isnull=True)


def _fijar_los_dos_lados(origen, destino, claves) -> tuple[set[int], set[int]]:
    """Las obras (pk) de los almacenes de `origen` y de `destino`, con sus ligas tomadas
    (`almacenes.fijar_obras`). Si el destino surte a varias y ninguna tiene alguna de las `claves`,
    el envío la va a dar de alta y ese almacén también va tomado: como va antes que las ligas (ADR
    0010), las suelta (deshace su punto de guardado) y empieza de nuevo por él."""
    for con_el_almacen in (False, True):
        punto = transaction.savepoint_create()
        if con_el_almacen:
            almacenes.tomar_el_de(destino)
        reparto = almacenes.fijar_obras([origen, destino])
        del_origen, del_destino = (
            {pk for pk, almacen in reparto.items() if almacen == reparto[obra.pk]}
            for obra in (origen, destino)
        )
        if con_el_almacen or not _da_de_alta_en_un_almacen_comun(del_origen, del_destino, claves):
            transaction.savepoint_commit(punto)
            break
        transaction.savepoint_rollback(punto)
    return del_origen, del_destino


def _da_de_alta_en_un_almacen_comun(del_origen, del_destino, claves) -> bool:
    if len(del_destino) == 1 or del_origen == del_destino:
        return False
    ya_estan = Insumo.objects.filter(obra__in=del_destino, clave__in=claves)
    return bool(set(claves) - set(ya_estan.values_list("clave", flat=True)))


def _la_que_se_guarda(del_destino: set[int]) -> tuple[Obra, list[int]]:
    """La obra que guarda el traspaso como destino: de las que surte ese almacén, la de pk menor
    entre las que ya tienen historia o, si ninguna, entre todas. Y todas ellas (pk) en ese orden,
    que es el de la ficha por la que entra cada clave."""
    obras = {obra.pk: obra for obra in Obra.objects.filter(pk__in=del_destino)}
    con_historia = almacenes.con_historia(obras.values()) if len(obras) > 1 else set()
    preferidas = sorted(obras, key=lambda pk: (pk not in con_historia, pk))
    return obras[preferidas[0]], preferidas


def _validar_envio(origen, del_origen, del_destino, renglones: list[PorEnviar]) -> None:
    if del_origen == del_destino:
        raise TraspasoRechazado("Un traspaso va a otro almacén: elige el de destino.")
    if not renglones:
        raise TraspasoRechazado("No se envía ningún insumo.")
    claves = [renglon.insumo.clave for renglon in renglones]
    if len(set(claves)) < len(claves):
        raise TraspasoRechazado("Cada insumo va una sola vez en el traspaso.")
    for renglon in renglones:
        if renglon.insumo.obra_id not in del_origen:
            almacen = almacenes.de(origen)
            raise TraspasoRechazado(f"{renglon.insumo.descripcion} no es de {almacen}.")


def _exigir_que_apliquen(renglones: list[PorEnviar]) -> None:
    for renglon in renglones:
        if renglon.unidad is not None and not unidades.aplica(renglon.unidad, renglon.insumo):
            raise TraspasoRechazado(f"{renglon.unidad} no es de {renglon.insumo.descripcion}.")


def _por_que_ficha_entra(
    renglones: list[PorEnviar], ya_estan: list[Insumo], preferidas: list[int]
) -> dict[str, Insumo]:
    """Por cuál de las fichas que `ya_estan` en el destino entra cada clave: la de la primera de sus
    obras `preferidas` (`_la_que_se_guarda`) que la tenga. No están las claves que ninguna tiene: el
    envío las da de alta. Compara la unidad de Opus con la de todas: basta una en otra para
    rechazar."""
    en_destino: dict[str, list[Insumo]] = {}
    for ficha in sorted(ya_estan, key=lambda ficha: preferidas.index(ficha.obra_id)):
        en_destino.setdefault(ficha.clave, []).append(ficha)
    for renglon in renglones:
        for ficha in en_destino.get(renglon.insumo.clave, ()):
            _exigir_misma_unidad(renglon.insumo, ficha)
    return {clave: suyas[0] for clave, suyas in en_destino.items()}


def _alta_en(obra, insumo: Insumo) -> Insumo:
    """Da de alta en `obra` el insumo de la misma clave (los insumos son por obra y clave), como
    el del origen, aunque no esté en sus presupuestos. Si otro lo dio de alta mientras tanto, es
    ese (y se compara su unidad)."""
    copia = almacenes.dar_de_alta_la_ficha(obra, insumo)
    _exigir_misma_unidad(insumo, copia)
    return copia


def _exigir_misma_unidad(insumo: Insumo, en_destino: Insumo) -> None:
    """Si la clave en una obra del destino está en otra unidad de Opus (comparadas como en el
    catálogo: «TON» y «Ton.» son la misma), no hay cómo convertir lo que llega y el traspaso se
    rechaza."""
    if not unidad_de_opus.misma(en_destino.unidad, insumo.unidad):
        raise TraspasoRechazado(
            f"{insumo.descripcion}: la clave {insumo.clave} en {en_destino.obra} está en "
            f"{en_destino.unidad} y aquí en {insumo.unidad}; no se puede traspasar."
        )
