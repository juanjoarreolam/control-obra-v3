"""Libro de movimientos del almacén: el único lugar que escribe y calcula existencias y costos.

    with unidad_de_trabajo(insumos) as trabajo:    # los bloquea de entrada y por pk
        trabajo.entrada(insumo, cantidad, *, costo_unitario, origen, quien, partida=None, lote=…)
        trabajo.salida(insumo, cantidad, *, origen, quien, partida=None, lote=…)  # al promedio
        trabajo.entrega_directa(insumo, cantidad, *, costo_unitario, partida, lote=…, origen, quien)
            -> (entrada, salida)                   # directo al frente: entra y sale a la vez
            # `cantidad`: una `unidades.Cantidad`, en cualquier unidad
            # `lote`: con partida se escribe siempre (None en urbanización)
        trabajo.existencia(insumo) / .costo_promedio(insumo) / .cargado(partida, insumo)
        trabajo.lo_que_sale(insumo, cantidad) -> Decimal   # lo que movería la salida (abajo)
        trabajo.cargado_a(partidas, insumo) -> {partida_pk: Decimal}  # en una lectura
        fila = trabajo.en_fila(insumo)             # salidas seguidas con el saldo leído una vez
        fila.existencia / fila.lo_que_sale(cantidad) / fila.salida(cantidad, *, origen, …)
        trabajo.exigir(insumos)                    # para una regla que necesita la fila
    registrar_entrada / registrar_salida / registrar_entrega_directa(insumo, …)
                                                   # atajos de un insumo, en su unidad (pruebas)
    MovimientoRechazado(insumo, causa)             # el único rechazo: `.insumo`, `.causa`
    existencia(insumo) -> Decimal                  # en unidad de Opus
    existencias(obra) -> {insumo_pk: Decimal}      # solo los insumos con existencia distinta de 0
                                                   # (un residuo de redondeo se lee 0: no cuenta)
    costo_promedio(insumo) -> Decimal | None       # por unidad de Opus; None si nunca entró nada
    costos_promedio(obra) -> {insumo_pk: Decimal}  # de los que alguna vez tuvieron existencia
    costos_promedio_de(insumos) -> {insumo_pk: Decimal}
    del_origen(origen) -> QuerySet[Movimiento]     # lo que registró un origen (una recepción…)
    de_los_origenes(origenes) -> QuerySet[Movimiento]  # de varios del mismo modelo
    cargado(partidas, insumos=None) -> {(partida_pk, insumo_pk): Decimal}  # salidas - devueltas
    consumo(obra, *, al=None) -> {(partida_pk, lote_pk | None): Decimal}
                                                   # importe por imputación; (None, None) es el
                                                   # faltante del inventario inicial
    consumo_por_dia(obra, *, al) -> ConsumoPorDia  # con partida por día local; el faltante
                                                   # del inventario inicial, aparte
    cuadre(obra, al) -> Cuadre                     # comprado, traspasos, ajustes y en almacén
    IMPORTE                                        # el campo de cantidad × costo sin redondear,
                                                   # para sumar importes en una consulta

Existencias, saldos y lo cargado van en **unidad de Opus**. Los movimientos reciben la cantidad
en su unidad (`almacen.unidades.Cantidad`) y la convierten ellos: lo que guarda el documento
(`cantidad.en_opus` en una entrada, `trabajo.lo_que_sale` en una salida) y lo que guarda el
libro no pueden discrepar; quien ya tiene la cantidad en unidad de Opus manda
`unidades.Cantidad(en_opus)`. El costo es por unidad de
Opus y sin IVA. `origen` es cualquier instancia de modelo: el almacén guarda la referencia sin
conocer su app (la recepción de compras, una salida, un traspaso, un ajuste…). La obra es la
del insumo (los insumos son por obra).

**Imputación**: `partida` (una `PartidaDeControl`) y `lote` (un `Lote`, None en urbanización),
los dos en el movimiento y fijados el día del registro: no cambian si una versión mueve la
partida a otro lote. El lote lo manda quien registra (el de hoy de la partida en una salida, el
de la salida en su devolución, el de la requisición en una entrega directa): el libro no lo
deduce ni comprueba que sea del presupuesto de la partida (eso lo hacen los llamadores con
`vigente.admite_cargos`). Con partida, `lote=` se escribe siempre (olvidarlo es un error de
programación, `RuntimeError`, como `exigir`); sin partida no se admite. Una salida con partida
se carga a ella; una entrada con partida (la devolución al almacén) le resta. Sin partida, el
movimiento es de la obra (recepciones, traspasos, ajustes, el consumo previo del inventario
inicial). `consumo` es el importe (cantidad × costo del movimiento) de las salidas con partida
menos las entradas con partida, por (partida, lote), más, en `(None, None)`, el faltante del
inventario inicial (las salidas sin partida cuyo origen es un ajuste de un conteo `inicial`);
los traspasos enviados y los ajustes en menos no son consumo. `al` corta por fecha local de
`registrado_en`, inclusiva.

**La salida en otra unidad** (`trabajo.lo_que_sale`, con la regla de `unidades.lo_que_sale`):
la que va en una unidad de factor distinto de 1 y difiere de la existencia en menos de 0.00005, en
esa unidad y en la de Opus, se lleva toda la existencia y la deja en cero: 60 PZA de 0.1666666667
M2 son 10.000000002 M2 y, con 10 M2, salen 10; 60.0001 PZA se rechazan. El tope es fijo: no
depende del factor ni de lo que haya salido antes del insumo, así que la regla no lee nada más del
libro que el saldo. Tras 59 salidas de 1 PZA, la última se lleva los 0.1666666647 M2 que quedan.
En la de Opus, o en una de factor 1, no hay nada que convertir. El libro sigue sin mover más de lo
que hay.

**Un residuo de redondeo no es existencia**: `existencia`, `trabajo.existencia` y `existencias`
leen 0 el saldo que es residuo (`unidades.es_residuo`, sin magnitud), `existencias` deja
fuera ese insumo y el rechazo de una salida dice esa existencia («hay 0»). Sobre él no se aplica el
tope de la salida en otra unidad: no hay existencia que cubrir, sale la conversión y solo cabe la
de justo ese resto, que deja el saldo en cero exacto. El último movimiento guarda el resto (que ya
vale 0) y la siguiente entrada parte de él.

**Costo promedio** ponderado, movimiento a movimiento: cada entrada suma su cantidad y su
valor (cantidad × su costo) y el promedio es valor ÷ cantidad; cada salida resta su cantidad,
sale al promedio vigente y no lo mueve: lo que queda vale cantidad × promedio (así el residuo
de salir a un promedio redondeado no se acumula en el valor). Si la existencia llega a 0, o a
un residuo de redondeo (`unidades.es_residuo`: menos de una milmillonésima), vale 0, el
promedio es el último que hubo y la siguiente entrada fija el nuevo. Un promedio recalculado
nunca sale negativo ni fuera de los costos que entraron: si pasa (un valor que no cuadra), se
conserva el anterior.
Cada movimiento guarda cómo deja al insumo (`saldo`, `valor`, `promedio`): el siguiente parte
del último, con el insumo bloqueado para que dos movimientos a la vez se formen en fila.

**Unidad de trabajo**: toda operación que mueve el almacén la abre con todos los insumos que va
a tocar (`unidad_de_trabajo`), que los bloquea (FOR NO KEY UPDATE, solo su fila) hasta el fin
de la transacción, de una vez y siempre por pk: dos operaciones con los mismos insumos en
distinto orden se forman en fila en vez de quedar en deadlock (ADR 0010: el documento antes, los
orígenes del pedido después). Es el único que bloquea insumos. Dentro, los movimientos y las
lecturas de saldo ya no bloquean; las reglas del llamador que necesitan la fila (fuera de
explosión, lo devuelto de una salida, un solo ajuste pendiente, lo contado) corren dentro. Es
reentrante: dentro de otra que ya cubre los insumos, se une a ella sin SQL (así un atajo de un
insumo sirve dentro de una operación más grande); pedir uno que no cubre es un error de
programación. Los candados son por hilo, como la conexión. Las operaciones del almacén y de
compras abren la suya; los atajos de un insumo son para preparar pruebas.

**Cuadre** (el reporte de costo, ADR 0016): las cifras del almacén de la obra con lo registrado
hasta el día `al` inclusive, valuado con la cantidad y el costo de cada movimiento, sin IVA. Lo
consumido no es una de ellas: es el **consumo** a la misma fecha (`consumo(obra, al=al)`, todas
sus imputaciones y el faltante del inventario inicial). **Comprado** es lo que entró de fuera del
almacén (las recepciones) menos lo que salió hacia fuera sin imputación (las devoluciones a
proveedor); lo que llegó directo al frente entra a comprado y su salida es consumo.
**Traspasos**, recibidos menos enviados; **ajustes**, en más menos en menos, sin el faltante del
inventario inicial, que es consumo (el sobrante sí cuenta). **En almacén** es la suma con signo
de todos los movimientos. Así comprado + traspasos + ajustes - en almacén = consumido, exacto, y
es una prueba: el cuadre y el consumo se calculan por separado, y un movimiento que una regla deje
fuera de los dos, o en los dos, lo descuadra. En almacén difiere de la existencia × el costo
promedio solo por el residuo de salir a un promedio redondeado (diez decimales), que queda a la
vista en vez de esconderse.

Quien llama no traduce `MovimientoRechazado` a su propio error: le llega a la vista, que lo
atrapa junto con el suyo y muestra `str(error)`: el mismo texto (insumo y causa) en todas las
pantallas (historia 21).
"""

