"""Traspasos de material del almacén de una obra al de otra, en dos pasos y sin autorización.

    enviar(quien, origen, destino, [PorEnviar(insumo, cantidad, unidad=None)], nota="",
           token=None) -> Traspaso             # sale del origen al costo promedio
    formulario_del_envio(origen) -> Formulario # el suyo en el registro común del doble envío
    recibir(quien, traspaso, {renglon: cantidad}, nota="")   # entra al destino a ese costo; si
                                               # llegó menos, la nota es el motivo y se avisa
    llego_menos(renglon, cantidad) -> bool     # la regla del faltante, también del formulario
    POR_QUE_LLEGO_MENOS                        # el rechazo sin el motivo
    de_la_obra(obra) -> QuerySet[Traspaso]     # los que envió o le enviaron
    en_transito(obra) -> QuerySet[Traspaso]    # de esos, los que aún no se reciben
    renglones(traspaso) -> [RenglonDeTraspaso] # con `faltante` (enviada - recibida)
    fuera_de_presupuestos(traspaso) -> {renglon_pk}   # insumos que el destino no presupuesta
    TraspasoRechazado                          # mensaje para el usuario

**Enviar** registra una salida del libro por renglón (sin partida: es de la obra) y deja el
traspaso en tránsito; nunca rebasa la existencia (si la cubre salvo el residuo de convertir, se la
lleva toda, como una salida). Su formulario lleva el token del registro común de formularios ya
enviados (`cuentas.doble_envio`, ADR 0032): es «el traspaso que envía esa obra», con cualquier
destino (`formulario_del_envio`). Enviar lo aparta como lo primero, porque no tiene documento que
bloquear, y anota el traspaso: un token que ese formulario ya apartó no envía otro traspaso
(`doble_envio.YaSeEnvio`, con el traspaso del primer envío); el de otro formulario, caducó
(`doble_envio.Caduco`). Sin token envía como siempre.

**Recibir** se hace una vez, con lo que llegó de cada renglón en la misma unidad en que se envió
(nunca más de lo enviado): si llegó todo, entra lo que salió del origen; si llegó menos, lo
recibido convertido. Lo que no llegó queda como faltante a la vista de las dos obras y no vuelve a
ningún almacén. Si de algún renglón llegó menos de lo enviado (en su unidad, sin tolerancia; el
que no se dice llegó en 0), la nota de recepción es obligatoria: es el motivo, y se avisa a quienes
autorizan ajustes en la obra que lo envió, que es la que perdió el material, con la liga al
traspaso desde ella. No se vuelve ajuste ni pide autorización, y no cambia el cuadre. Si llegó
todo, la nota sigue opcional y no se avisa. Su formulario no lleva token: recibirlo dos veces dice
que ya se recibió, también antes de pedir el motivo. Ambos
movimientos tienen al `Traspaso` como origen en el libro. Lo que el libro rechaza, al enviar o
al recibir, llega tal cual (`libro.MovimientoRechazado`, con el insumo que se mueve y la causa).

**El insumo en el destino**: los insumos son por obra y clave, así que cada renglón apunta
también al insumo de la misma clave en el destino. Si el destino no lo tiene, el envío lo da de
alta como el del origen (descripción, unidad, tipo, costo de Opus); si después se publica en el
destino un presupuesto con esa clave, la publicación lo toma como suyo. Mientras no esté en sus
presupuestos vigentes, el renglón se señala (`fuera_de_presupuestos`). Si el destino tiene la
clave en otra unidad de Opus, el envío se rechaza: no hay cómo convertir lo que llega.

**Candados** (ADR 0010): enviar aparta su token, que no entra a ese orden, y abre la unidad de
trabajo del almacén con las dos obras, los insumos del origen y los que ya existen en el destino,
todos de entrada (la unidad de Opus del destino se compara con su fila ya tomada: publicar no la
cambia mientras tanto); las altas en el destino se crean al final, por clave, y su existencia no
entra a la unidad (la crea recibir, que es quien la mueve), para que dos envíos que dan de alta las
mismas claves no se esperen uno al otro. Por esas altas la unidad comparte también el almacén del
destino (`altas_en`): ninguna obra que tenga la clave en otra unidad se conecta a él mientras tanto.
Recibir bloquea el traspaso y luego abre la unidad con los
insumos del destino que llegaron.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from almacen import libro, unidades
from almacen.acceso import ALMACEN
from almacen.cifras import exacta
from almacen.models import RenglonDeTraspaso, TipoDeDocumento, Traspaso, UnidadDeCompra
from cuentas import doble_envio
from cuentas.acciones import Accion
from obras import avisos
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
    """Un insumo del origen y cuánto se envía, en `unidad` (None = unidad de Opus)."""

    insumo: Insumo
    cantidad: Decimal
    unidad: UnidadDeCompra | None = None


@transaction.atomic
def enviar(
    quien, origen, destino, renglones: list[PorEnviar], nota: str = "", *, token=None
) -> Traspaso:
    """Envía `renglones` de `origen` a `destino` y deja el traspaso en tránsito.

    `token`: el de su formulario (`formulario_del_envio`), que se aparta en el registro común
    como lo primero y se anota con el traspaso; si ese formulario ya lo apartó, lanza
    `doble_envio.YaSeEnvio` sin enviar nada, y si lo apartó otro, `doble_envio.Caduco`. Un
    rechazo deshace lo apartado. Sin token no aparta nada."""
    doble_envio.apartar(token, formulario_del_envio(origen), quien)
    _validar_envio(origen, destino, renglones)
    claves = [renglon.insumo.clave for renglon in renglones]
    ya_estan = list(Insumo.objects.filter(obra=destino, clave__in=claves))
    enviados = [renglon.insumo for renglon in renglones]
    with libro.unidad_de_trabajo(
        enviados + ya_estan, obras=[origen], altas_en=[destino]
    ) as trabajo:
        # Releídos ya bloqueados: la publicación del destino pudo cambiarlos mientras tanto.
        releidos = Insumo.objects.filter(pk__in=[insumo.pk for insumo in ya_estan])
        en_destino = {insumo.clave: insumo for insumo in releidos}
        for renglon in renglones:
            if renglon.insumo.clave in en_destino:
                _exigir_misma_unidad(renglon.insumo, en_destino[renglon.insumo.clave], destino)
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
        if renglon.insumo.clave not in en_destino:
            en_destino[renglon.insumo.clave] = _alta_en(destino, renglon.insumo)
    for renglon_de_traspaso in por_guardar:
        renglon_de_traspaso.insumo_destino = en_destino[renglon_de_traspaso.insumo.clave]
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
    """A quienes autorizan ajustes en el origen, que es la obra que perdió el material, sin
    importes; quien recibe no se avisa a sí mismo. Si no hay nadie más, no se avisa y la
    recepción sigue."""
    renglones = "1 renglón" if incompletos == 1 else f"{incompletos} renglones"
    avisos.avisar(
        traspaso.origen,
        f"{quien} recibió el {traspaso} en {traspaso.destino} con faltante en {renglones}: "
        f"{motivo}",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
        de=quien,
        enlace=f"{reverse('almacen:traspaso', args=[traspaso.pk])}?obra={traspaso.origen_id}",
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
    """Los que la obra envió o le enviaron, los más nuevos primero; cada uno con
    `con_faltante` (llegó menos de lo enviado de algún renglón)."""
    con_faltante = RenglonDeTraspaso.objects.filter(
        traspaso=OuterRef("pk"), recibida__lt=F("enviada")
    )
    return (
        Traspaso.objects.filter(Q(origen=obra) | Q(destino=obra))
        .select_related("origen", "destino")
        .annotate(con_faltante=Exists(con_faltante))
    )


def renglones(traspaso: Traspaso) -> list[RenglonDeTraspaso]:
    return list(traspaso.renglones.select_related("insumo", "insumo_destino", "salida", "entrada"))


def fuera_de_presupuestos(traspaso: Traspaso) -> set[int]:
    """Los renglones (pk) cuyo insumo no está en los presupuestos vigentes del destino: se
    reciben igual, pero hay que señalarlos."""
    en_presupuestos = vigente.insumos(traspaso.destino_id)
    return set(
        traspaso.renglones.exclude(insumo_destino__in=en_presupuestos).values_list("pk", flat=True)
    )


def en_transito(obra) -> QuerySet[Traspaso]:
    return Traspaso.objects.filter(Q(origen=obra) | Q(destino=obra), recibido_en__isnull=True)


def _validar_envio(origen, destino, renglones: list[PorEnviar]) -> None:
    if origen == destino:
        raise TraspasoRechazado("Un traspaso va a otra obra: elige el almacén de destino.")
    if not renglones:
        raise TraspasoRechazado("No se envía ningún insumo.")
    claves = [renglon.insumo.clave for renglon in renglones]
    if len(set(claves)) < len(claves):
        raise TraspasoRechazado("Cada insumo va una sola vez en el traspaso.")
    for renglon in renglones:
        if renglon.insumo.obra_id != origen.pk:
            raise TraspasoRechazado(f"{renglon.insumo.descripcion} no es de {origen}.")
        if renglon.unidad is not None and not unidades.aplica(renglon.unidad, renglon.insumo):
            raise TraspasoRechazado(f"{renglon.unidad} no es de {renglon.insumo.descripcion}.")


def _alta_en(obra, insumo: Insumo) -> Insumo:
    """Da de alta en `obra` el insumo de la misma clave (los insumos son por obra y clave), como
    el del origen, aunque no esté en sus presupuestos. Si otro lo dio de alta mientras tanto, es
    ese (y se compara su unidad)."""
    copia, _ = Insumo.objects.get_or_create(
        obra=obra,
        clave=insumo.clave,
        defaults={
            "descripcion": insumo.descripcion,
            "unidad": insumo.unidad,
            "tipo": insumo.tipo,
            "naturaleza": insumo.naturaleza,
            "costo": insumo.costo,
        },
    )
    _exigir_misma_unidad(insumo, copia, obra)
    return copia


def _exigir_misma_unidad(insumo: Insumo, en_destino: Insumo, destino) -> None:
    """Si la clave en el destino está en otra unidad de Opus (comparadas como en el catálogo:
    «TON» y «Ton.» son la misma), no hay cómo convertir lo que llega y el traspaso se
    rechaza."""
    if not unidad_de_opus.misma(en_destino.unidad, insumo.unidad):
        raise TraspasoRechazado(
            f"{insumo.descripcion}: la clave {insumo.clave} en {destino} está en "
            f"{en_destino.unidad} y aquí en {insumo.unidad}; no se puede traspasar."
        )
