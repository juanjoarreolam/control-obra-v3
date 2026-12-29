"""Ajustes de inventario: corrigen la existencia de un insumo en más o en menos, con motivo, y
surten efecto al autorizarse.

    solicitar(quien, insumo, cantidad, *, en_mas, motivo, detalle="", unidad=None) -> Ajuste
    autorizar(quien, ajuste)
    rechazar(quien, ajuste, motivo)
    valuar(ajuste) -> Decimal                      # importe sin IVA (solo para quien ve costos)
    importes([ajuste], *, costo_de_sobrante=None) -> {ajuste_pk: Decimal}  # `valuar` de varios
    AjusteRechazado                                # mensaje para el usuario
    pasa_por_el_almacen(insumo) -> bool            # si se ajusta y se cuenta (abajo)
    por_el_conteo(insumo) -> str                   # por qué hoy no se ajusta: está en un conteo
    del_almacen_de(obra) -> QuerySet[Ajuste]       # los del almacén que la surte, sueltos o no
    le_toca_autorizar(usuario, ajuste) -> bool     # sin mirar el estado: ni quien lo solicitó,
                                                   # salvo dirección
    enlace(ajuste, desde=None) -> str              # su renglón en la bandeja, vista desde esa obra

«Se almacena» es la regla de `presupuesto` (`se_compra`); «pasa por el almacén», la de aquí:
se almacena o ya tiene existencia.

Para `almacen.conteos` (los ajustes de un conteo se autorizan con él, no sueltos):
`aplicar(quien, ajuste, *, costo_de_sobrante=None)`, `resolver(...)`,
`exigir_sin_pendientes(trabajo, insumos)` y `exigir_que_pase_por_el_almacen(insumo, error)`.

**Son del almacén**, que puede surtir a varias obras (ADR 0038): el ajuste de una clave es el mismo
pedido con el insumo de cualquiera de ellas. Por eso las reglas de un solo ajuste pendiente y de no
ajustar lo que está en un conteo miran la clave en todo el almacén, y lo autoriza quien puede en
alguna de sus obras.

**Qué se ajusta y se cuenta**: el insumo que se almacena (`presupuesto.models.se_compra`) o el
que ya tiene existencia, aunque su tipo de recurso haya cambiado al publicar una versión: si no,
esa existencia no se podría corregir. Es lo que las pantallas ofrecen (sin buscar, lo que tiene
existencia; al buscar, lo que se almacena), exigido también en la operación: solicitar un
ajuste y agregar al conteo rechazan lo demás (mano de obra, lo que va en porcentaje).

Quién puede solicitar lo decide la vista (`SOLICITAR_AJUSTES`); autorizar y rechazar lo revisa
este módulo (`AUTORIZAR_AJUSTES` en alguna de las obras del almacén, y nadie autoriza lo suyo salvo
con dirección en alguna: `le_toca_autorizar`). Al autorizar, el
ajuste en menos sale del almacén al costo promedio y el ajuste en más entra al costo promedio
(o, si la clave nunca ha entrado, al costo de Opus de su insumo: el de la obra desde la que se
pidió). Ninguno es costo de una obra. Un
insumo no tiene dos ajustes por autorizar a la vez, ni un ajuste suelto mientras está en un
conteo físico abierto.

El ajuste no aparta existencia: mientras espera, el material sigue saliendo (salidas,
traspasos, devoluciones a proveedor). Un ajuste en menos se decide al solicitarlo con la regla
de la salida del libro (`trabajo.lo_que_sale`: si cubre la existencia salvo el resto de
convertir, se la lleva toda) y guarda en `cantidad_en_opus` lo que va a mover; al autorizarlo se
mueve tal cual, contra la existencia de ese momento (lo hace el libro): si ya no alcanza, el
libro lo rechaza al autorizar (`libro.MovimientoRechazado`, que llega tal cual a quien llama) y
la existencia nunca queda negativa.

Solicitar y aplicar corren en la unidad de trabajo del almacén (`libro.unidad_de_trabajo`) con
su insumo: la regla de un solo ajuste pendiente, la existencia y el costo promedio se leen con
su existencia ya bloqueada, así dos solicitudes (o una solicitud y lo contado en un conteo) a la vez
se forman en fila y la segunda ya ve a la primera, y el ajuste se valúa al promedio que deja el
movimiento que corría a la vez.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone

from almacen import acceso, almacenes, avisos_del_almacen, libro, unidades
from almacen.acceso import AJUSTES
from almacen.cifras import exacta
from almacen.models import (
    CONTEOS_ABIERTOS,
    Ajuste,
    EstadoDeAjuste,
    EstadoDeConteo,
    Movimiento,
    RenglonDeConteo,
    TipoDeDocumento,
)
from cuentas import historial
from cuentas.acciones import Accion
from presupuesto.models import se_compra


class AjusteRechazado(Exception):
    """El ajuste no se puede solicitar o resolver; el mensaje es para quien lo intentó."""


def pasa_por_el_almacen(insumo, *, existencia=libro.existencia) -> bool:
    """Si el insumo se ajusta y se cuenta: se almacena o ya tiene existencia. `existencia` la
    lee: dentro de una unidad de trabajo, la de ella (`trabajo.existencia`), con el insumo ya
    bloqueado."""
    return se_compra(insumo) or existencia(insumo) != 0


def exigir_que_pase_por_el_almacen(
    insumo, error: type[AjusteRechazado] = AjusteRechazado, *, existencia=libro.existencia
) -> None:
    """Rechaza con `error` el insumo que no pasa por el almacén (`pasa_por_el_almacen`)."""
    if not pasa_por_el_almacen(insumo, existencia=existencia):
        raise error(f"{insumo.descripcion} no pasa por el almacén: no se ajusta ni se cuenta.")


def por_el_conteo(insumo) -> str:
    """Por qué hoy no se solicita un ajuste suelto de `insumo`: su clave está en el conteo abierto
    de su almacén, con ese insumo o con el de otra obra. El que se está capturando se corrige ahí;
    el ya enviado no se edita, así que se espera a que lo autoricen o lo rechacen. Vacío si no
    está."""
    renglon = (
        RenglonDeConteo.objects.filter(
            insumo__clave=insumo.clave,
            conteo__almacen__in=almacenes.los_que_surten([insumo.obra_id]),
            conteo__estado__in=CONTEOS_ABIERTOS,
        )
        .select_related("conteo")
        .first()
    )
    if renglon is None:
        return ""
    if renglon.conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        return _espera_con(renglon.conteo, insumo)
    return f"{insumo.descripcion} está en el conteo físico abierto: corrígelo en el conteo."


def del_almacen_de(obra) -> QuerySet[Ajuste]:
    """Los ajustes del almacén que surte a `obra`, pedidos desde ella o desde otra."""
    return Ajuste.objects.filter(insumo__obra__in=almacenes.obras_del_de(obra))


def le_toca_autorizar(usuario, ajuste: Ajuste) -> bool:
    """¿Le toca a `usuario` autorizar (o rechazar) el ajuste? Sin mirar su estado: con el permiso en
    alguna obra del almacén, y no quien lo solicitó, salvo con dirección en alguna. La pregunta del
    dominio y de las pantallas."""
    return acceso.autoriza_en_su_almacen(
        usuario, Accion.AUTORIZAR_AJUSTES, ajuste.insumo.obra_id, autor=ajuste.solicitado_por_id
    )


def enlace(ajuste: Ajuste, desde=None) -> str:
    """Su renglón en la bandeja de ajustes de `desde`, una obra de su almacén; sin ella, la de su
    insumo."""
    obra = ajuste.insumo.obra_id if desde is None else getattr(desde, "pk", desde)
    return f"{reverse('almacen:ajustes', args=[obra])}#ajuste-{ajuste.pk}"


def _espera_con(conteo, insumo) -> str:
    return (
        f"{insumo.descripcion} está en el {conteo}, que espera autorización. Podrás ajustarlo "
        "cuando se autorice o se rechace."
    )


@transaction.atomic
def solicitar(
    quien, insumo, cantidad: Decimal, *, en_mas: bool, motivo, detalle: str = "", unidad=None
) -> Ajuste:
    """Solicita el ajuste de `cantidad` (en `unidad`, o en la de Opus si no se da) y avisa a
    quienes autorizan ajustes en alguna obra del almacén. No mueve existencias."""
    if cantidad is None or cantidad <= 0:
        raise AjusteRechazado("La cantidad del ajuste debe ser mayor que cero.")
    if unidad is not None and not unidades.aplica(unidad, insumo):
        raise AjusteRechazado(f"«{unidad.nombre}» no es una unidad de {insumo.descripcion}.")
    en_su_unidad = unidades.Cantidad.en(cantidad, unidad)
    with libro.unidad_de_trabajo([insumo]) as trabajo:
        exigir_que_pase_por_el_almacen(insumo, existencia=trabajo.existencia)
        exigir_sin_pendientes(trabajo, [insumo])
        # Una lectura, no un candado: el conteo que agregue el insumo después no lo contará
        # mientras este ajuste siga pendiente (`contar` lo ve con la existencia bloqueada).
        if en_un_conteo := por_el_conteo(insumo):
            raise AjusteRechazado(en_un_conteo)
        if en_mas:
            en_opus = en_su_unidad.en_opus  # lo que registrará el libro
        else:  # lo que el libro sacaría hoy: se decide aquí y al aplicarse se mueve tal cual
            en_opus = trabajo.lo_que_sale(insumo, en_su_unidad)
            hay = trabajo.existencia(insumo)
            if en_opus > hay:
                raise AjusteRechazado(
                    f"El ajuste en menos no puede rebasar la existencia: hay {exacta(hay)} "
                    f"{insumo.unidad}."
                )
        ajuste = Ajuste.objects.create(
            insumo=insumo,
            en_mas=en_mas,
            unidad_de_compra=unidad,
            unidad=en_su_unidad.unidad.nombre_en(insumo),
            factor=en_su_unidad.unidad.factor,
            cantidad=cantidad,
            cantidad_en_opus=en_opus,
            motivo=motivo,
            detalle=(detalle or "").strip(),
            solicitado_por=quien,
        )
        unidades.anotar(insumo, TipoDeDocumento.AJUSTE, unidad)
    _avisar(
        quien,
        ajuste,
        f"{quien} solicitó un {ajuste} ({ajuste.get_motivo_display().lower()}).",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
    )
    return ajuste


@transaction.atomic
def autorizar(quien, ajuste: Ajuste) -> None:
    """Aplica el ajuste al libro, queda en el historial de cambios y avisa a quien lo pidió."""
    _exigir_por_autorizar(quien, ajuste)
    movimiento = aplicar(quien, ajuste)
    resolver(quien, ajuste, EstadoDeAjuste.AUTORIZADO)
    historial.registrar(
        quien,
        f"Autorizó el {ajuste} en {_donde(ajuste)} ({ajuste.get_motivo_display().lower()}).",
        detalle={
            "ajuste": ajuste.pk,
            "obra": ajuste.insumo.obra_id,
            "importe": str(_importe(movimiento.cantidad, movimiento.costo_unitario)),
        },
    )
    _avisar(quien, ajuste, f"{quien} autorizó tu {ajuste}.", a=[ajuste.solicitado_por])


@transaction.atomic
def rechazar(quien, ajuste: Ajuste, motivo: str) -> None:
    """Quien puede autorizarlo lo rechaza con motivo: no mueve existencias, queda en el
    historial de cambios y avisa a quien lo pidió."""
    motivo = _motivo(motivo)
    _exigir_por_autorizar(quien, ajuste)
    resolver(quien, ajuste, EstadoDeAjuste.RECHAZADO, motivo)
    historial.registrar(
        quien,
        f"Rechazó el {ajuste} en {_donde(ajuste)}: {motivo}",
        detalle={"ajuste": ajuste.pk, "obra": ajuste.insumo.obra_id},
    )
    _avisar(quien, ajuste, f"{quien} rechazó tu {ajuste}: {motivo}", a=[ajuste.solicitado_por])


def aplicar(quien, ajuste: Ajuste, *, costo_de_sobrante=None) -> Movimiento:
    """Lleva el ajuste al libro sin revisar permisos ni estado (para `almacen.conteos`, que lo
    llama dentro de su unidad de trabajo). En menos sale al costo promedio; en más entra a
    `costo_de_sobrante(insumo)` si se da y, si no, al costo promedio o, si el insumo nunca ha
    entrado, al costo de Opus. Abre la unidad antes de leer el costo: un movimiento que corre a
    la vez termina antes y el ajuste se valúa al promedio que ese movimiento deja. Si el libro
    lo rechaza: `libro.MovimientoRechazado`."""
    # Al libro va lo que el ajuste dice en unidad de Opus, no `cantidad × factor` de nuevo: el
    # de un conteo físico es la diferencia exacta y su `cantidad` es esa diferencia ya
    # redondeada en la unidad del renglón (volver a convertirla dejaría un residuo).
    insumo, en_opus = ajuste.insumo, unidades.Cantidad(ajuste.cantidad_en_opus)
    with libro.unidad_de_trabajo([insumo]) as trabajo:
        if not ajuste.en_mas:
            return trabajo.salida(insumo, en_opus, origen=ajuste, quien=quien)
        if costo_de_sobrante:
            costo = costo_de_sobrante(insumo)
        else:  # el costo promedio o, si nunca ha entrado, el de Opus
            promedio = trabajo.costo_promedio(insumo)
            costo = insumo.costo if promedio is None else promedio
        return trabajo.entrada(insumo, en_opus, costo_unitario=costo, origen=ajuste, quien=quien)


def resolver(quien, ajuste: Ajuste, estado, motivo: str = "") -> None:
    ajuste.estado = estado
    ajuste.resuelto_por = quien
    ajuste.resuelto_en = timezone.now()
    ajuste.motivo_de_rechazo = motivo
    ajuste.save(update_fields=["estado", "resuelto_por", "resuelto_en", "motivo_de_rechazo"])


def valuar(ajuste: Ajuste) -> Decimal:
    """Importe del ajuste (sin IVA): al costo con que se movió si ya se aplicó, o al que se
    movería hoy si sigue por autorizar o se rechazó."""
    return importes([ajuste])[ajuste.pk]


def importes(lista: list[Ajuste], *, costo_de_sobrante=None) -> dict[int, Decimal]:
    """`valuar` de cada ajuste (con su insumo), en dos consultas para todos: una bandeja o un
    conteo no valúa renglón por renglón. `costo_de_sobrante(insumo)`, si se da, es el precio al
    que entraría un ajuste en más que aún no se mueve (el del inventario inicial, como en
    `aplicar`)."""
    movidos = {m.origen_id: m for m in libro.de_los_origenes(lista)}
    costos = libro.costos_promedio_de({ajuste.insumo_id for ajuste in lista})
    valuados = {}
    for ajuste in lista:
        movimiento = movidos.get(ajuste.pk)
        if movimiento:
            valuados[ajuste.pk] = _importe(movimiento.cantidad, movimiento.costo_unitario)
            continue
        if ajuste.en_mas and costo_de_sobrante:
            valuados[ajuste.pk] = _importe(
                ajuste.cantidad_en_opus, costo_de_sobrante(ajuste.insumo)
            )
            continue
        costo = costos.get(ajuste.insumo_id)
        if costo is None:  # nunca ha entrado: el sobrante entraría al costo de Opus
            costo = ajuste.insumo.costo if ajuste.en_mas else Decimal(0)
        valuados[ajuste.pk] = _importe(ajuste.cantidad_en_opus, costo)
    return valuados


def _exigir_por_autorizar(quien, ajuste: Ajuste) -> None:
    """Bloquea el ajuste (dos autorizaciones a la vez se forman en fila) y revisa que siga por
    autorizar y que `quien` pueda resolverlo."""
    Ajuste.objects.select_for_update(of=("self",)).filter(pk=ajuste.pk).exists()
    ajuste.refresh_from_db(fields=["estado", "conteo"])
    if ajuste.estado != EstadoDeAjuste.POR_AUTORIZAR:
        raise AjusteRechazado(f"El {ajuste} no está por autorizar.")
    if ajuste.conteo_id:
        raise AjusteRechazado(f"El {ajuste} se autoriza o rechaza con su conteo físico.")
    if not le_toca_autorizar(quien, ajuste):
        raise AjusteRechazado(
            "No puedes autorizar este ajuste: nadie autoriza lo que solicitó, salvo dirección."
        )


def exigir_sin_pendientes(trabajo: libro.UnidadDeTrabajo, insumos) -> None:
    """Una clave no tiene en su almacén dos ajustes por autorizar, los haya pedido la obra que sea:
    el segundo se calcularía sobre una
    existencia que el primero todavía va a cambiar. Corre dentro de la unidad de trabajo que ya
    tiene los insumos (`trabajo`): dos solicitudes, o una solicitud y lo contado en un conteo,
    de la misma clave a la vez se forman en fila y la segunda ya ve a la primera."""
    insumos = list(insumos)
    trabajo.exigir(insumos)
    pendiente = (
        Ajuste.objects.filter(
            insumo__clave__in={insumo.clave for insumo in insumos},
            insumo__obra__in=almacenes.obras_de_los_que_surten({i.obra_id for i in insumos}),
            estado=EstadoDeAjuste.POR_AUTORIZAR,
        )
        .select_related("insumo", "conteo")
        .first()
    )
    if pendiente and pendiente.conteo:  # se resuelve con su conteo, no suelto
        raise AjusteRechazado(_espera_con(pendiente.conteo, pendiente.insumo))
    if pendiente:
        raise AjusteRechazado(
            f"{pendiente.insumo.descripcion} ya tiene un ajuste por autorizar: que se autorice "
            "o se rechace antes."
        )


def _motivo(motivo: str) -> str:
    motivo = (motivo or "").strip()
    if not motivo:
        raise AjusteRechazado("Escribe el motivo.")
    return motivo


def _importe(cantidad: Decimal, costo: Decimal) -> Decimal:
    return (cantidad * costo).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _avisar(quien, ajuste: Ajuste, texto: str, **a_quienes) -> None:
    """Un aviso de `quien` sobre el ajuste, uno por persona, con la liga a su renglón."""
    avisos_del_almacen.avisar(
        ajuste.insumo.obra,
        texto,
        de=quien,
        enlace=lambda obra: enlace(ajuste, obra),
        abre=AJUSTES.abre,
        **a_quienes,
    )


def _donde(ajuste: Ajuste) -> str:
    """La obra, o el almacén si surte a varias, para el historial."""
    obra = ajuste.insumo.obra
    comun = almacenes.comun(obra)
    return f"el almacén {comun}" if comun else str(obra)