import datetime
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import (
    Case,
    DecimalField,
    F,
    Q,
    QuerySet,
    Sum,
    When,
)
from django.db.models.functions import TruncDate

from almacen import unidades
from almacen.cifras import exacta
from almacen.models import (
    Ajuste,
    DevolucionAlAlmacen,
    Movimiento,
    Salida,
    Sentido,
    Traspaso,
)
from presupuesto.models import Insumo

CERO = Decimal(0)
_DIEZ_DECIMALES = Decimal("1E-10")  # del costo y el promedio; las cantidades, el valor
_SIN_LOTE = object()  # centinela: el llamador no escribió `lote=`
# Cantidad × costo sin redondear.
IMPORTE = DecimalField(max_digits=52, decimal_places=20)


class MovimientoRechazado(Exception):
    """El movimiento no se puede registrar: el único rechazo del almacén. Nombra el insumo y la
    causa (`str`: «descripción: causa»); el mensaje es para quien lo intentó."""

    def __init__(self, insumo, causa: str):
        super().__init__(f"{insumo.descripcion}: {causa}")
        self.insumo = insumo
        self.causa = causa


class UnidadDeTrabajo:
    """Los insumos que una operación ya tiene bloqueados; dentro se mueven y se leen sus saldos.
    Se obtiene con `unidad_de_trabajo(insumos)`; pedirle un insumo que no cubre es un error de
    programación (`RuntimeError`): bloquearlo tarde rompería el orden."""

    def __init__(self, pks: frozenset[int]):
        self._pks = pks

    def exigir(self, insumos) -> None:
        """Truena si alguno de `insumos` (None se ignora) no está en la unidad; para las reglas
        del llamador que necesitan su fila bloqueada."""
        fuera = [i for i in insumos if i is not None and i.pk not in self._pks]
        if fuera:
            nombres = ", ".join(f"{i.clave} ({i.descripcion})" for i in fuera)
            raise RuntimeError(
                f"{nombres}: no está en la unidad de trabajo del almacén; ábrela de entrada "
                "con todos los insumos que va a tocar."
            )

    def existencia(self, insumo) -> Decimal:
        """En unidad de Opus, leída con el insumo ya bloqueado; un residuo de redondeo es 0
        (`existencia`)."""
        self.exigir([insumo])
        return _sin_residuo(_ultimo_saldo(insumo).cantidad)

    def costo_promedio(self, insumo) -> Decimal | None:
        self.exigir([insumo])
        return _ultimo_saldo(insumo).promedio

    def lo_que_sale(self, insumo, cantidad: unidades.Cantidad) -> Decimal:
        """Lo que `salida` sacaría con `cantidad` del insumo, en unidad de Opus (la salida en
        otra unidad, arriba), sin revisar que alcance ni moverlo: lo que guarda el documento."""
        return self.en_fila(insumo).lo_que_sale(cantidad)

    def cargado(self, partida, insumo) -> Decimal:
        """Lo cargado del insumo a la partida (`cargado`), con el insumo ya bloqueado."""
        return self.cargado_a([partida], insumo)[partida.pk]

    def cargado_a(self, partidas, insumo) -> dict[int, Decimal]:
        """Lo cargado del insumo a cada una de `partidas` (`cargado`): {partida_pk: Decimal},
        cero en las que no tienen nada, con el insumo ya bloqueado. Una consulta."""
        self.exigir([insumo])
        cargados = cargado(partidas, [insumo])
        return {p.pk: cargados.get((p.pk, insumo.pk), CERO) for p in partidas}

    def en_fila(self, insumo) -> "SalidasEnFila":
        """Para sacar el insumo varias veces seguidas (el envío a varias partidas) leyendo su
        saldo una sola vez: cada salida de la fila parte de lo que dejó la anterior."""
        self.exigir([insumo])
        return SalidasEnFila(insumo, _ultimo_saldo(insumo))

    def entrada(
        self,
        insumo,
        cantidad: unidades.Cantidad,
        *,
        costo_unitario: Decimal,
        origen,
        quien,
        partida=None,
        lote=_SIN_LOTE,
    ) -> Movimiento:
        """Entra `cantidad` (> 0) del insumo al almacén de su obra, valuada a `costo_unitario`
        (por unidad de Opus, sin IVA)."""
        self.exigir([insumo])
        lote = _lote(insumo, partida, lote)
        cantidad = cantidad.en_opus
        if cantidad <= 0:
            raise MovimientoRechazado(insumo, "La cantidad que entra debe ser mayor que cero.")
        if costo_unitario is None or costo_unitario < 0:
            raise MovimientoRechazado(insumo, "El costo no puede ser negativo.")
        return _escribir(
            insumo,
            Sentido.ENTRADA,
            cantidad,
            _diez_decimales(costo_unitario),
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
        )

    def salida(
        self, insumo, cantidad: unidades.Cantidad, *, origen, quien, partida=None, lote=_SIN_LOTE
    ) -> Movimiento:
        """Sale `cantidad` (> 0) del insumo, valuada al costo promedio vigente: lo que diga
        `lo_que_sale`. Nunca rebasa la existencia."""
        return self.en_fila(insumo).salida(
            cantidad, origen=origen, quien=quien, partida=partida, lote=lote
        )

    def entrega_directa(
        self,
        insumo,
        cantidad: unidades.Cantidad,
        *,
        costo_unitario: Decimal,
        partida,
        lote=_SIN_LOTE,
        origen,
        quien,
    ) -> tuple[Movimiento, Movimiento]:
        """Lo que llega directo al frente: entra y sale a la vez (`cantidad` > 0), las dos al
        mismo `costo_unitario` y cargada la salida a `partida` y `lote`. Así no cambian la
        existencia ni el valor ni el costo promedio de lo que hay en el almacén."""
        self.exigir([insumo])
        if partida is None:
            raise MovimientoRechazado(
                insumo, "La entrega directa se carga a una partida de control."
            )
        lote = _lote(insumo, partida, lote)
        entrada = self.entrada(
            insumo, cantidad, costo_unitario=costo_unitario, origen=origen, quien=quien
        )
        salida = _escribir(
            insumo,
            Sentido.SALIDA,
            entrada.cantidad,
            entrada.costo_unitario,
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
        )
        return entrada, salida


