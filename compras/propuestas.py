"""Requisición propuesta (ADR 0013): la que la app arma desde el programa de suministros de una
semana de la obra. `compras` no conoce el programa: lo que se propone lo calcula
`programa.propuestas` y aquí solo se guarda, con las reglas de la requisición.

    de(obra, semana) -> Requisicion | None          # la propuesta sin enviar de esa semana
    de_la_obra(obra) -> QuerySet[Requisicion]        # las propuestas sin enviar, por semana
    crear(obra, semana, propuestos, *, necesidades, avance=None, reemplazar=False) -> Requisicion
    Propuesto(insumo, partida, cantidad)             # un renglón, en unidad de Opus
    necesidades_al_generar(propuesta) -> {(pk del insumo, pk de la partida): Decimal}
    avance_al_generar(propuesta) -> {(pk de la partida, pk del lote): paso}

    registrar_revision(fuente | None) -> fuente anterior | None
    revision(requisicion) -> Revision | None         # ¿cambió lo que pide desde que se generó?

La `semana` es la fecha de inicio de la semana de la obra. A lo más hay una propuesta por obra y
semana (la base lo garantiza aunque dos la generen a la vez): `crear` rechaza otra con
`YaHayPropuesta` salvo que se pida `reemplazar`, que descarta la anterior con sus ediciones. La
propuesta no cuenta para la regla de un borrador por usuario y obra, y no tiene dueño
(`pedida_por` vacío) hasta que alguien la envía con `requisiciones.enviar`. Se edita, envía y
descarta con `compras.requisiciones`, como un borrador.

Cada renglón se crea en la unidad por omisión de requisición del insumo en la obra
(`almacen.unidades.por_omision`; la propuesta no la anota), con la cantidad convertida a los
decimales de la captura; si así no llega a ellos, en la de Opus. Guarda en `cantidad_propuesta`
lo que propuso el programa, en unidad de Opus; `necesidades` es lo que pedía el programa al
generarla, por insumo y partida de control, y `avance`, el avance validado del que partía, por
partida y lote; se guardan para avisar si el programa cambió sin confundirlo con el avance que se
capture después. Esa revisión es un punto de extensión (`programa` registra la suya): `revision`
devuelve `None` si no hay fuente o si la requisición no es una propuesta sin enviar. Dice por
separado dos motivos, el programa cambió o control de obra cerró el saldo inicial de avance
después de generarla, y la pantalla dice un aviso por motivo y marca los renglones de los dos.
Con el saldo inicial de avance de la obra abierto, la revisión trae su aviso y ningún enlace para
generarla de nuevo; la pantalla lo dice arriba.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction

from almacen import unidades
from almacen.models import TipoDeDocumento
from almacen.unidades import Unidad
from compras.models import (
    DECIMALES_DE_LA_CAPTURA,
    EstadoDeRequisicion,
    RenglonDeRequisicion,
    Requisicion,
    es_requisitable,
)
from cuentas.fechas import fecha
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.vigente import Cargo


class PropuestaRechazada(Exception):
    """La propuesta no se puede generar; el mensaje es para quien lo intentó."""


class YaHayPropuesta(PropuestaRechazada):
    """La obra ya tiene la propuesta de esa semana: generar otra la descarta, con confirmación."""

    def __init__(self, propuesta: Requisicion):
        super().__init__(
            f"Ya hay una requisición propuesta de la semana del {fecha(propuesta.semana)}: "
            "generarla de nuevo la descarta con sus ediciones."
        )
        self.propuesta = propuesta


@dataclass(frozen=True)
class Propuesto:
    """Un renglón de la propuesta: `cantidad` de `insumo` (en unidad de Opus) cargada a la
    partida de control (en su lote de hoy)."""

    insumo: Insumo
    partida: PartidaDeControl
    cantidad: Decimal


@dataclass(frozen=True)
class Revision:
    """Si el programa de la semana cambió desde que se generó la propuesta (`cambio`), si lo
    que pide cambió solo porque control de obra cerró después el saldo inicial de avance
    (`cierre`), cuáles de sus renglones (pk) piden ahora otra cosa, por cualquiera de los dos, y
    adónde ir para volver a generarla (vacío si su semana ya pasó, o si el saldo inicial de
    avance de la obra está abierto, y no se puede). `aviso_del_saldo`: el aviso de quien revisa
    mientras ese saldo está abierto (vacío si no): la propuesta pide desde un avance en 0 y no se
    genera de nuevo hasta el cierre."""

    cambio: bool
    renglones: frozenset[int]
    enlace: str
    aviso_del_saldo: str = ""
    cierre: bool = False


def de(obra, semana: date) -> Requisicion | None:
    return Requisicion.objects.filter(
        obra=obra, semana=semana, estado=EstadoDeRequisicion.PROPUESTA
    ).first()


def de_la_obra(obra):
    return Requisicion.objects.filter(obra=obra, estado=EstadoDeRequisicion.PROPUESTA).order_by(
        "semana"
    )


@transaction.atomic
def crear(
    obra,
    semana: date,
    propuestos: list[Propuesto],
    *,
    necesidades: dict[tuple[int, int], Decimal],
    avance: dict[tuple[int, int | None], int] | None = None,
    reemplazar: bool = False,
) -> Requisicion:
    """La propuesta de la `semana` con un renglón por cada `Propuesto`. `necesidades` y
    `avance` se guardan para la revisión (`necesidades_al_generar`, `avance_al_generar`).

    Si ya hay una, `YaHayPropuesta` o, con `reemplazar`, la borra con sus renglones y arma la
    nueva (que no conserva nada de la anterior). Sin nada que proponer, `PropuestaRechazada`.

    Toma el candado de la propuesta anterior, como `requisiciones.enviar`: si alguien la está
    enviando, espera y, ya enviada, no la toca. Dos que generan a la vez la misma semana sin
    propuesta chocan en la base y el segundo recibe `YaHayPropuesta`."""
    anterior = (
        Requisicion.objects.select_for_update(of=("self",))
        .filter(obra=obra, semana=semana, estado=EstadoDeRequisicion.PROPUESTA)
        .first()
    )
    if anterior is not None and not reemplazar:
        raise YaHayPropuesta(anterior)
    _validar(obra, propuestos, semana)
    if anterior is not None:
        anterior.delete()
    try:
        with transaction.atomic():
            propuesta = Requisicion.objects.create(
                obra=obra,
                pedida_por=None,
                estado=EstadoDeRequisicion.PROPUESTA,
                semana=semana,
                programa={
                    "necesidades": {
                        f"{insumo}:{partida}": str(cantidad)
                        for (insumo, partida), cantidad in necesidades.items()
                    },
                    "avance": {
                        f"{partida}:{'' if lote is None else lote}": paso
                        for (partida, lote), paso in (avance or {}).items()
                    },
                },
            )
    except IntegrityError:  # Otro la generó al mismo tiempo.
        raise YaHayPropuesta(de(obra, semana)) from None
    por_omision = unidades.por_omision(
        {uno.insumo for uno in propuestos}, TipoDeDocumento.REQUISICION
    )
    for uno in propuestos:
        unidad = por_omision.get(uno.insumo.pk)
        cantidad = Unidad.de(unidad).desde_opus(uno.cantidad, decimales=DECIMALES_DE_LA_CAPTURA)
        if not cantidad:  # en esa unidad no llega a los decimales de la captura
            unidad, cantidad = None, uno.cantidad
        en = Unidad.de(unidad)
        RenglonDeRequisicion.objects.create(
            requisicion=propuesta,
            insumo=uno.insumo,
            partida=uno.partida,
            lote_id=uno.partida.lote_id,
            unidad_de_compra=unidad,
            unidad=en.nombre_en(uno.insumo),
            factor=en.factor,
            cantidad=cantidad,
            cantidad_propuesta=uno.cantidad,
        )
    return propuesta


def _validar(obra, propuestos: list[Propuesto], semana: date) -> None:
    if not propuestos:
        raise PropuestaRechazada(
            f"La semana del {fecha(semana)} no deja nada que requisitar: el programa no pide "
            "insumos o la existencia y lo pedido sin recibir ya lo cubren."
        )
    cargos = vigente.admite_cargos(obra.pk, list({p.partida for p in propuestos}))
    for uno in propuestos:
        if uno.cantidad <= 0 or uno.insumo.obra_id != obra.pk or not es_requisitable(uno.insumo):
            raise PropuestaRechazada(f"«{uno.insumo}» no se puede proponer.")
        if cargos[uno.partida] is not Cargo.ADMITE:
            raise PropuestaRechazada(f"«{uno.partida}» no admite requisiciones.")


def necesidades_al_generar(propuesta: Requisicion) -> dict[tuple[int, int], Decimal]:
    """Lo que pedía el programa al generar la propuesta: {(pk del insumo, pk de la partida de
    control): cantidad en unidad de Opus}."""
    resultado = {}
    for clave, cantidad in (propuesta.programa or {}).get("necesidades", {}).items():
        insumo, partida = clave.split(":")
        resultado[(int(insumo), int(partida))] = Decimal(cantidad)
    return resultado


def avance_al_generar(propuesta: Requisicion) -> dict[tuple[int, int | None], int]:
    """El avance validado del que partía el programa al generar la propuesta: {(pk de la partida
    de control, pk del lote o None): paso}."""
    resultado = {}
    for clave, paso in (propuesta.programa or {}).get("avance", {}).items():
        partida, lote = clave.split(":")
        resultado[(int(partida), int(lote) if lote else None)] = paso
    return resultado


Fuente = Callable[[Requisicion], Revision]
_fuente: Fuente | None = None


def registrar_revision(fuente: Fuente | None) -> Fuente | None:
    """Registra quién revisa si el programa cambió (lo hace `programa` al arrancar) y devuelve
    la fuente anterior, para que una prueba la restaure."""
    global _fuente
    anterior, _fuente = _fuente, fuente
    return anterior


def revision(requisicion: Requisicion) -> Revision | None:
    if _fuente is None or not requisicion.es_propuesta:
        return None
    return _fuente(requisicion)
