"""Requisición propuesta (ADR 0013): la que la app arma desde el programa de suministros de una
semana de la obra. `compras` no conoce el programa: lo que se propone lo calcula
`programa.propuestas` y aquí solo se guarda, con las reglas de la requisición.

    de(obra, semana) -> Requisicion | None          # la propuesta sin enviar de esa semana
    de_la_obra(obra) -> QuerySet[Requisicion]        # las propuestas sin enviar, por semana
    crear(obra, semana, propuestos, *, necesidades, avance=None, resta_existencia=True,
          reemplazar=False) -> Requisicion
    Propuesto(insumo, partida, cantidad)             # un renglón, en unidad de Opus
    necesidades_al_generar(propuesta) -> {(pk del insumo, pk de la partida): Decimal}
    avance_al_generar(propuesta) -> {(pk de la partida, pk del lote): paso}
    sin_restar(requisicion, insumo) -> SinRestar | None  # la existencia que no se restó

    registrar_revision(fuente | None) -> fuente anterior | None
    revision(requisicion) -> Revision | None         # ¿cambió lo que pide desde que se generó?

La `semana` es la fecha de inicio de la semana de la obra. A lo más hay una propuesta por obra y
semana (la base lo garantiza aunque dos la generen a la vez): `crear` rechaza otra con
`YaHayPropuesta` salvo que se pida `reemplazar`, que descarta la anterior con sus ediciones. La
propuesta no cuenta para la regla de un borrador por usuario y obra, y no tiene dueño
(`pedida_por` vacío) hasta que alguien la envía con `requisiciones.enviar`. Se edita, envía y
descarta con `compras.requisiciones`, como un borrador.

Cada renglón se crea en la unidad por omisión de requisición del insumo en la obra
(`almacen.unidades.por_omision`; la propuesta no la anota), con la cantidad exacta que se propone
pasada a los decimales de la captura como al sumar o al editar
(`requisiciones.a_la_unidad_del_renglon`): al medio hacia arriba, o hacia abajo si solo así cabe en
el saldo por requisitar de su partida. Si en esa unidad queda en 0, en la de Opus; si tampoco en
ella hay a esos decimales una cantidad que quepa, la exacta. Guarda en `cantidad_propuesta` lo que
propuso el programa, en unidad de Opus (lo escrito, si fue hacia abajo:
`requisiciones.como_se_escribio`), y lo exacto, por insumo y partida de control, en la requisición
(`Requisicion.propuso`): de ahí parte al pasar a otra unidad. `necesidades` es lo que pedía el
programa al generarla, por insumo y partida de control, y `avance`, el avance validado del que
partía, por partida y lote; se guardan para avisar si el programa cambió sin confundirlo con el
avance que se capture después. Esa revisión es un punto de extensión (`programa` registra la
suya): `revision` devuelve `None` si no hay fuente o si la requisición no es una propuesta sin
enviar. Dice por separado dos motivos, el programa cambió o control de obra cerró el saldo inicial
de avance después de generarla, y la pantalla dice un aviso por motivo y marca los renglones de los
dos.
Con el saldo inicial de avance de la obra abierto, la revisión trae su aviso y ningún enlace para
generarla de nuevo; la pantalla lo dice arriba.

**La existencia que no se restó** (spec #210). En una obra que comparte almacén, lo propuesto no
descuenta la existencia; quien genera lo dice (`resta_existencia`) y la propuesta lo guarda en
`Requisicion.programa` (`existencia_sin_restar`). Sin esa marca, sí se restó: la llevan solo las que
no. `sin_restar` da entonces, mientras no se envíe, lo que hay hoy del insumo. Manda la marca y no
si la obra comparte hoy: conectarla o separarla no cambia cómo se hizo la cuenta de la que ya había.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction

from almacen import almacenes, libro, unidades
from almacen.cifras import cifra
from almacen.models import TipoDeDocumento, UnidadDeCompra
from almacen.unidades import OPUS, Cantidad, Unidad
from compras import requisiciones, saldo
from compras.models import (
    EstadoDeRequisicion,
    RenglonDeRequisicion,
    Requisicion,
    es_requisitable,
)
from compras.saldo import CERO, Saldo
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


@dataclass(frozen=True)
class SinRestar:
    """Lo que hay hoy de un insumo, en su unidad de Opus (`unidad`), en el almacén de la obra de
    una propuesta que no lo restó. `comun`: si ese almacén surte hoy también a otra obra (puede ya
    no ser así, si la obra se separó después de generarla)."""

    existencia: Decimal
    unidad: str
    comun: bool

    @property
    def nota(self) -> str:
        """Lo que se lee del insumo en la propuesta. Una existencia que en pantalla sería «0» se
        dice como que no hay."""
        almacen = "el almacén común" if self.comun else "el almacén de la obra"
        hay = cifra(self.existencia)
        if hay == "0":
            return f"Hoy no hay existencia en {almacen}. La propuesta no la resta."
        no_se_resto = "no se restó" if hay == "1" else "no se restaron"
        return f"Hay {hay} {self.unidad} en {almacen}: {no_se_resto}."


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
    resta_existencia: bool = True,
    reemplazar: bool = False,
) -> Requisicion:
    """La propuesta de la `semana` con un renglón por cada `Propuesto`. `necesidades` y
    `avance` se guardan para la revisión (`necesidades_al_generar`, `avance_al_generar`) en
    `Requisicion.programa`, que guarda también lo que propuso el programa, exacto y por insumo y
    partida de control (`Requisicion.propuso`): de ahí se vuelve a sacar el «Propuesto: X» de un
    renglón (`cantidad_propuesta`) al pasarlo a otra unidad. `resta_existencia`: si a las cantidades
    de `propuestos` ya se les restó la existencia; si no, también se guarda (`sin_restar`).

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
    _validar(obra, propuestos, semana, resta_existencia)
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
                    "propuesto": {
                        f"{uno.insumo.pk}:{uno.partida.pk}": str(uno.cantidad) for uno in propuestos
                    },
                    **({} if resta_existencia else {_SIN_RESTAR: True}),
                },
            )
    except IntegrityError:  # Otro la generó al mismo tiempo.
        raise YaHayPropuesta(de(obra, semana)) from None
    por_omision = unidades.por_omision(
        {uno.insumo for uno in propuestos}, TipoDeDocumento.REQUISICION
    )
    saldos = saldo.saldos({uno.partida for uno in propuestos})
    for uno in propuestos:
        por_requisitar = saldos.get((uno.partida.pk, uno.insumo.pk), Saldo(CERO)).por_requisitar
        unidad, cantidad = _como_se_escribe(
            uno.cantidad, por_omision.get(uno.insumo.pk), OPUS.tope_desde_opus(por_requisitar)
        )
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
            cantidad_propuesta=requisiciones.como_se_escribio(uno.cantidad, cantidad, en),
        )
    return propuesta