class SalidasEnFila:
    """Salidas seguidas de un insumo que la unidad de trabajo ya tiene (`UnidadDeTrabajo.en_fila`):
    su saldo se lee una vez y cada salida parte de lo que dejó la anterior, con las reglas de
    `UnidadDeTrabajo.salida` (que es una fila de una). Por salida queda solo el INSERT de su
    movimiento."""

    def __init__(self, insumo, saldo: "_Saldo"):
        self._insumo = insumo
        self._saldo = saldo

    @property
    def existencia(self) -> Decimal:
        """Lo que hay, en unidad de Opus, tras las salidas de la fila; un residuo de redondeo es 0
        (`existencia`)."""
        return _sin_residuo(self._saldo.cantidad)

    def lo_que_sale(self, cantidad: unidades.Cantidad) -> Decimal:
        """`UnidadDeTrabajo.lo_que_sale`, contra lo que dejó la fila."""
        return unidades.lo_que_sale(cantidad, self._saldo.cantidad)

    def revisar(self, cantidad: unidades.Cantidad) -> Decimal:
        """Lo que sacaría `salida` con `cantidad` (`lo_que_sale`), sin moverlo; lanza su mismo
        rechazo si no es mayor que cero o la existencia no la cubre."""
        insumo = self._insumo
        if cantidad.en_opus <= 0:
            raise MovimientoRechazado(insumo, "La cantidad que sale debe ser mayor que cero.")
        sale = self.lo_que_sale(cantidad)
        if not 0 < sale <= self._saldo.cantidad:
            raise MovimientoRechazado(
                insumo,
                f"Sale más de la existencia: hay {exacta(self.existencia)} {insumo.unidad}.",
            )
        return sale

    def salida(
        self, cantidad: unidades.Cantidad, *, origen, quien, partida=None, lote=_SIN_LOTE
    ) -> Movimiento:
        """`UnidadDeTrabajo.salida`, contra lo que dejó la fila."""
        insumo = self._insumo
        lote = _lote(insumo, partida, lote)
        sale = self.revisar(cantidad)
        return _escribir(
            insumo,
            Sentido.SALIDA,
            sale,
            self._saldo.promedio,
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
            saldo=self._saldo,  # `mover` lo deja como queda tras esta salida
        )


