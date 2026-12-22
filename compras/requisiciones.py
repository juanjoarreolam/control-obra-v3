"""Requisiciones: el residente las arma en borrador, las envía, y compras atiende o rechaza.

Estados (`EstadoDeRequisicion`): borrador → enviada → parcialmente pedida → atendida, o
cancelada. Un usuario tiene a lo más un borrador por obra.

La **requisición propuesta** (`compras.propuestas`, ADR 0013) se edita y se envía con estas mismas
funciones: está sin enviar (`SIN_ENVIAR`) como el borrador, pero no tiene dueño (la cambia, envía
o descarta quien la vista deje: «crear, enviar y cancelar requisiciones») y al enviarla queda
pedida por quien la envía. Sus renglones propuestos guardan lo que propuso el programa
(`cantidad_propuesta`) y su cargo no se cambia; si rebasan el saldo, el motivo lo pone la app
(`motivo_de_la_app`) mientras su cantidad no pase de lo propuesto.

Un insumo lleva a lo más un renglón por partida de control y lote (ADR 0026): `agregar` suma a
ese renglón, en su unidad, en lugar de crear otro; los repetidos de antes se conservan. Lo mismo
`agregar_en_celdas` («Agregar por insumo»), que no reparte: cada cantidad va a su partida.

`editar_cantidades` cambia y quita de golpe los renglones sin enviar de un insumo, todo o nada,
con un motivo para el insumo si así rebasa el saldo, y los pasa a una unidad, una para todos; su
cargo no cambia. `quitar_insumo` quita todos los renglones de un insumo.

**Al pasar a otra unidad**, lo que cabía en el saldo sigue cabiendo: sumar a un renglón, editar y
proponer convierten con `a_la_unidad_del_renglon`, a los decimales de la captura, al medio hacia
arriba salvo que así rebase lo que el renglón puede tomar y lo exacto quepa: entonces, hacia abajo.
Lo escrito a mano no se ajusta: 0.4286 caja de 7 con 3 bulto de saldo pide motivo.

Enviada, `rechazar_insumo` (compras) y `cancelar_insumo` (quien pidió) toman de una vez, con un
motivo, lo por pedir de un insumo (`por_tomar`): sus renglones por pedir de los que nada se ha
pedido. Al rechazar, quien pidió recibe un solo aviso por el insumo.

El **tope** de la captura (el máx de la pantalla, `almacen.topes.maximo_en`) es lo por requisitar
en los lotes elegidos (`partes_del_maximo`) y, si la obra tiene compras previas sin partida de
control y su saldo (`saldos_de_la_obra`) es menor, ese. `agregar` pide motivo solo al rebasar lo
por requisitar en los lotes: lo que rebasa el saldo de la obra pero no ese se agrega sin motivo,
con un aviso.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from enum import Enum

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone

from almacen.cifras import exacta
from almacen.models import TipoDeDocumento, UnidadDeCompra
from almacen.unidades import (
    OPUS,
    Cantidad,
    NoLeAplica,
    Unidad,
    al_reabrir,
    anotar,
    aplica,
    convertir_lo_escrito,
    en_una_sola,
    no_es_la_de_hoy,
)
from compras import previas, saldo
from compras.acceso import abre_la_requisicion, ve_todas_las_requisiciones
from compras.models import (
    DECIMALES_DE_LA_CAPTURA,
    SIN_NADA_PEDIDO,
    VIVOS,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    RenglonDeRequisicion,
    Requisicion,
    es_requisitable,
)
from compras.saldo import CERO, Saldo
from cuentas.acciones import Accion
from cuentas.fechas import fecha
from obras import avisos
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.vigente import Cargo


class YaHayBorrador(Exception):
    """Quien tiene una requisición en borrador en una obra no puede crear otra ahí."""

    def __init__(self, borrador: Requisicion):
        super().__init__("Ya tienes una requisición en borrador en esta obra.")
        self.borrador = borrador


def borrador_de(quien, obra) -> Requisicion | None:
    return Requisicion.objects.filter(
        obra=obra, pedida_por=quien, estado=EstadoDeRequisicion.BORRADOR
    ).first()


def crear(quien, obra) -> Requisicion:
    """Un borrador nuevo de `quien` en `obra` (`YaHayBorrador` si ya tiene uno)."""
    existente = borrador_de(quien, obra)
    if existente is not None:
        raise YaHayBorrador(existente)
    try:
        with transaction.atomic():
            return Requisicion.objects.create(obra=obra, pedida_por=quien)
    except IntegrityError:  # Otro clic creó el borrador al mismo tiempo.
        raise YaHayBorrador(borrador_de(quien, obra)) from None


class RequisicionRechazada(Exception):
    """Lo que se intentó no se puede hacer; el mensaje es para quien lo intentó."""


class FaltaMotivo(RequisicionRechazada):
    """Lo requisitado rebasa el saldo por requisitar: se permite, pero con motivo.

    Al agregar, `por_insumo` dice qué insumos rebasan sin motivo (pk del insumo → mensaje para
    ese insumo) y, si se agregaba uno solo, `exceso` es cuánto rebasa, en la unidad en que se
    capturó. Al enviar, `renglones` son los que rebasan y no tienen motivo o lo traían escrito en
    ese envío, cada uno con lo que rebasa hoy (`rebase_de_hoy`, en la unidad de Opus: lo que
    `enviar` registraría) y lo escrito (`motivo_escrito`, vacío en el que falta).
    """

    def __init__(
        self,
        mensaje: str,
        *,
        exceso: Decimal | None = None,
        renglones=(),
        por_insumo: dict[int, str] | None = None,
    ):
        super().__init__(mensaje)
        self.exceso = exceso
        self.renglones = list(renglones)
        self.por_insumo = por_insumo or {}


@dataclass(frozen=True)
class PorAgregar:
    """Un insumo que se agrega al borrador: `cantidad` en `unidad` (None: la de Opus) y el
    motivo, por si rebasa el saldo por requisitar."""

    insumo: Insumo
    cantidad: Decimal
    unidad: UnidadDeCompra | None = None
    motivo: str = ""


def agregar(
    requisicion: Requisicion,
    partidas: list[PartidaDeControl],
    insumo: Insumo,
    cantidad: Decimal,
    *,
    unidad: UnidadDeCompra | None = None,
    motivo: str = "",
) -> list[RenglonDeRequisicion]:
    """Agrega `cantidad` de `insumo` (en `unidad`, o en la de Opus) al borrador, cargada a la
    partida de control (en su lote). `FaltaMotivo` si rebasa el saldo por requisitar y no trae
    `motivo`; en ese caso no agrega nada. Es `agregar_varios` con un solo insumo.
    """
    return agregar_varios(requisicion, partidas, [PorAgregar(insumo, cantidad, unidad, motivo)])


@transaction.atomic
def agregar_varios(
    requisicion: Requisicion,
    partidas: list[PartidaDeControl],
    por_agregar: list[PorAgregar],
) -> list[RenglonDeRequisicion]:
    """Agrega de golpe varios insumos al borrador, todos cargados a las mismas `partidas` (una
    por lote) y repartidos entre ellas como `agregar`.

    Un renglón por insumo, partida y lote (ADR 0026): donde el insumo ya tiene renglón, lo que le
    toca a esa partida se suma a él (`_Suma`), convertido a su unidad; si no, es un renglón nuevo,
    en la unidad capturada. Lo agregado a mano en una propuesta, donde el programa no propuso el
    insumo, es un renglón sin cantidad propuesta.

    Todo o nada: si alguno no se puede cargar, `RequisicionRechazada`; si alguno rebasa el
    saldo por requisitar (o está fuera de la explosión) sin motivo, `FaltaMotivo` con todos los
    que rebasan en `por_insumo`. En ambos casos no agrega ni suma nada. El motivo que se escribe
    se guarda en lo que se agrega o se suma (en el renglón que ya tenía uno, lo reemplaza),
    también donde aún no rebasa: si al enviar otro ya se llevó el saldo, ese basta. Sin él, el
    renglón al que se suma conserva el suyo, y ese basta si rebasa.

    Toma el candado del borrador (ADR 0010: la requisición, y no las partidas, que solo bloquea
    el envío): dos capturas al mismo borrador a la vez se forman en fila y la segunda ve los
    renglones de la primera al comparar con el saldo; una que llega tras el envío lo ve enviado.
    """
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    _exigir_cada_insumo_una_vez(por_agregar)
    for uno in por_agregar:
        _validar_cargo(requisicion, partidas, uno.insumo, uno.cantidad, uno.unidad)
    saldos = saldo.saldos(partidas, borrador=requisicion)
    repartos = [(uno, _reparto(uno, partidas, saldos)) for uno in por_agregar]
    return _sumar_o_crear(requisicion, repartos, saldos)


@dataclass(frozen=True)
class EnCeldas:
    """Un insumo que «Agregar por insumo» agrega en varias celdas a la vez: `cantidades`, {partida
    de control: cantidad en `unidad`} (None: la de Opus), cada una cargada a su partida (en su
    lote), tal cual, sin reparto; el motivo es uno para todas, por si alguna rebasa el saldo."""

    insumo: Insumo
    cantidades: Mapping[PartidaDeControl, Decimal]
    unidad: UnidadDeCompra | None = None
    motivo: str = ""


@transaction.atomic
def agregar_en_celdas(
    requisicion: Requisicion, por_insumo: list[EnCeldas]
) -> list[RenglonDeRequisicion]:
    """Agrega de golpe lo escrito en las celdas de varios insumos («Agregar por insumo»): un
    renglón por celda o, donde el insumo ya tiene renglón, la suma a él (ADR 0026), con las reglas
    de `agregar_varios`: las del cargo, todo o nada, el motivo por insumo (`FaltaMotivo` con
    todos los que rebasan en `por_insumo`) y bajo el candado de la requisición. El motivo del
    insumo se guarda solo en sus renglones que rebasan; los demás quedan sin él."""
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    por_insumo = [uno for uno in por_insumo if uno.cantidades]
    _exigir_cada_insumo_una_vez(por_insumo)
    for uno in por_insumo:
        # Una vez por insumo, con la menor de sus cantidades: si ella es mayor que cero, todas.
        menor = min(uno.cantidades.values())
        _validar_cargo(requisicion, list(uno.cantidades), uno.insumo, menor, uno.unidad)
    partidas = list({p.pk: p for uno in por_insumo for p in uno.cantidades}.values())
    saldos = saldo.saldos(partidas, borrador=requisicion)
    repartos = [
        (
            PorAgregar(uno.insumo, sum(uno.cantidades.values(), CERO), uno.unidad, uno.motivo),
            list(uno.cantidades.items()),
        )
        for uno in por_insumo
    ]
    # Cuánto rebasa lo dice el motivo de cada insumo en la pantalla; el rechazo, cuáles. El
    # motivo del insumo queda solo en sus renglones que rebasan (spec #622).
    return _sumar_o_crear(requisicion, repartos, saldos, de_uno=False, solo_donde_rebasa=True)


def _exigir_cada_insumo_una_vez(por_agregar) -> None:
    if not por_agregar:
        raise RequisicionRechazada("Escribe la cantidad de al menos un insumo.")
    if len({uno.insumo.pk for uno in por_agregar}) != len(por_agregar):
        raise RequisicionRechazada("Agrega cada insumo una sola vez.")


def _sumar_o_crear(
    requisicion,
    repartos,
    saldos,
    *,
    de_uno: bool | None = None,
    solo_donde_rebasa: bool = False,
) -> list[RenglonDeRequisicion]:
    """Lo que cada insumo deja en cada partida (`repartos`: [(lo que se agrega, [(partida,
    cantidad en la unidad capturada)])]), sumado al renglón que ya tiene ahí o en uno nuevo; si
    alguno rebasa sin motivo, `FaltaMotivo` y no guarda nada: con un solo insumo (o `de_uno`),
    su mensaje dice cuánto rebasa; si no, cuáles rebasan (`_falta_motivo`). El motivo, como
    `_Suma.guardar` con `solo_donde_rebasa`."""
    ya_tienen = _donde_ya_tiene_renglon(
        requisicion,
        {partida for _, reparto in repartos for partida, _ in reparto},
        [uno.insumo for uno, _ in repartos],
    )
    sumas = [_sumas(requisicion, uno, reparto, saldos, ya_tienen) for uno, reparto in repartos]
    sin_motivo = [
        (uno, exceso)
        for (uno, _), del_insumo in zip(repartos, sumas, strict=True)
        if (exceso := sum((s.exceso for s in del_insumo if s.pide_motivo), CERO)) > 0
    ]
    if sin_motivo:
        raise _falta_motivo(sin_motivo, de_uno=len(repartos) == 1 if de_uno is None else de_uno)
    for uno, _ in repartos:
        anotar(uno.insumo, TipoDeDocumento.REQUISICION, uno.unidad)
    return [
        suma.guardar(requisicion, solo_donde_rebasa=solo_donde_rebasa)
        for del_insumo in sumas
        for suma in del_insumo
    ]


@dataclass
class _Suma:
    """Lo que `agregar_varios` deja en una partida: `cantidad` de `uno`, en la unidad capturada,
    sumada a `renglon` (el que ya tenía ahí, con la suma ya puesta en memoria) o, si es None, en
    un renglón nuevo. `exceso`, en unidad de Opus, es lo que con eso rebasa el saldo; pide motivo
    si rebasa sin el escrito ni el que ya tenía el renglón. El motivo escrito se guarda en todas
    sus partidas o, `solo_donde_rebasa` («Agregar por insumo», uno para todo el insumo), solo
    donde rebasa: el renglón que no rebasa queda sin él."""

    uno: PorAgregar
    partida: PartidaDeControl
    cantidad: Decimal
    renglon: RenglonDeRequisicion | None
    exceso: Decimal
    pide_motivo: bool

    def guardar(
        self, requisicion: Requisicion, *, solo_donde_rebasa: bool = False
    ) -> RenglonDeRequisicion:
        motivo = self.uno.motivo.strip() if self.exceso > 0 or not solo_donde_rebasa else ""
        if self.renglon is not None:
            if motivo:
                self.renglon.motivo_de_exceso = motivo
            self.renglon.save()
            return self.renglon
        en = Unidad.de(self.uno.unidad)
        return RenglonDeRequisicion.objects.create(
            requisicion=requisicion,
            insumo=self.uno.insumo,
            partida=self.partida,
            lote_id=self.partida.lote_id,
            unidad_de_compra=self.uno.unidad,
            unidad=en.nombre_en(self.uno.insumo),
            factor=en.factor,
            cantidad=self.cantidad,
            motivo_de_exceso=motivo,
        )


def _donde_ya_tiene_renglon(
    requisicion, partidas, insumos
) -> dict[tuple[int, int], RenglonDeRequisicion]:
    """El renglón al que se suma lo que se agrega, por (pk de la partida, pk del insumo): el que
    propuso el programa o, si ninguno lo es, el que se capturó primero (los repetidos de antes del
    ADR 0026 se conservan). Por la partida sola: un renglón sin enviar sigue a su partida al lote
    de hoy (`enviar`)."""
    renglones = requisicion.renglones.filter(
        partida__in=partidas, insumo__in=insumos
    ).select_related("unidad_de_compra", "partida")
    elegidos: dict[tuple[int, int], RenglonDeRequisicion] = {}
    for renglon in renglones.order_by("pk"):
        clave = (renglon.partida_id, renglon.insumo_id)
        ya = elegidos.get(clave)
        if ya is None or (renglon.es_propuesto and not ya.es_propuesto):
            elegidos[clave] = renglon
    return elegidos


def _sumas(requisicion, uno: PorAgregar, reparto, saldos, ya_tienen) -> list[_Suma]:
    """Lo que `uno` deja en cada partida a la que le toca algo (`reparto`: [(partida, cantidad en
    la unidad capturada)], el de `_reparto` o el de las celdas), sumado al renglón que ya tiene
    ahí o en uno nuevo. Lo sumado pasa a la unidad del renglón a los decimales de la captura, y el
    exceso se mide con eso: con la suma, que es lo que se envía."""
    sumas = []
    motivo = uno.motivo.strip()
    for partida, q in reparto:
        if q <= 0:
            continue
        por_requisitar = saldos.get((partida.pk, uno.insumo.pk), Saldo(CERO)).por_requisitar
        renglon = ya_tienen.get((partida.pk, uno.insumo.pk))
        if renglon is None:
            exceso = _exceso(Cantidad(q, Unidad.de(uno.unidad)).en_opus, por_requisitar)
            sumas.append(_Suma(uno, partida, q, None, exceso, exceso > 0 and not motivo))
            continue
        sumado = _a_su_unidad(uno, q, renglon, por_requisitar)
        renglon.cantidad += sumado
        exceso = _exceso(Cantidad(sumado, renglon.su_unidad).en_opus, por_requisitar)
        ya_motivado = renglon.motivo_de_exceso or motivo_de_la_app(requisicion, renglon)
        sumas.append(
            _Suma(uno, partida, q, renglon, exceso, exceso > 0 and not (motivo or ya_motivado))
        )
    return sumas


def a_la_unidad_del_renglon(cantidad: Cantidad, a: Unidad, cabe: Decimal) -> Decimal:
    """`cantidad` en `a`, la unidad del renglón, a los decimales de la captura, al medio hacia
    arriba, salvo que así rebase `cabe` (lo que el renglón puede tomar sin rebasar el saldo, en
    unidad de Opus) y lo exacto quepa: entonces, hacia abajo. 3 bulto en caja de 7 son 0.4286 y, si
    solo caben 3, 0.4285. Lo que ya no cabía se convierte como siempre. Si hacia abajo quedara en
    0, también: no hay en `a` una cantidad que quepa."""
    return convertir_lo_escrito(
        cantidad.cantidad,
        cantidad.unidad,
        a,
        decimales=DECIMALES_DE_LA_CAPTURA,
        tope_de=cantidad.cantidad if cantidad.en_opus <= cabe else None,
        tope_a=a.tope_desde_opus(cabe, DECIMALES_DE_LA_CAPTURA),
    )


def como_se_escribio(propuesta: Decimal, cantidad: Decimal, a: Unidad) -> Decimal:
    """Lo que un renglón guarda como propuesto (`cantidad_propuesta`, en unidad de Opus) si
    `propuesta` se escribió como `cantidad` en `a`: lo exacto o, si se escribió hacia abajo, lo
    escrito, para que «Propuesto: …» y el motivo de la app (`motivo_de_la_app`) lean esa cifra."""
    if a.desde_opus(propuesta, decimales=DECIMALES_DE_LA_CAPTURA) == cantidad:
        return propuesta
    return Cantidad(cantidad, a).en_opus


def _a_su_unidad(
    uno: PorAgregar, cantidad: Decimal, renglon: RenglonDeRequisicion, por_requisitar: Decimal
) -> Decimal:
    """`cantidad` de `uno` (en la unidad capturada) en la del renglón al que se suma, sin pasar de
    lo que le falta al lote (`por_requisitar`, en unidad de Opus) si no pasaba
    (`a_la_unidad_del_renglon`): sumar el máx no pide motivo por un residuo del redondeo
    (`_reparto`).
    `RequisicionRechazada` si la unidad del renglón ya no aplica (su factor va contra la unidad de
    Opus anterior, ADR 0019) o si en ella queda en 0."""
    if renglon.unidad_de_compra is not None and not aplica(renglon.unidad_de_compra, uno.insumo):
        raise RequisicionRechazada(
            f"«{uno.insumo.descripcion}» ya está en {renglon.partida} en «{renglon.unidad}», que "
            "ya no aplica: pásalo a otra unidad con «Editar cantidades» antes de agregarle."
        )
    sumado = a_la_unidad_del_renglon(
        Cantidad.en(cantidad, uno.unidad), renglon.su_unidad, por_requisitar
    )
    if sumado <= 0:
        raise RequisicionRechazada(
            f"«{uno.insumo.descripcion}» ya está en {renglon.partida} en {renglon.unidad}, y en "
            "ella lo que agregas queda en 0: escribe más."
        )
    return sumado


def _reparto(uno: PorAgregar, partidas, saldos) -> list[tuple[PartidaDeControl, Decimal]]:
    """Cuánto de `uno` va a cada partida ([(partida, cantidad)], en la unidad capturada).

    Excepción declarada a «toda conversión es HALF_UP» (`almacen.unidades`): lo que le falta a
    cada lote se pasa a la unidad capturada como un tope, hacia abajo (`tope_desde_opus`), y
    no con `desde_opus`. El máx (`topes.maximo_en`) es la suma de esas mismas partes hacia abajo,
    así que `repartir` le da a cada lote a lo más lo que le falta y capturar el máx no rebasa
    ninguno: no pide motivo (historia 5). Con HALF_UP, la parte de un lote podría quedar una
    diezmilmillonésima arriba de lo suyo y pedir motivo por un residuo."""
    en = Unidad.de(uno.unidad)
    por_partida = [saldos.get((p.pk, uno.insumo.pk), Saldo(CERO)) for p in partidas]
    partes = repartir(
        uno.cantidad,
        [en.tope_desde_opus(s.por_requisitar) for s in por_partida],
        [s.explosion for s in por_partida],
    )
    return list(zip(partidas, partes, strict=True))


def _falta_motivo(sin_motivo: list[tuple[PorAgregar, Decimal]], *, de_uno: bool) -> FaltaMotivo:
    """El rechazo de lo que rebasa sin motivo ([(lo que se agrega, exceso en unidad de Opus)])."""
    por_insumo = {}
    for uno, exceso in sin_motivo:
        en = Unidad.de(uno.unidad)
        por_insumo[uno.insumo.pk] = (
            f"Rebasa el saldo por requisitar por {exacta(en.desde_opus(exceso))} "
            f"{en.nombre_en(uno.insumo)}: escribe el motivo."
        )
    if de_uno:
        ((uno, exceso),) = sin_motivo
        mensaje = por_insumo[uno.insumo.pk]
        return FaltaMotivo(
            mensaje, exceso=Unidad.de(uno.unidad).desde_opus(exceso), por_insumo=por_insumo
        )
    nombres = [uno.insumo.descripcion for uno, _ in sin_motivo]
    if len(nombres) == 1:
        mensaje = f"{nombres[0]} rebasa el saldo por requisitar: escribe el motivo."
    else:
        mensaje = (
            f"{', '.join(nombres[:-1])} y {nombres[-1]} rebasan el saldo por requisitar: "
            "escribe el motivo de cada uno."
        )
    return FaltaMotivo(mensaje, por_insumo=por_insumo)


def saldos_de_la_obra(requisicion: Requisicion, insumos) -> dict[int, Saldo | None]:
    """El saldo de la obra de cada uno de los `insumos`, por su pk: `None` si no tiene compras
    previas sin partida de control (sin ellas, el de las partidas ya lo dice todo). Una consulta
    dice cuáles las tienen y, si alguno, la explosión de la obra se lee una vez para todos."""
    con_previas = previas.con_sin_partida(requisicion.obra, insumos)
    de_la_obra = saldo.de_la_obra(requisicion.obra, borrador=requisicion) if con_previas else {}
    return {
        i.pk: de_la_obra.get(i.pk, Saldo(CERO)) if i.pk in con_previas else None for i in insumos
    }


def partes_del_maximo(
    saldos: Mapping[saldo.Clave, Saldo], partidas: list[PartidaDeControl], insumo: Insumo
) -> list[Decimal]:
    """Las partes del máx de la captura (`almacen.topes.maximo_en`): lo por requisitar en cada
    lote elegido, en la de Opus, de los `saldos` de esos lotes (`saldo.saldos`, que la pantalla
    lee una vez para todos sus insumos). Lo más que `agregar` acepta sin motivo es su suma."""
    return [saldos.get((p.pk, insumo.pk), Saldo(CERO)).por_requisitar for p in partidas]


def repartir(cantidad: Decimal, faltan: list[Decimal], pesos: list[Decimal]) -> list[Decimal]:
    """Reparte `cantidad` entre varios lotes según lo que le falta a cada uno.

    Si alcanza para todos, en proporción a lo que falta, sin que ninguno pase lo suyo; si es
    más, cada uno recibe lo que le falta y lo que sobra va en proporción a `pesos` (la
    explosión de cada lote). Redondea a los decimales con que se capturó la cantidad («100» en
    enteros, «12.5» en décimos) y la suma es exactamente `cantidad`.

    Si alcanza pero, a esos decimales, el resto no se puede repartir sin pasar a un lote de lo
    suyo, reparte con un decimal más, y así hasta los de la captura (`DECIMALES_DE_LA_CAPTURA`):
    13 entre tres lotes de 4.5 da 4.4, 4.3 y 4.3, no 5, 4 y 4. Solo si ni a esos decimales cabe
    (lo que falta llega a 10 decimales: 0.0013 entre tres lotes de 0.00044), el resto va a los
    lotes aunque pasen de lo suyo, a los decimales de lo escrito, como si no se hubiera bajado:
    3 entre lotes de 1.00005, 1.00005 y 0.9999 da 1, 1 y 1, no 1.0001, 1 y 0.9999. Lo que pasa
    del total se reparte también a los decimales de lo escrito.
    """
    faltan = [max(f, CERO) for f in faltan]
    total = sum(faltan, CERO)
    decimales = max(-cantidad.as_tuple().exponent, 0)
    if not 0 < cantidad <= total:
        sobra = cantidad - total
        suma = sum(pesos, CERO)
        pesos = pesos if suma > 0 else [Decimal(1)] * len(faltan)
        suma = suma if suma > 0 else Decimal(len(faltan))
        ideales = [f + sobra * p / suma for f, p in zip(faltan, pesos, strict=True)]
        return _al_paso(cantidad, ideales, decimales)
    ideales = [cantidad * f / total for f in faltan]
    a_lo_escrito = None
    for a_decimales in range(decimales, max(decimales, DECIMALES_DE_LA_CAPTURA) + 1):
        partes = _al_paso(cantidad, ideales, a_decimales, faltan)
        if all(parte <= falta for parte, falta in zip(partes, faltan, strict=True)):
            return partes
        if a_lo_escrito is None:
            a_lo_escrito = partes
    return a_lo_escrito


def _al_paso(
    cantidad: Decimal, ideales: list[Decimal], decimales: int, faltan: list[Decimal] | None = None
) -> list[Decimal]:
    """Las partes de `cantidad` a `decimales`: cada `ideal` hacia abajo, y el resto, un paso a la
    vez, a las que más quedaron abajo de su ideal. Con `faltan`, sin pasar a ninguna de lo suyo
    mientras se pueda; si no se puede, el resto va igual."""
    paso = Decimal(1).scaleb(-decimales)
    partes = [(i / paso).to_integral_value(ROUND_FLOOR) * paso for i in ideales]
    resto = cantidad - sum(partes, CERO)
    orden = sorted(range(len(partes)), key=lambda k: (partes[k] - ideales[k], k))
    cupo = True
    while resto >= paso:
        antes = resto
        for k in orden:
            if resto < paso:
                break
            if not cupo or faltan is None or partes[k] + paso <= faltan[k]:
                partes[k] += paso
                resto -= paso
        if resto == antes:
            cupo = False
    return partes


@dataclass(frozen=True)
class Envio:
    """Lo que dejó `enviar`: la requisición ya enviada y, si algún renglón siguió a su partida a
    otro lote, el aviso para quien la envió (vacío si ninguno)."""

    requisicion: Requisicion
    aviso_de_lotes: str


@transaction.atomic
def enviar(quien, requisicion: Requisicion, *, motivos: dict[int, str] | None = None) -> Envio:
    """Manda el borrador (o la propuesta) a compras con el siguiente folio de la obra. La
    propuesta queda pedida por `quien`.

    La partida de control de cada renglón debe seguir vigente; si no, `RequisicionRechazada` con
    un mensaje que nombra esos renglones. Un renglón sin enviar aún no está cargado, así que sigue
    a su partida y queda en su lote de hoy, aunque una versión la haya movido después de
    agregarlo; `Envio.aviso_de_lotes` lo dice, para que el cargo no cambie de lote en silencio.

    Vuelve a comparar con el saldo (otros pudieron enviar mientras tanto) con `lo_que_rebasa`: los
    renglones que lo rebasan necesitan motivo, el que les vale o uno en `motivos` (pk del renglón
    → motivo); si falta alguno, `FaltaMotivo` con esos renglones y los que rebasan con el suyo en
    `motivos` (`motivo_escrito`: no se guarda, la pantalla lo conserva), cada uno con cuánto rebasa
    (`rebase_de_hoy`), y no se envía; a lo propuesto que no pasa de lo que propuso el programa el
    motivo se lo pone la app (`motivo_de_la_app`). Lo que rebasa queda en `renglon.exceso` y se
    avisa a compras y dirección (quienes pueden emitir o autorizar pedidos en la obra), con liga a
    la requisición solo a quien la abre (#277); el renglón que no rebasa se envía sin motivo de
    exceso, aunque lo trajera.
    """
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    _exigir_que_la_arme(quien, requisicion, "Solo quien pidió la requisición la envía.")
    renglones = list(
        requisicion.renglones.select_related(
            "insumo", *vigente.para_nombrar(partida="partida", lote="lote")
        )
    )
    if not renglones:
        raise RequisicionRechazada("La requisición no tiene renglones.")
    # El saldo se compara con las partidas bloqueadas: dos envíos que tocan la misma se forman
    # en fila y el segundo ve lo que requisitó el primero.
    _bloquear_saldos(renglones)
    _exigir_cargos_vigentes(requisicion, renglones)
    motivos = {pk: m.strip() for pk, m in (motivos or {}).items() if m and m.strip()}
    rebases = lo_que_rebasa(requisicion, renglones)
    if any(rebases[r.pk].pide_motivo and r.pk not in motivos for r in renglones):
        por_escribir = [
            r
            for r in renglones
            if rebases[r.pk].pide_motivo or (rebases[r.pk].exceso > 0 and r.pk in motivos)
        ]
        for renglon in por_escribir:  # lo que «Antes de enviar» dice
            renglon.rebase_de_hoy = rebases[renglon.pk]
            renglon.motivo_escrito = motivos.get(renglon.pk, "")
        raise FaltaMotivo(
            "Estos renglones rebasan el saldo por requisitar: escribe el motivo.",
            renglones=por_escribir,
        )
    aviso_de_lotes = _aviso_de_lotes(renglones)
    for renglon in renglones:
        renglon.exceso = rebases[renglon.pk].exceso or None
        if renglon.exceso:
            renglon.motivo_de_exceso = motivos.get(renglon.pk) or rebases[renglon.pk].motivo
        else:
            renglon.motivo_de_exceso = ""  # el motivo es de lo que rebasa
        renglon.lote_id = renglon.partida.lote_id  # el de hoy: una versión pudo moverla
        renglon.save(update_fields=["exceso", "motivo_de_exceso", "lote"])

    # El folio se toma con la obra bloqueada, como la bolsa: dos envíos a la vez se forman en
    # fila y el segundo ve el folio del primero (bloquear la última requisición no basta: en el
    # primer envío no hay ninguna).
    Obra.objects.select_for_update(of=("self",)).filter(pk=requisicion.obra_id).first()
    ultimo = Requisicion.objects.filter(obra=requisicion.obra_id).aggregate(n=Max("numero"))["n"]
    requisicion.numero = (ultimo or 0) + 1
    if requisicion.es_propuesta:
        requisicion.pedida_por = quien
    requisicion.estado = EstadoDeRequisicion.ENVIADA
    requisicion.enviada_en = timezone.now()
    requisicion.save()

    rebasan = sum(1 for r in renglones if r.exceso)
    if rebasan:
        avisos.avisar(
            requisicion.obra,
            f"{requisicion} de {requisicion.pedida_por} rebasa el saldo por requisitar en "
            f"{rebasan} {'renglón' if rebasan == 1 else 'renglones'}.",
            a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
            de=quien,
            enlace=reverse("compras:requisicion", args=[requisicion.pk]),
            # `abre_la_requisicion` para la enviada, sin su autor: quien la envió no recibe el
            # aviso, así que basta con quien ve todas las de la obra.
            abre=ve_todas_las_requisiciones,
        )
    return Envio(requisicion, aviso_de_lotes)


def _aviso_de_lotes(renglones) -> str:
    """Los renglones que al enviarse dejan el lote que guardaron por el de hoy de su partida,
    con los dos lotes; vacío si ninguno. Se pregunta antes de cambiarles el lote."""
    cambios = [
        f"«{r.insumo} · {r.partida.nombre}», de {_nombre_de_lote(r.lote)} a "
        f"{_nombre_de_lote(r.partida.lote)}"
        for r in renglones
        if r.lote_id != r.partida.lote_id
    ]
    if not cambios:
        return ""
    return (
        "Estos renglones cambiaron de lote porque una versión movió su partida: "
        f"{'; '.join(cambios)}."
    )


def _nombre_de_lote(lote) -> str:
    return "ningún lote" if lote is None else lote.nombre


@transaction.atomic
def cancelar_renglon(quien, renglon: RenglonDeRequisicion, motivo: str) -> None:
    """Quien pidió cancela un renglón de una requisición enviada, con motivo, mientras no esté
    pedido. (Sin enviar, se quita: `editar_cantidades` o `quitar_insumo`.)"""
    if quien != renglon.requisicion.pedida_por:
        raise RequisicionRechazada("Solo quien pidió la requisición cancela sus renglones.")
    _resolver(quien, renglon, EstadoDeRenglon.CANCELADO, motivo)


@transaction.atomic
def rechazar_renglon(quien, renglon: RenglonDeRequisicion, motivo: str) -> None:
    """Compras rechaza un renglón, con motivo, mientras no esté pedido; quien pidió recibe un
    aviso. Quién puede rechazar lo decide la vista (`Accion.RECHAZAR_REQUISICIONES`)."""
    _resolver(quien, renglon, EstadoDeRenglon.RECHAZADO, motivo)
    _avisar_el_rechazo(quien, [renglon])


def _avisar_el_rechazo(quien, rechazados: list[RenglonDeRequisicion]) -> None:
    """Un solo aviso a quien pidió por los renglones rechazados de un insumo: con uno, su insumo y
    su cargo; con varios, cuántos."""
    (requisicion,) = {renglon.requisicion for renglon in rechazados}
    uno = rechazados[0]
    if len(rechazados) == 1:
        que = f"{uno.insumo} ({uno.cargado_a})"
    else:
        que = f"{len(rechazados)} renglones de {uno.insumo.descripcion}"
    avisos.avisar(
        requisicion.obra,
        f"Compras rechazó {que} de {requisicion}: {uno.motivo}",
        a=[requisicion.pedida_por],
        de=quien,
        enlace=reverse("compras:requisicion", args=[requisicion.pk]),
        # Con liga si quien pidió abre su requisición al rechazarse: el rol pudo cambiarle.
        abre=lambda usuario, _obra: abre_la_requisicion(usuario, requisicion),
    )


@transaction.atomic
def cancelar(quien, requisicion: Requisicion, motivo: str) -> None:
    """Quien pidió cancela lo que falta por pedir de una requisición enviada (salvo los renglones
    pedidos en parte). Si ya no queda nada que cancelar (por ejemplo, porque otro acaba de
    pedirlo), lo rechaza.

    Bloquea como los pedidos: primero la requisición y después sus renglones, por pk."""
    _bloquear(requisicion)
    if quien != requisicion.pedida_por:
        raise RequisicionRechazada("Solo quien pidió la requisición la cancela.")
    # Lo pedido en parte no se cancela: lo que le falta queda por pedir.
    cancelables = list(requisicion.renglones.filter(SIN_NADA_PEDIDO).order_by("pk"))
    if not cancelables:
        raise RequisicionRechazada(
            f"{requisicion} ya no tiene nada por pedir que cancelar: lo que falta ya está pedido."
        )
    for renglon in cancelables:
        _resolver(quien, renglon, EstadoDeRenglon.CANCELADO, motivo)
    requisicion.refresh_from_db()


@transaction.atomic
def rechazar_insumo(quien, requisicion: Requisicion, insumo: Insumo, motivo: str) -> int:
    """Compras rechaza de una vez, con un motivo, lo por pedir de `insumo` en una requisición
    enviada (`por_tomar`); quien pidió recibe un solo aviso. Devuelve cuántos renglones rechazó.
    Quién puede rechazar lo decide la vista (`Accion.RECHAZAR_REQUISICIONES`)."""
    rechazados = _resolver_el_insumo(
        quien, requisicion, insumo, EstadoDeRenglon.RECHAZADO, motivo, que="rechazar"
    )
    _avisar_el_rechazo(quien, rechazados)
    return len(rechazados)


@transaction.atomic
def cancelar_insumo(quien, requisicion: Requisicion, insumo: Insumo, motivo: str) -> int:
    """Quien pidió cancela de una vez, con un motivo, lo por pedir de `insumo` en una requisición
    enviada (`por_tomar`), sin avisar a nadie; devuelve cuántos renglones canceló."""
    if quien != requisicion.pedida_por:
        raise RequisicionRechazada("Solo quien pidió la requisición cancela sus renglones.")
    cancelados = _resolver_el_insumo(
        quien, requisicion, insumo, EstadoDeRenglon.CANCELADO, motivo, que="cancelar"
    )
    return len(cancelados)


def _resolver_el_insumo(quien, requisicion, insumo, estado, motivo: str, *, que: str) -> list:
    """Rechaza o cancela (`que`, para el mensaje), con `motivo`, lo por pedir de `insumo` en
    `requisicion`. Sin motivo, o si ya no hay nada que tomar, `RequisicionRechazada` sin cambiar
    nada.

    Bloquea como `cancelar`: primero la requisición y después sus renglones, por pk."""
    if not (motivo or "").strip():
        raise RequisicionRechazada("Escribe el motivo.")
    _bloquear(requisicion)
    if requisicion.sin_enviar:
        cual = "El borrador" if requisicion.es_borrador else "La propuesta"
        raise RequisicionRechazada(f"{cual} no se ha enviado: quita el insumo.")
    tomados = list(por_tomar(requisicion, insumo))
    if not tomados:
        raise RequisicionRechazada(f"{insumo.descripcion} ya no tiene nada por pedir que {que}.")
    for renglon in tomados:
        _resolver(quien, renglon, estado, motivo)
    return tomados


def por_tomar(requisicion: Requisicion, insumo: Insumo):
    """Lo que toman «Rechazar lo por pedir» y «Cancelar lo por pedir» de un insumo: sus renglones
    por pedir de los que nada se ha pedido (lo pedido en parte se queda por pedir, como en
    `cancelar`), por pk."""
    return requisicion.renglones.filter(SIN_NADA_PEDIDO, insumo=insumo).order_by("pk")


@transaction.atomic
def recalcular_estado(requisicion: Requisicion) -> None:
    """El estado de una requisición enviada según sus renglones: con algo por pedir, enviada o
    parcialmente pedida (si ya hay algo en pedidos); sin nada por pedir, atendida si algo se
    pidió y cancelada si todo se canceló o rechazó.

    Con la requisición bloqueada y releída, y recontando sus renglones en esta transacción: dos
    pedidos que la piden a la vez se forman en fila y el segundo ve lo que pidió el primero.
    Quien lo llama ya tomó el candado de la requisición antes que el de sus renglones (y, si toca
    varias requisiciones, el de todas por pk: `bloquear_requisiciones`)."""
    _bloquear(requisicion)
    if requisicion.sin_enviar:
        return
    renglones = list(requisicion.renglones.values_list("estado", "cantidad_pedida"))
    pedido = any(estado in VIVOS and pedida > 0 for estado, pedida in renglones)
    if any(estado == EstadoDeRenglon.POR_PEDIR for estado, _ in renglones):
        nuevo = EstadoDeRequisicion.PARCIALMENTE_PEDIDA if pedido else EstadoDeRequisicion.ENVIADA
    else:
        nuevo = EstadoDeRequisicion.ATENDIDA if pedido else EstadoDeRequisicion.CANCELADA
    if nuevo != requisicion.estado:
        requisicion.estado = nuevo
        requisicion.save(update_fields=["estado"])


class _Unidades(Enum):
    LA_DE_CADA_RENGLON = "la de cada renglón"


# La unidad de `editar_cantidades` con que cada renglón del insumo conserva la suya.
LA_DE_CADA_RENGLON = _Unidades.LA_DE_CADA_RENGLON

# Lo que dice `editar_cantidades` si le llega un renglón que otro quitó.
YA_NO_ESTA = "Ese renglón ya no está en la requisición."


@dataclass(frozen=True)
class Edicion:
    """Lo que dejó `editar_cantidades`: cuántos renglones cambiaron de cantidad (o de unidad) y
    cuántos se quitaron."""

    cambiadas: int
    quitados: int


@transaction.atomic
def editar_cantidades(
    quien,
    requisicion: Requisicion,
    insumo: Insumo,
    cantidades: Mapping[int, Decimal | None],
    *,
    motivo: str = "",
    unidad: UnidadDeCompra | _Unidades | None = LA_DE_CADA_RENGLON,
) -> Edicion:
    """Cambia de golpe las cantidades de los renglones de `insumo` en el borrador o la propuesta
    (`cantidades`: pk del renglón → su cantidad nueva, en su unidad). Una cantidad igual no lo
    toca; vacía (None) o cero lo quita (sin motivo: compras no lo ha visto). Los renglones que no
    vienen en `cantidades` no cambian de cantidad. La partida y el lote se quedan, y lo propuesto
    conserva lo que propuso el programa (en unidad de Opus: se lee en la del renglón), salvo que al
    pasar a otra unidad se escriba hacia abajo para no rebasar (`como_se_escribio`); al volver, es
    otra vez lo que propuso (`Requisicion.propuso`).

    `unidad`: la del insumo, una para todos sus renglones (None: la de Opus). Con
    `LA_DE_CADA_RENGLON` cada uno conserva la suya, con el nombre y el factor de su captura (ADR
    0019); con otra, cada renglón que se queda pasa a ella con su cantidad de `cantidades`, tal
    cual, o, si no viene (con un lote elegido, los de los otros lotes), con la que tenía convertida
    (`_a_la_unidad`). El que ya iba en ella conserva su nombre y su factor guardados si son los de
    hoy o si dejó de aplicar; si le aplica y el catálogo le cambió el nombre o el factor después de
    capturarlo, pasa a la de hoy como los demás: elegir la unidad es volver a capturarla. Si alguno
    cambió de unidad, queda anotada: la siguiente captura del insumo arranca en ella (`anotar`).

    Todo o nada, bajo el candado de la requisición, como `enviar`: la propuesta la editan varios,
    y editar mientras otro la envía espera y, ya enviada, la rechaza. Si algún renglón ya no está
    (otro lo quitó), `RequisicionRechazada` y no cambia ninguno.

    El motivo es uno por insumo: si con el cambio algún renglón que cambia rebasa el saldo por
    requisitar y no tiene motivo (`motivo`, el que ya tenía o, si es propuesto y no pasa de lo
    propuesto, el de la app), `FaltaMotivo` y no cambia nada. `motivo` se guarda en los que cambian
    y rebasan; el que cambia y deja de rebasar queda sin motivo (el escrito no se guarda y el que
    tenía ya no aplica)."""
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    _exigir_que_la_arme(quien, requisicion, "Solo quien arma el borrador lo cambia.")
    suyos = {
        r.pk: r
        for r in requisicion.renglones.select_related(
            "insumo", "partida", "unidad_de_compra"
        ).filter(insumo=insumo)
    }
    if any(pk not in suyos for pk in cantidades):
        raise RequisicionRechazada(YA_NO_ESTA)
    if any(cantidad is not None and cantidad < 0 for cantidad in cantidades.values()):
        raise RequisicionRechazada("La cantidad no puede ser negativa.")
    quitados = [pk for pk, cantidad in cantidades.items() if not cantidad]
    quedan = [r for pk, r in suyos.items() if pk not in quitados]
    nuevas = {pk: cantidad for pk, cantidad in cantidades.items() if cantidad}
    # Antes de convertir: lo que se quita deja su saldo a los que quedan.
    requisicion.renglones.filter(pk__in=quitados).delete()
    de_unidad = (
        {}
        if unidad is LA_DE_CADA_RENGLON
        else _a_la_unidad(requisicion, insumo, quedan, unidad, nuevas)
    )
    nuevas |= de_unidad
    cambiados = [
        r for r in quedan if r.pk in de_unidad or (r.pk in nuevas and nuevas[r.pk] != r.cantidad)
    ]
    for renglon in cambiados:
        renglon.cantidad = nuevas[renglon.pk]
        renglon.save()
    if cambiados:
        excesos = _excesos(quedan, _sus_saldos(quedan, requisicion))
        _motivar_lo_cambiado(requisicion, cambiados, excesos, motivo)
    if de_unidad:
        anotar(insumo, TipoDeDocumento.REQUISICION, unidad)
    return Edicion(cambiadas=len(cambiados), quitados=len(quitados))


def _a_la_unidad(
    requisicion, insumo, renglones, unidad: UnidadDeCompra | None, escritas
) -> dict[int, Decimal]:
    """Pasa a `unidad` (sin guardarlos) los `renglones` del insumo que no van ya en ella, y
    devuelve la cantidad de cada uno en ella: la de `escritas` (pk → cantidad, escrita ya en ella)
    o, si no se escribió (con un lote elegido, la de los otros lotes), la que tenía convertida,
    sin rebasar el saldo si cabía (`a_la_unidad_del_renglon`). La que ya no aplica no se
    convierte: su factor va contra la unidad de Opus anterior (ADR 0019).

    En los propuestos pone además en `cantidad_propuesta` lo que propuso el programa como se
    escribe en `unidad` (`como_se_escribio`), siempre desde lo exacto (`Requisicion.propuso`): así
    ir a otra unidad y volver no lo cambia. En una propuesta que no lo guardó, no la toca.

    Ya va en ella el renglón que tiene su pk y, si le aplica al insumo, su nombre y su factor de hoy
    (`no_es_la_de_hoy`): el que se capturó en ella antes de que el catálogo se los cambiara pasa a
    la de hoy. Los de otra unidad pasan con el nombre y el factor de `al_reabrir`."""
    pk = unidad.pk if unidad is not None else None
    de_hoy = Unidad.de(unidad)

    def ya_va_en_ella(renglon) -> bool:
        return renglon.unidad_de_compra_id == pk and not no_es_la_de_hoy(
            renglon.su_unidad, unidad, insumo
        )

    try:
        en = {
            r.pk: de_hoy if r.unidad_de_compra_id == pk else al_reabrir(unidad, insumo, r)
            for r in renglones
            if not ya_va_en_ella(r)
        }
    except NoLeAplica as error:
        raise RequisicionRechazada(f"«{unidad.nombre}» no es una unidad de «{insumo}».") from error
    pasan = [r for r in renglones if r.pk in en]
    saldos = _sus_saldos(pasan, requisicion)
    nuevas = {}
    for renglon in pasan:
        a, cabe = en[renglon.pk], _cabe(renglon, saldos)
        cantidad = escritas.get(renglon.pk)
        if cantidad is None:
            cantidad = _convertida(insumo, renglon, a, cabe)
        propuso = requisicion.propuso(renglon) if renglon.es_propuesto else None
        if propuso is not None:
            escrita = a_la_unidad_del_renglon(Cantidad(propuso), a, cabe)
            renglon.cantidad_propuesta = como_se_escribio(propuso, escrita, a)
        renglon.unidad_de_compra = unidad
        renglon.unidad = a.nombre_en(insumo)
        renglon.factor = a.factor
        nuevas[renglon.pk] = cantidad
    return nuevas


class NoSeConvierte(RequisicionRechazada):
    """`editar_cantidades` no pasa a la unidad elegida la cantidad de un renglón que nadie escribió
    (con un lote elegido, la de otro lote): su unidad ya no aplica, o en la elegida queda en 0."""


def _convertida(insumo, renglon, a: Unidad, cabe: Decimal) -> Decimal:
    """La cantidad del renglón, que nadie escribió, en la unidad `a`; `cabe`, lo que puede tomar
    (`_cabe`)."""
    if renglon.unidad_de_compra is not None and not aplica(renglon.unidad_de_compra, insumo):
        raise NoSeConvierte(
            f"«{renglon.unidad}» ya no aplica y no se convierte: para pasar "
            f"«{insumo.descripcion}» a {a.nombre_en(insumo)}, edítalo con «Todos los lotes» y "
            "escribe cada cantidad."
        )
    cantidad = a_la_unidad_del_renglon(Cantidad(renglon.cantidad, renglon.su_unidad), a, cabe)
    if cantidad <= 0:
        raise NoSeConvierte(
            f"En {a.nombre_en(insumo)}, {renglon.cargado_a} queda en 0: escribe su cantidad."
        )
    return cantidad


def _motivar_lo_cambiado(requisicion, cambiados, excesos, motivo: str) -> None:
    """El motivo de los renglones que cambiaron (`editar_cantidades`): `motivo` (o el suyo) en los
    que rebasan, vacío en los que no. `FaltaMotivo` si alguno rebasa sin ninguno."""
    sin_motivo = []
    for renglon in cambiados:
        if excesos[renglon.pk] > 0:
            renglon.motivo_de_exceso = motivo.strip() or renglon.motivo_de_exceso
            if not (renglon.motivo_de_exceso or motivo_de_la_app(requisicion, renglon)):
                sin_motivo.append(renglon)
        else:
            renglon.motivo_de_exceso = ""  # no rebasa: ni el motivo escrito ni el de antes aplican
    if sin_motivo:
        en = sin_motivo[0].su_unidad if en_una_sola(r.su_unidad for r in sin_motivo) else OPUS
        exceso = en.desde_opus(sum((excesos[r.pk] for r in sin_motivo), CERO))
        raise FaltaMotivo(  # sale de `atomic`: lo cambiado y lo quitado se deshacen
            f"Rebasa el saldo por requisitar por {exacta(exceso)} "
            f"{en.nombre_en(sin_motivo[0].insumo)}: escribe el motivo.",
            exceso=exceso,
            renglones=sin_motivo,
        )
    RenglonDeRequisicion.objects.bulk_update(cambiados, ["motivo_de_exceso"])


@transaction.atomic
def quitar_insumo(quien, requisicion: Requisicion, insumo: Insumo) -> int:
    """Quita del borrador o de la propuesta todos los renglones de `insumo`, en todos sus lotes y
    partidas, también lo que propuso el programa (sin motivo: compras no los ha visto); devuelve
    cuántos quitó.

    Con las guardas de `editar_cantidades`: toma el candado de la requisición y, si otro ya la
    envió, la rechaza sin quitar nada."""
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    _exigir_que_la_arme(quien, requisicion, "Solo quien arma el borrador lo cambia.")
    # Solo los renglones: lo que se borre con ellos en cascada no cuenta.
    _, por_modelo = requisicion.renglones.filter(insumo=insumo).delete()
    return por_modelo.get(RenglonDeRequisicion._meta.label, 0)


@transaction.atomic
def descartar(quien, requisicion: Requisicion) -> None:
    """Borra el borrador o la propuesta con sus renglones: no queda rastro.

    Toma el candado de la requisición, como `enviar`: descartar mientras otro la envía espera y,
    ya enviada, la rechaza en vez de borrarla."""
    _bloquear(requisicion)
    _exigir_sin_enviar(requisicion)
    _exigir_que_la_arme(quien, requisicion, "Solo quien arma el borrador lo descarta.")
    requisicion.delete()


def motivo_de_la_app(requisicion: Requisicion, renglon: RenglonDeRequisicion) -> str:
    """El motivo que pone la app a lo propuesto por el programa que rebasa el saldo (ADR 0013):
    «programa de la semana del 26/10/2026», mientras su cantidad no pase de lo propuesto. Vacío
    si no es propuesto o si el residente la subió: entonces el motivo lo escribe él.

    Se compara en la unidad del renglón, con la cifra en que se escribió lo propuesto
    (`propuesta_en_su_unidad`): 3 bulto propuestos son 0.4286 caja de 7 (de regreso, 3.0002
    bulto), y pasarlos a cajas no es subirlos; si se escribieron 0.4285, porque solo cabían 3
    (`a_la_unidad_del_renglon`), 0.4286 sí es subirlos."""
    if not renglon.es_propuesto or requisicion.semana is None:
        return ""
    if renglon.cantidad > renglon.propuesta_en_su_unidad:
        return ""
    return f"programa de la semana del {fecha(requisicion.semana)}"


def _resolver(quien, renglon: RenglonDeRequisicion, estado, motivo: str) -> None:
    motivo = (motivo or "").strip()
    if not motivo:
        raise RequisicionRechazada("Escribe el motivo.")
    _bloquear_renglon(renglon)
    if renglon.requisicion.sin_enviar:
        cual = "El borrador" if renglon.requisicion.es_borrador else "La propuesta"
        raise RequisicionRechazada(f"{cual} no se ha enviado: quita el renglón.")
    if renglon.estado == EstadoDeRenglon.PEDIDO:
        raise RequisicionRechazada(f"«{renglon.insumo.descripcion}» ya está pedido.")
    if renglon.cantidad_pedida > 0:
        raise RequisicionRechazada(f"«{renglon.insumo.descripcion}» ya está pedido en parte.")
    if renglon.estado != EstadoDeRenglon.POR_PEDIR:
        raise RequisicionRechazada(
            f"«{renglon.insumo.descripcion}» ya está {renglon.get_estado_display().lower()}."
        )
    renglon.estado = estado
    renglon.motivo = motivo
    renglon.resuelto_por = quien
    renglon.resuelto_en = timezone.now()
    renglon.save(update_fields=["estado", "motivo", "resuelto_por", "resuelto_en"])
    recalcular_estado(renglon.requisicion)


def _exigir_sin_enviar(requisicion: Requisicion) -> None:
    if not requisicion.sin_enviar:
        raise RequisicionRechazada(f"{requisicion} ya se envió.")


def _exigir_que_la_arme(quien, requisicion: Requisicion, mensaje: str) -> None:
    """El borrador solo lo cambia quien lo arma; la propuesta no tiene dueño (quién la cambia lo
    decide la vista)."""
    if requisicion.es_borrador and quien != requisicion.pedida_por:
        raise RequisicionRechazada(mensaje)


@dataclass(frozen=True)
class Rebase:
    """Lo que un renglón sin enviar rebasa hoy el saldo por requisitar (`lo_que_rebasa`):
    `exceso`, en la unidad de Opus (cero si no rebasa), y `motivo`, el que le vale al enviarse: el
    guardado o, en lo propuesto que no pasa de lo propuesto, el de la app (`motivo_de_la_app`);
    vacío si no tiene ninguno. `cabe`, en la unidad de Opus: lo que el renglón puede tomar sin
    rebasar (`_cabe`), el máx con que «Editar cantidades» lo convierte al cambiar de unidad."""

    exceso: Decimal
    motivo: str
    cabe: Decimal

    @property
    def pide_motivo(self) -> bool:
        """Si al enviar se pide su motivo: rebasa y no tiene ninguno."""
        return self.exceso > 0 and not self.motivo


def lo_que_rebasa(requisicion: Requisicion, renglones=None) -> dict[int, Rebase]:
    """De cada renglón de la requisición sin enviar (por su pk), cuánto rebasa hoy el saldo por
    requisitar y qué motivo le vale (`Rebase`), con una lectura del saldo de sus partidas: lo que
    `enviar` registraría y lo que pediría. Varios renglones del mismo insumo en la misma partida
    se reparten el exceso como al enviar (`_excesos`).

    `renglones`: todos los de la requisición, ya leídos con su partida (la pantalla, `enviar`); sin
    ellos, los lee. El motivo guardado se queda aunque hoy no rebase y, si empieza a rebasar, vale
    al enviar (#56)."""
    if renglones is None:
        renglones = requisicion.renglones.select_related("partida")
    renglones = list(renglones)
    saldos = _sus_saldos(renglones, requisicion)
    excesos = _excesos(renglones, saldos)
    return {
        r.pk: Rebase(
            excesos[r.pk],
            r.motivo_de_exceso or motivo_de_la_app(requisicion, r),
            _cabe(r, saldos),
        )
        for r in renglones
    }


def _validar_cargo(requisicion, partidas, insumo, cantidad, unidad) -> None:
    if cantidad is None or cantidad <= 0:
        raise RequisicionRechazada("La cantidad debe ser mayor que cero.")
    if insumo.obra_id != requisicion.obra_id:
        raise RequisicionRechazada(f"«{insumo}» es de otra obra.")
    if not es_requisitable(insumo):
        raise RequisicionRechazada(
            f"«{insumo}» no se requisita: la mano de obra y los trabajos van por destajos y "
            "subcontratos, y la herramienta en porcentaje, por la bolsa de la obra."
        )
    if unidad is not None and not aplica(unidad, insumo):
        raise RequisicionRechazada(f"«{unidad.nombre}» no es una unidad de «{insumo}».")
    if not partidas or len({p.pk for p in partidas}) != len(partidas):
        raise RequisicionRechazada("Elige cada lote una sola vez.")
    if por_que := por_que_no_admite(requisicion, partidas):
        raise RequisicionRechazada(next(iter(por_que.values())))


# Igual que la que no existe: sin decir cuál es.
PARTIDA_DE_OTRA_OBRA = "Esa partida no es de esta obra."
# La que agregó la pantalla y no está entre las de la obra: es de otra, o se quitó mientras tanto.
OTRA_QUE_YA_NO_ESTA = (
    "Una de las partidas que agregaste no es de esta obra o ya se quitó. Revisa las cantidades y "
    "vuelve a enviar."
)


def por_que_no_admite(requisicion: Requisicion, partidas) -> dict[PartidaDeControl, str]:
    """De esas partidas, las que no admiten un cargo nuevo de la requisición, en su orden, con
    por qué: la de otra obra, sin nombrarla, y la retirada (o en un lote retirado). Una consulta."""
    cargos = vigente.admite_cargos(requisicion.obra_id, partidas)
    por_que = {}
    for partida in partidas:
        if cargos[partida] is Cargo.DE_OTRA_OBRA:
            por_que[partida] = PARTIDA_DE_OTRA_OBRA
        elif cargos[partida] is not Cargo.ADMITE:
            por_que[partida] = (
                f"«{partida}» ya no está en el presupuesto vigente: no admite requisiciones."
            )
    return por_que


def para_cargar(
    requisicion: Requisicion, pks: set[int]
) -> tuple[dict[int, PartidaDeControl], list[str]]:
    """De los pk que llegan en la dirección o en un envío, las partidas de la obra de la
    requisición que admiten un cargo nuevo, por su pk, y por qué no se aceptan las demás, cada
    motivo una vez (`por_que_no_admite`). Se buscan solo entre las de la obra: la de otra, la que
    no existe y la que se quitó mientras alguien capturaba se contestan igual
    (`OTRA_QUE_YA_NO_ESTA`)."""
    partidas = vigente.partidas_de_la_obra(requisicion.obra_id).in_bulk(pks)
    por_que = por_que_no_admite(requisicion, list(partidas.values()))
    motivos = list(dict.fromkeys(por_que.values()))
    if partidas.keys() != set(pks):
        motivos.append(OTRA_QUE_YA_NO_ESTA)
    return {pk: p for pk, p in partidas.items() if p not in por_que}, motivos


def _exceso(cantidad_en_opus: Decimal, por_requisitar: Decimal) -> Decimal:
    return max(cantidad_en_opus - max(por_requisitar, CERO), CERO)


def _sus_saldos(renglones, requisicion) -> dict[saldo.Clave, Saldo]:
    """El saldo de las partidas de esos renglones de la requisición sin enviar, que también
    descuentan."""
    if not renglones:
        return {}
    return saldo.saldos({r.partida for r in renglones}, borrador=requisicion)


def _cabe(renglon, saldos) -> Decimal:
    """Lo que el renglón puede tomar sin rebasar el saldo por requisitar, en unidad de Opus: lo que
    ya toma más lo que le falta a su lote (o menos lo que se rebasa), hacia abajo a la precisión de
    una cantidad."""
    por_requisitar = saldos.get((renglon.partida_id, renglon.insumo_id), Saldo(CERO)).por_requisitar
    return max(OPUS.tope_desde_opus(por_requisitar + renglon.cantidad_en_opus), CERO)


def _excesos(renglones, saldos) -> dict[int, Decimal]:
    """Cuánto rebasa cada renglón de los `saldos` (`_sus_saldos`), en unidad de Opus. Si varios
    renglones caen en la misma partida e insumo (los de antes del ADR 0026), el exceso se carga
    primero a los que tienen motivo escrito y luego a los demás, en cada grupo a los últimos que se
    agregaron (#761). El motivo de la app no cuenta como escrito."""
    excesos = {}
    por_clave: dict[tuple[int, int], list[RenglonDeRequisicion]] = {}
    for renglon in renglones:
        por_clave.setdefault((renglon.partida_id, renglon.insumo_id), []).append(renglon)
    for clave, del_par in por_clave.items():
        restante = max(-saldos.get(clave, Saldo(CERO)).por_requisitar, CERO)
        for renglon in sorted(
            del_par, key=lambda r: (bool(r.motivo_de_exceso), r.pk), reverse=True
        ):
            excesos[renglon.pk] = min(renglon.cantidad_en_opus, restante)
            restante -= excesos[renglon.pk]
    return excesos


def _bloquear_saldos(renglones) -> None:
    """Bloquea el saldo por requisitar de los renglones hasta el fin de la transacción: las
    partidas de control a las que se cargan (cada una en su lote), en orden de pk.

    Bloquea la partida entera y no solo el par partida + insumo: dos envíos a la misma partida
    con insumos distintos también se forman en fila, lo que es raro y breve. FOR NO KEY UPDATE:
    forma en fila a los envíos sin detener a quien agrega renglones a un borrador."""
    pks = sorted({renglon.partida_id for renglon in renglones})
    en_orden = PartidaDeControl.objects.select_for_update(no_key=True, of=("self",))
    list(en_orden.filter(pk__in=pks).order_by("pk").values_list("pk", flat=True))


_POR_QUE_NO_ADMITE = {
    Cargo.DE_OTRA_OBRA: "de otra obra",
    Cargo.LOTE_RETIRADO: "lote retirado",
    Cargo.PARTIDA_RETIRADA: "partida de control retirada",
}


def _exigir_cargos_vigentes(requisicion, renglones) -> None:
    """Rechaza el envío si la partida de control de algún renglón ya no admite cargos en la
    versión vigente (se retiró después de agregarlo), nombrando cuáles. Pregunta por la partida
    sola, como `agregar`: un renglón sin enviar aún no está cargado y sigue a su partida al lote
    de hoy, así que no importa si se retiró el lote que guardó al agregarlo."""
    cargos = vigente.admite_cargos(requisicion.obra_id, {r.partida for r in renglones})
    retirados = [
        f"«{renglon}» ({_POR_QUE_NO_ADMITE[cargos[renglon.partida]]})"
        for renglon in renglones
        if cargos[renglon.partida] is not Cargo.ADMITE
    ]
    if retirados:
        raise RequisicionRechazada(
            "Estos renglones ya no están en el presupuesto vigente: "
            f"{', '.join(retirados)}. Quítalos y cárgalos a una partida de control vigente."
        )


def bloquear_requisiciones(pks) -> None:
    """Para los pedidos: toma el candado de esas requisiciones (pk), en orden de pk, hasta el fin
    de la transacción.

    Una operación de pedido (crear, rechazar, cancelar, cerrar con faltante, devolver) toca
    renglones de varias requisiciones y retiene el candado de cada una (`_bloquear_renglon`,
    `recalcular_estado`). Si las tomara en el orden de sus renglones, dos operaciones con las
    mismas requisiciones en distinto orden tendrían una cada una y esperarían la del otro
    (deadlock); por eso las bloquea todas de entrada y por pk, antes que cualquier renglón. Solo
    las requisiciones (`of`): el orden por omisión pasa por la obra."""
    pks = sorted(set(pks))
    if pks:
        en_orden = Requisicion.objects.select_for_update(of=("self",)).filter(pk__in=pks)
        list(en_orden.order_by("pk").values_list("pk", flat=True))


def _bloquear_renglon(renglon: RenglonDeRequisicion) -> None:
    """Toma el candado de la requisición del renglón y después el del renglón, y relee el
    renglón (dentro de una transacción).

    Pedir y regresar a por pedir (`comprometido`), cancelar y rechazar bloquean en ese mismo
    orden (primero la requisición, después sus renglones), así que dos de ellos sobre la
    misma requisición se forman en fila en vez de esperarse uno al otro (deadlock). El candado
    de la requisición se retiene hasta el fin de la transacción: quien toca renglones de varias
    requisiciones las bloquea antes todas, por pk (`bloquear_requisiciones`). Cada consulta
    bloquea solo su tabla (`of`): el orden por omisión del renglón pasa por la requisición y la
    obra y, sin `of`, las bloquearía junto con el renglón y en otro orden."""
    Requisicion.objects.select_for_update(of=("self",)).filter(pk=renglon.requisicion_id).first()
    RenglonDeRequisicion.objects.select_for_update(of=("self",)).filter(pk=renglon.pk).first()
    renglon.refresh_from_db()


def _bloquear(requisicion: Requisicion) -> None:
    """Toma el candado de la requisición y relee su estado (dentro de una transacción). Si ya no
    existe (otro descartó el borrador o la propuesta, o generó la propuesta de nuevo),
    `RequisicionRechazada`.

    Solo el de la requisición (`of`): el orden por omisión pasa por la obra y, sin `of`, también
    la bloquearía."""
    bloqueada = (
        Requisicion.objects.select_for_update(of=("self",)).filter(pk=requisicion.pk).first()
    )
    if bloqueada is None:
        raise RequisicionRechazada(
            "La propuesta ya no existe: alguien la descartó o la generó de nuevo."
            if requisicion.es_propuesta
            else "El borrador ya no existe: se descartó."
        )
    requisicion.refresh_from_db()