def _como_se_escribe(
    exacta: Decimal, unidad: UnidadDeCompra | None, cabe: Decimal
) -> tuple[UnidadDeCompra | None, Decimal]:
    """En qué unidad y con qué cantidad va el renglón de lo propuesto (`exacta`, en unidad de Opus)
    si a su partida le caben `cabe`: en `unidad` o, si en ella queda en 0 o solo cabría 0, en la de
    Opus; si tampoco ahí, la exacta, con más decimales que los de la captura (0.00007 bulto con
    ese mismo saldo)."""
    for en in (unidad, None):
        a = Unidad.de(en)
        cantidad = requisiciones.a_la_unidad_del_renglon(Cantidad(exacta), a, cabe)
        rebasa_por_redondeo = exacta <= cabe < Cantidad(cantidad, a).en_opus
        if cantidad and not rebasa_por_redondeo:
            return en, cantidad
    return None, exacta


def _validar(obra, propuestos: list[Propuesto], semana: date, resta_existencia: bool) -> None:
    if not propuestos:
        lo_cubre = (
            "la existencia y lo pedido sin recibir ya lo cubren"
            if resta_existencia
            else "lo pedido sin recibir ya lo cubre"
        )
        raise PropuestaRechazada(
            f"La semana del {fecha(semana)} no deja nada que requisitar: el programa no pide "
            f"insumos o {lo_cubre}."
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


# La llave de `Requisicion.programa` de la propuesta a la que no se le restó la existencia.
_SIN_RESTAR = "existencia_sin_restar"


def sin_restar(requisicion: Requisicion, insumo: Insumo) -> SinRestar | None:
    """Lo que hay hoy de `insumo` (de la obra de la requisición) en su almacén, si es una propuesta
    sin enviar que se generó sin restarlo; si no, None, sin consultar nada."""
    if not requisicion.es_propuesta or not (requisicion.programa or {}).get(_SIN_RESTAR):
        return None
    comun = almacenes.comun(requisicion.obra) is not None
    return SinRestar(libro.existencia(insumo), insumo.unidad, comun)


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