_abiertas = threading.local()  # `pila`: las unidades abiertas en este hilo (y su conexión)


@contextmanager
def unidad_de_trabajo(insumos) -> Iterator[UnidadDeTrabajo]:
    """Abre la unidad de trabajo con todos los `insumos` que la operación va a tocar (None se
    ignora): los bloquea de entrada, en una sola consulta y por pk, hasta el fin de la
    transacción. Si ya hay una abierta en este hilo que los cubre, se une a ella sin volver a
    bloquear; si la abierta no los cubre, es un error de programación (`RuntimeError`). No
    está atada a la transacción: al salir deja de cubrirlos (los candados siguen hasta el
    COMMIT)."""
    insumos = list(insumos)
    pila = _pila()
    with transaction.atomic():
        if pila:
            pila[-1].exigir(insumos)
            yield pila[-1]
            return
        pks = _pks_de(insumos)
        _tomar(pks)
        pila.append(UnidadDeTrabajo(frozenset(pks)))
        try:
            yield pila[-1]
        finally:
            pila.pop()


def registrar_entrada(
    insumo,
    cantidad: unidades.Cantidad,
    *,
    costo_unitario: Decimal,
    origen,
    quien,
    partida=None,
    lote=_SIN_LOTE,
) -> Movimiento:
    """Atajo de un insumo: `UnidadDeTrabajo.entrada` en su propia unidad (o en la abierta que
    lo cubre)."""
    with unidad_de_trabajo([insumo]) as trabajo:
        return trabajo.entrada(
            insumo,
            cantidad,
            costo_unitario=costo_unitario,
            origen=origen,
            quien=quien,
            partida=partida,
            lote=lote,
        )


def registrar_salida(
    insumo, cantidad: unidades.Cantidad, *, origen, quien, partida=None, lote=_SIN_LOTE
) -> Movimiento:
    """Atajo de un insumo: `UnidadDeTrabajo.salida` en su propia unidad (o en la abierta que lo
    cubre)."""
    with unidad_de_trabajo([insumo]) as trabajo:
        return trabajo.salida(
            insumo, cantidad, origen=origen, quien=quien, partida=partida, lote=lote
        )


def registrar_entrega_directa(
    insumo,
    cantidad: unidades.Cantidad,
    *,
    costo_unitario: Decimal,
    partida,
    lote=_SIN_LOTE,
    origen,
    quien,
) -> tuple[Movimiento, Movimiento]:
    """Atajo de un insumo: `UnidadDeTrabajo.entrega_directa` en su propia unidad (o en la
    abierta que lo cubre)."""
    with unidad_de_trabajo([insumo]) as trabajo:
        return trabajo.entrega_directa(
            insumo,
            cantidad,
            costo_unitario=costo_unitario,
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
        )


def existencia(insumo) -> Decimal:
    """En unidad de Opus. Un residuo de redondeo (`unidades.es_residuo`, el umbral con que el
    libro ya lo valúa en cero) no es existencia: se lee 0. El libro guarda el saldo tal cual y
    la siguiente entrada parte de él."""
    return _sin_residuo(_saldos(Movimiento.objects.filter(insumo=insumo)).get(insumo.pk, CERO))


def existencias(obra) -> dict[int, Decimal]:
    """Los insumos de la obra con existencia (`existencia`): sin los que solo tienen un resto."""
    return {
        pk: saldo
        for pk, saldo in _saldos(Movimiento.objects.filter(insumo__obra=obra)).items()
        if _sin_residuo(saldo)
    }


def costo_promedio(insumo) -> Decimal | None:
    """Costo ponderado por unidad de Opus de lo que hay del insumo; None si nunca entró nada."""
    return _ultimos(Movimiento.objects.filter(insumo=insumo)).get(insumo.pk)


def costos_promedio(obra) -> dict[int, Decimal]:
    return _ultimos(Movimiento.objects.filter(insumo__obra=obra))


def costos_promedio_de(insumos) -> dict[int, Decimal]:
    return _ultimos(Movimiento.objects.filter(insumo__in=insumos))


def del_origen(origen) -> QuerySet[Movimiento]:
    return de_los_origenes([origen])


def de_los_origenes(origenes) -> QuerySet[Movimiento]:
    """Lo que registraron `origenes`, todos del mismo modelo."""
    if not origenes:
        return Movimiento.objects.none()
    return Movimiento.objects.filter(
        origen_tipo=ContentType.objects.get_for_model(origenes[0]),
        origen_id__in=[origen.pk for origen in origenes],
    )


def cargado(partidas, insumos=None) -> dict[tuple[int, int], Decimal]:
    """Lo cargado a cada partida de control por insumo, en unidad de Opus: sus salidas menos sus
    devoluciones al almacén (las entradas con partida). Solo los pares con movimientos."""
    movimientos = Movimiento.objects.filter(partida__in=partidas)
    if insumos is not None:
        movimientos = movimientos.filter(insumo__in=insumos)
    signo = Case(
        When(sentido=Sentido.ENTRADA, then=-F("cantidad")),
        default=F("cantidad"),
        output_field=DecimalField(max_digits=24, decimal_places=10),
    )
    filas = movimientos.order_by().values("partida", "insumo").annotate(total=Sum(signo))
    return {(fila["partida"], fila["insumo"]): fila["total"] for fila in filas}


def consumo(obra, *, al=None) -> dict[tuple[int | None, int | None], Decimal]:
    """La parte del consumo de la obra que pasa por el libro, por imputación (partida, lote):
    el importe (cantidad × costo con que salió: el promedio, o el del pedido en una entrega
    directa; sin IVA) de las salidas con partida menos el de las entradas con partida
    (devoluciones al almacén); en `(None, None)`, el faltante del inventario inicial (las
    salidas sin partida de un ajuste de un conteo `inicial`). Los traspasos enviados y los
    ajustes en menos no son consumo; las compras previas no pasan por el libro y las suma quien
    reporta. `al` es una fecha local inclusiva sobre `registrado_en`. Solo las imputaciones con
    movimientos, aunque sumen cero. Una consulta."""
    filas = (
        _registrados(obra, al=al)
        .filter(Q(partida__isnull=False) | _faltante_inicial(obra))
        .order_by()
        .values("partida", "lote")
        .annotate(total=Sum(_consumido()))
    )
    return {(fila["partida"], fila["lote"]): fila["total"] for fila in filas}


@dataclass(frozen=True)
class ConsumoPorDia:
    """`con_partida`: el consumo con partida de cada día local de registro con movimientos con
    partida, aunque sumen cero; `faltante_inicial`: el del inventario inicial, sin días."""

    con_partida: dict[datetime.date, Decimal]
    faltante_inicial: Decimal


def consumo_por_dia(obra, *, al: datetime.date) -> ConsumoPorDia:
    """El `consumo` de la obra hasta `al` inclusive, con partida por día local de registro (sin
    separar imputaciones) y el faltante del inventario inicial aparte: la vista por semana del
    reporte de costo lo reparte en sus semanas. Una consulta."""
    con_partida = Q(partida__isnull=False)
    filas = (
        _registrados(obra, al=al)
        .filter(con_partida | _faltante_inicial(obra))
        .annotate(dia=TruncDate("registrado_en"))
        .order_by()
        .values("dia")
        .annotate(
            con_partida=Sum(_consumido(), filter=con_partida),
            faltante=Sum(_consumido(), filter=~con_partida),
        )
        .values_list("dia", "con_partida", "faltante")
    )
    por_dia: dict[datetime.date, Decimal] = {}
    faltante_inicial = CERO
    for dia, del_dia, faltante in filas:
        if del_dia is not None:  # el día con movimientos con partida, aunque sumen cero
            por_dia[dia] = del_dia
        faltante_inicial += faltante or CERO
    return ConsumoPorDia(dict(sorted(por_dia.items())), faltante_inicial)


def _consumido():
    """El importe de un movimiento en el consumo: la salida suma y la entrada (la devolución al
    almacén) resta."""
    importe = F("cantidad") * F("costo_unitario")
    return Case(When(sentido=Sentido.ENTRADA, then=-importe), default=importe, output_field=IMPORTE)


@dataclass(frozen=True)
class Cuadre:
    """Las cifras del almacén de una obra a una fecha, sin IVA (ver «Cuadre» arriba): con lo
    consumido a la misma fecha, comprado + traspasos + ajustes - en almacén = consumido."""

    comprado: Decimal
    traspasos: Decimal
    ajustes: Decimal
    en_almacen: Decimal


def cuadre(obra, al: datetime.date) -> Cuadre:
    """Las cifras del cuadre del almacén de la obra con lo registrado hasta `al` inclusive; lo
    consumido es `consumo(obra, al=al)`, que no se lee aquí. Una consulta."""
    tipo = ContentType.objects.get_for_model
    traspaso, ajuste = tipo(Traspaso), tipo(Ajuste)
    propios = [traspaso, ajuste, tipo(Salida), tipo(DevolucionAlAlmacen)]
    importe = F("cantidad") * F("costo_unitario")
    con_signo = Case(
        When(sentido=Sentido.SALIDA, then=-importe), default=importe, output_field=IMPORTE
    )
    sin_imputacion = Q(partida__isnull=True)
    cifras = _registrados(obra, al=al).aggregate(
        comprado=Sum(con_signo, filter=sin_imputacion & ~Q(origen_tipo__in=propios)),
        traspasos=Sum(con_signo, filter=sin_imputacion & Q(origen_tipo=traspaso)),
        ajustes=Sum(
            con_signo,
            filter=sin_imputacion & Q(origen_tipo=ajuste) & ~_faltante_inicial(obra),
        ),
        en_almacen=Sum(con_signo),
    )
    return Cuadre(**{cifra: total or CERO for cifra, total in cifras.items()})


def _registrados(obra, *, al=None) -> QuerySet[Movimiento]:
    """Los movimientos de la obra registrados hasta `al`, fecha local inclusiva."""
    movimientos = Movimiento.objects.filter(insumo__obra=obra)
    if al is not None:
        movimientos = movimientos.filter(registrado_en__date__lte=al)
    return movimientos


def _faltante_inicial(obra) -> Q:
    """El faltante del inventario inicial de la obra: las salidas sin partida de los ajustes de
    un conteo `inicial`. Es consumo, no ajuste."""
    return Q(
        partida__isnull=True,
        sentido=Sentido.SALIDA,
        origen_tipo=ContentType.objects.get_for_model(Ajuste),
        origen_id__in=Ajuste.objects.filter(insumo__obra=obra, conteo__inicial=True).values("pk"),
    )


def _saldos(movimientos) -> dict[int, Decimal]:
    signo = Case(
        When(sentido=Sentido.SALIDA, then=-F("cantidad")),
        default=F("cantidad"),
        output_field=DecimalField(max_digits=24, decimal_places=10),
    )
    filas = movimientos.order_by().values("insumo").annotate(saldo=Sum(signo))
    return {fila["insumo"]: fila["saldo"] for fila in filas}


def _sin_residuo(saldo: Decimal) -> Decimal:
    """La existencia que es un saldo: 0 si es residuo de redondeo."""
    return CERO if unidades.es_residuo(saldo) else saldo


def _ultimos(movimientos) -> dict[int, Decimal]:
    """El costo promedio que dejó el último movimiento de cada insumo."""
    filas = movimientos.order_by("insumo", "-pk").distinct("insumo")
    return dict(filas.values_list("insumo", "promedio"))


@dataclass
class _Saldo:
    """Lo que hay de un insumo y lo que vale tras un movimiento."""

    cantidad: Decimal = CERO
    valor: Decimal = CERO
    promedio: Decimal | None = None

    def mover(self, sentido: str, cantidad: Decimal, costo_unitario: Decimal) -> None:
        anterior, habia = self.promedio, not unidades.es_residuo(self.cantidad)
        if not habia:
            self.valor = CERO  # un residuo de redondeo no vale nada
        signo = -1 if sentido == Sentido.SALIDA else 1
        self.cantidad += signo * cantidad
        self.valor += signo * cantidad * costo_unitario
        if unidades.es_residuo(self.cantidad):
            self.valor = CERO  # sin existencia no queda valor; el promedio es el último que hubo
            return
        calculado = _diez_decimales(self.valor / self.cantidad)
        if sentido == Sentido.SALIDA and costo_unitario == anterior:
            self.promedio = anterior  # sale al promedio: no lo mueve
        elif sentido == Sentido.ENTRADA and not habia:
            self.promedio = costo_unitario  # no había nada: la entrada fija el promedio
        elif _creible(calculado, anterior, costo_unitario, entrada=sentido == Sentido.ENTRADA):
            self.promedio = calculado
        # Si no, el valor no cuadraba (residuo de redondeo): se conserva el promedio anterior.
        if self.promedio != calculado:
            self.valor = self.cantidad * self.promedio  # que valor y promedio sigan cuadrando


def _creible(promedio, anterior, costo_unitario, *, entrada) -> bool:
    """Si el promedio recalculado es creíble: nunca negativo y, tras una entrada, entre el
    promedio anterior y el costo que entró."""
    if promedio < 0:
        return False
    if not entrada or anterior is None:
        return True
    return min(anterior, costo_unitario) <= promedio <= max(anterior, costo_unitario)


def _pks_de(insumos) -> set[int]:
    return {insumo.pk for insumo in insumos if insumo is not None}


def _tomar(pks) -> None:
    """Bloquea los insumos en orden de pk (el único orden en que se bloquean insumos). FOR NO
    KEY UPDATE: forma en fila a quien mueve o ajusta el insumo sin detener a quien solo inserta
    algo que lo referencia. Solo su fila (`of`) y con su propio orden: el de `Insumo` pasa por
    la obra."""
    if pks:
        en_orden = (
            Insumo.objects.select_for_update(no_key=True, of=("self",))
            .filter(pk__in=pks)
            .order_by("pk")
        )
        list(en_orden.values_list("pk", flat=True))


def _pila() -> list[UnidadDeTrabajo]:
    if not hasattr(_abiertas, "pila"):
        _abiertas.pila = []
    return _abiertas.pila


def _ultimo_saldo(insumo) -> _Saldo:
    """Cómo dejó al insumo su último movimiento; la unidad de trabajo ya lo tiene bloqueado."""
    ultimo = (
        Movimiento.objects.filter(insumo=insumo)
        .order_by("-pk")
        .values_list("saldo", "valor", "promedio")
        .first()
    )
    return _Saldo(*ultimo) if ultimo else _Saldo()


def _lote(insumo, partida, lote):
    """El lote de la imputación: con partida, el llamador lo escribe siempre (None en
    urbanización); sin partida no hay lote. Olvidarlo o mandarlo sin partida es un error de
    programación."""
    if partida is not None and lote is _SIN_LOTE:
        raise RuntimeError(
            f"{insumo.clave} ({insumo.descripcion}): el movimiento lleva partida: escribe "
            "lote= (None en urbanización)."
        )
    if partida is None and lote is not _SIN_LOTE and lote is not None:
        raise RuntimeError(
            f"{insumo.clave} ({insumo.descripcion}): un movimiento sin partida no lleva lote."
        )
    return None if lote is _SIN_LOTE else lote


def _escribir(
    insumo, sentido, cantidad, costo_unitario, *, partida, lote, origen, quien, saldo=None
) -> Movimiento:
    """Registra el movimiento con cómo deja al insumo (ya bloqueado por la unidad de trabajo);
    `saldo`, si quien llama ya lo leyó."""
    saldo = saldo or _ultimo_saldo(insumo)
    saldo.mover(sentido, cantidad, costo_unitario)
    return Movimiento.objects.create(
        insumo=insumo,
        sentido=sentido,
        cantidad=cantidad,
        costo_unitario=costo_unitario,
        partida=partida,
        lote=lote,
        origen=origen,
        registrado_por=quien,
        saldo=saldo.cantidad,
        valor=saldo.valor,
        promedio=saldo.promedio,
    )


def _diez_decimales(valor: Decimal) -> Decimal:
    return Decimal(valor).quantize(_DIEZ_DECIMALES, ROUND_HALF_UP)
