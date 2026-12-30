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
    existencias(obra) -> {insumo_pk: Decimal}      # lo de su almacén, solo lo que tiene existencia
                                                   # distinta de 0 (un residuo de redondeo se lee
                                                   # 0: no cuenta), por la ficha que lo representa
    existencias_de(insumos) -> {insumo_pk: Decimal}  # la de cada uno, por su propio pk; 0 si no hay
    costo_promedio(insumo) -> Decimal | None       # por unidad de Opus; None si nunca entró nada
    costos_promedio(obra) -> {insumo_pk: Decimal}  # de lo que alguna vez tuvo existencia
    costos_promedio_de(insumos) -> {insumo_pk: Decimal}
    del_origen(origen) -> QuerySet[Movimiento]     # lo que registró un origen (una recepción…)
    de_los_origenes(origenes) -> QuerySet[Movimiento]  # de varios del mismo modelo
    cargado(partidas, insumos=None) -> {(partida_pk, insumo_pk): Decimal}  # salidas - devueltas
    consumo(obra, *, al=None) -> {(partida_pk, lote_pk | None): Decimal}
                                                   # importe por imputación; (None, None) es el
                                                   # faltante del inventario inicial
    consumo_por_dia(obra, *, al) -> ConsumoPorDia  # con partida por día local; el faltante
                                                   # del inventario inicial, aparte
    cuadre(obra, al) -> Cuadre                     # comprado, traspasos, ajustes y en almacén,
                                                   # del almacén de la obra
    recibido(obras, claves=None, *, al=None) -> {(obra_pk, clave): Decimal}  # lo que cada obra
                                                   # metió al almacén menos lo devuelto a proveedor
    entre_obras(obras, al) -> {(obra_pk, clave): EntreObras}  # de cada obra, cuánto entró por
                                                   # ella, cuánto usó y cuánto tomó de las demás
    IMPORTE                                        # el campo de cantidad × costo sin redondear,
                                                   # para sumar importes en una consulta

Existencias, saldos y lo cargado van en **unidad de Opus**. Los movimientos reciben la cantidad
en su unidad (`almacen.unidades.Cantidad`) y la convierten ellos: lo que guarda el documento
(`cantidad.en_opus` en una entrada, `trabajo.lo_que_sale` en una salida) y lo que guarda el
libro no pueden discrepar; quien ya tiene la cantidad en unidad de Opus manda
`unidades.Cantidad(en_opus)`. El costo es por unidad de
Opus y sin IVA. `origen` es cualquier instancia de modelo: el almacén guarda la referencia sin
conocer su app (la recepción de compras, una salida, un traspaso, un ajuste…).

**Los insumos son por obra; la existencia, por almacén y clave** (ADR 0039). El almacén que surte a
la obra del insumo lo dice `almacen.almacenes`, y todas las obras que surte comparten la existencia
y el costo promedio de una clave: `existencia` y `costo_promedio` de un insumo son los de su clave
en su almacén. `existencias(obra)` y `costos_promedio(obra)` traen todo el almacén de la obra, cada
clave con la ficha (el insumo) que la representa ante ella: la suya o, si no la tiene, la de pk
menor entre las obras del almacén. Las claves se comparan exactas. Cada movimiento guarda su
existencia y de qué **obra** es, la de su insumo; el de un traspaso o un ajuste (también los de un
conteo) es del almacén y no lleva obra. Lo del almacén se lee por la existencia (existencias, costo
promedio, cuadre) y lo de la obra, por la obra del movimiento (consumo).

**Imputación**: `partida` (una `PartidaDeControl`) y `lote` (un `Lote`, None en urbanización),
los dos en el movimiento y fijados el día del registro: no cambian si una versión mueve la
partida a otro lote. El lote lo manda quien registra (el de hoy de la partida en una salida, el
de la salida en su devolución, el de la requisición en una entrega directa): el libro no lo
deduce ni comprueba que sea del presupuesto de la partida (eso lo hacen los llamadores con
`vigente.admite_cargos`). Con partida, `lote=` se escribe siempre (olvidarlo es un error de
programación, `RuntimeError`, como `exigir`); sin partida no se admite. Una salida con partida
se carga a ella; una entrada con partida (la devolución al almacén) le resta. Sin partida, el
movimiento no se carga a ninguna (recepciones, traspasos, ajustes, el consumo previo del
inventario inicial). `consumo` es el importe (cantidad × costo del movimiento) de las salidas con
partida menos las entradas con partida, por (partida, lote), más, en `(None, None)`, el faltante
del inventario inicial: la parte que le tocó a la obra (`ParteDelInventarioInicial`, que escribe
`almacen.reparto`) de las salidas de sus ajustes. El faltante sin partes, los traspasos enviados y
los ajustes en menos no son consumo de nadie. `al` corta por fecha local de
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
Cada movimiento guarda cómo deja a la existencia (`saldo`, `valor`, `promedio`): el siguiente
parte del último, con la existencia bloqueada para que dos movimientos a la vez se formen en fila.

**Unidad de trabajo**: toda operación que mueve el almacén la abre con todos los insumos que va
a tocar (`unidad_de_trabajo`), que toma hasta el fin de la transacción, de una vez y en este
orden: (1) compartidas, la liga de la obra de cada insumo con su almacén y su ficha
(`almacenes.fijar`), para que nadie cambie de almacén a la obra ni la unidad de Opus mientras
tanto; (2) da de alta las existencias que falten, por almacén y clave, sin preguntar cuáles; y
(3) bloquea las existencias (FOR NO KEY UPDATE, solo su fila), en una consulta y siempre por pk.
Dos operaciones con lo mismo en distinto orden, también desde dos obras del mismo almacén, se
forman en fila en vez de quedar en deadlock (ADR 0010: el documento antes, los orígenes del pedido
después). Es el único que bloquea existencias. El saldo se lee después, nunca con algo leído antes
de esperar. Dentro, los movimientos y las
lecturas de saldo ya no bloquean; las reglas del llamador que necesitan la fila (fuera de
explosión, lo devuelto de una salida, un solo ajuste pendiente, lo contado) corren dentro. Es
reentrante: dentro de otra que ya cubre los insumos, se une a ella sin SQL (así un atajo de un
insumo sirve dentro de una operación más grande); pedir uno que no cubre es un error de
programación. Los candados son por hilo, como la conexión. Las operaciones del almacén y de
compras abren la suya; los atajos de un insumo son para preparar pruebas.

**Cuadre** (el reporte de costo, ADR 0016): las cifras del almacén que surte a la obra con
lo registrado hasta el día `al` inclusive, valuado con la cantidad y el costo de cada movimiento,
sin IVA. Lo consumido no es una de ellas: es el **consumo** a la misma fecha de todas las obras que
surte (`consumo(obra, al=al)` de cada una, todas sus imputaciones y el faltante del inventario
inicial). **Comprado** es lo que entró
de fuera del almacén (las recepciones) menos lo que salió hacia fuera sin imputación (las
devoluciones a proveedor); lo que llegó directo al frente entra a comprado y su salida es consumo.
**Traspasos**, recibidos menos enviados; **ajustes**, en más menos en menos, sin el faltante del
inventario inicial, que es consumo (el sobrante sí cuenta). **En almacén** es la suma con signo
de todos los movimientos. Así comprado + traspasos + ajustes - en almacén = consumido, exacto, y
es una prueba: el cuadre y el consumo se calculan por separado, y un movimiento que una regla deje
fuera de los dos, o en los dos, lo descuadra. En almacén difiere de la existencia × el costo
promedio solo por el residuo de salir a un promedio redondeado (diez decimales), que queda a la
vista en vez de esconderse.

**Material entre obras** (`entre_obras`, ADR 0016): por clave, cuánto entró al almacén por cada
obra, cuánto usó y cuánto tomó de las demás. **Entró** lo recibido menos lo devuelto a proveedor
(`recibido`) y su parte del sobrante del inventario inicial; **usó** lo que salió a sus partidas
menos lo que volvió, y su parte del faltante; **tomó** lo que usó de más sobre lo que entró, al
costo promedio de lo que usó, y nunca es negativo. Cada clave va por su cuenta: lo que sobra de una
no tapa lo tomado de otra. Lo que llegó directo al frente no pasó por la bodega y no cuenta en
ninguna de las tres; los traspasos y los ajustes no son de ninguna obra. No dice de cuál se tomó:
con tres obras no se sabe.

Quien llama no traduce `MovimientoRechazado` a su propio error: le llega a la vista, que lo
atrapa junto con el suyo y muestra `str(error)`: el mismo texto (insumo y causa) en todas las
pantallas (historia 21).
"""

import datetime
import threading
from collections import defaultdict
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
    FilteredRelation,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    When,
)
from django.db.models.functions import Coalesce, TruncDate

from almacen import almacenes, unidades
from almacen.cifras import exacta
from almacen.models import (
    Ajuste,
    DevolucionAlAlmacen,
    Existencia,
    Movimiento,
    ParteDelInventarioInicial,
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
    """Los insumos cuya existencia una operación ya tiene bloqueada ({insumo_pk: existencia_pk});
    dentro se mueven y se leen sus saldos.
    Se obtiene con `unidad_de_trabajo(insumos)`; pedirle un insumo que no cubre es un error de
    programación (`RuntimeError`): bloquearlo tarde rompería el orden."""

    def __init__(self, existencias: dict[int, int]):
        self._existencias = existencias

    def exigir(self, insumos) -> None:
        """Truena si alguno de `insumos` (None se ignora) no está en la unidad; para las reglas
        del llamador que necesitan su existencia bloqueada."""
        fuera = [i for i in insumos if i is not None and i.pk not in self._existencias]
        if fuera:
            nombres = ", ".join(f"{i.clave} ({i.descripcion})" for i in fuera)
            raise RuntimeError(
                f"{nombres}: no está en la unidad de trabajo del almacén; ábrela de entrada "
                "con todos los insumos que va a tocar."
            )

    def existencia(self, insumo) -> Decimal:
        """En unidad de Opus, leída ya bloqueada; un residuo de redondeo es 0 (`existencia`)."""
        return _sin_residuo(self._saldo(insumo).cantidad)

    def costo_promedio(self, insumo) -> Decimal | None:
        return self._saldo(insumo).promedio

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
        saldo = self._saldo(insumo)
        return SalidasEnFila(insumo, self._existencias[insumo.pk], saldo)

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
        """Entra `cantidad` (> 0) del insumo al almacén que surte a su obra, valuada a
        `costo_unitario` (por unidad de Opus, sin IVA)."""
        self.exigir([insumo])
        lote = _lote(insumo, partida, lote)
        cantidad = cantidad.en_opus
        if cantidad <= 0:
            raise MovimientoRechazado(insumo, "La cantidad que entra debe ser mayor que cero.")
        if costo_unitario is None or costo_unitario < 0:
            raise MovimientoRechazado(insumo, "El costo no puede ser negativo.")
        return _escribir(
            insumo,
            self._existencias[insumo.pk],
            Sentido.ENTRADA,
            cantidad,
            _diez_decimales(costo_unitario),
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
            saldo=self._saldo(insumo),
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
            self._existencias[insumo.pk],
            Sentido.SALIDA,
            entrada.cantidad,
            entrada.costo_unitario,
            partida=partida,
            lote=lote,
            origen=origen,
            quien=quien,
            saldo=self._saldo(insumo),
        )
        return entrada, salida

    def _saldo(self, insumo) -> "_Saldo":
        """Cómo dejó su último movimiento a la existencia del insumo."""
        self.exigir([insumo])
        return _ultimo_saldo(self._existencias[insumo.pk])


class SalidasEnFila:
    """Salidas seguidas de un insumo que la unidad de trabajo ya tiene (`UnidadDeTrabajo.en_fila`):
    su saldo se lee una vez y cada salida parte de lo que dejó la anterior, con las reglas de
    `UnidadDeTrabajo.salida` (que es una fila de una). Por salida queda solo el INSERT de su
    movimiento."""

    def __init__(self, insumo, existencia: int, saldo: "_Saldo"):
        self._insumo = insumo
        self._existencia = existencia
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
            self._existencia,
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
    ignora): bloquea sus existencias de entrada, en una sola consulta y por pk, hasta el fin de la
    transacción (los tres pasos, arriba). Si ya hay una abierta en este hilo que los cubre, se
    une a ella sin volver a bloquear; si la abierta no los cubre, es un error de
    programación (`RuntimeError`). No está atada a la transacción: al salir deja de
    cubrirlos (los candados siguen hasta el COMMIT)."""
    insumos = list(insumos)
    pila = _pila()
    with transaction.atomic():
        if pila:
            pila[-1].exigir(insumos)
            yield pila[-1]
            return
        pila.append(UnidadDeTrabajo(_tomar(insumos)))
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
    del_insumo = Existencia.objects.filter(almacen__surte__obra=insumo.obra_id, clave=insumo.clave)
    movimientos = Movimiento.objects.filter(existencia__in=del_insumo)
    saldo = movimientos.aggregate(saldo=Sum(_con_signo(F("cantidad"))))["saldo"]
    return _sin_residuo(saldo or CERO)


def existencias(obra) -> dict[int, Decimal]:
    """Todo lo del almacén de la obra con existencia (`existencia`), sin lo que solo tiene un
    resto: cada clave, con la ficha que la representa ante la obra. Una consulta."""
    saldos = (
        _del_almacen_de(obra)
        .annotate(
            saldo=Sum(
                _con_signo(F("movimientos__cantidad"), sentido="movimientos__sentido"),
            )
        )
        .filter(saldo__isnull=False)
    )
    return {
        ficha: saldo for ficha, saldo in saldos.values_list("ficha", "saldo") if _sin_residuo(saldo)
    }


def existencias_de(insumos) -> dict[int, Decimal]:
    """La existencia (`existencia`) de cada uno de `insumos`, por su propio pk aunque a su clave la
    represente otra ficha; 0 si no hay nada. Una consulta."""
    su_existencia = Existencia.objects.filter(
        almacen__surte__obra=OuterRef("obra"), clave=OuterRef("clave")
    ).annotate(
        saldo=Sum(_con_signo(F("movimientos__cantidad"), sentido="movimientos__sentido")),
    )
    saldos = Insumo.objects.filter(pk__in={insumo.pk for insumo in insumos}).annotate(
        saldo=Subquery(su_existencia.values("saldo")[:1])
    )
    return {pk: _sin_residuo(saldo or CERO) for pk, saldo in saldos.values_list("pk", "saldo")}


def costo_promedio(insumo) -> Decimal | None:
    """Costo ponderado por unidad de Opus de lo que hay del insumo; None si nunca entró nada."""
    return costos_promedio_de([insumo]).get(insumo.pk)


def costos_promedio(obra) -> dict[int, Decimal]:
    """El costo promedio de cada clave del almacén de la obra que alguna vez tuvo existencia, con
    la ficha que la representa ante la obra. Una consulta."""
    promedios = _del_almacen_de(obra).annotate(promedio=_ultimo_promedio(OuterRef("pk")))
    return dict(promedios.filter(promedio__isnull=False).values_list("ficha", "promedio"))


def costos_promedio_de(insumos) -> dict[int, Decimal]:
    """El costo promedio de cada uno de `insumos` (o de sus pk) que alguna vez tuvo existencia,
    por su propio pk aunque a su clave la represente otra ficha. Una consulta."""
    su_existencia = Existencia.objects.filter(
        almacen__surte__obra=OuterRef("obra"), clave=OuterRef("clave")
    )
    promedios = (
        Insumo.objects.filter(pk__in={getattr(insumo, "pk", insumo) for insumo in insumos})
        .annotate(existencia=Subquery(su_existencia.values("pk")[:1]))
        .annotate(promedio=_ultimo_promedio(OuterRef("existencia")))
    )
    return dict(promedios.filter(promedio__isnull=False).values_list("pk", "promedio"))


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
    signo = _con_signo(F("cantidad"), resta=Sentido.ENTRADA)
    filas = movimientos.order_by().values("partida", "insumo").annotate(total=Sum(signo))
    return {(fila["partida"], fila["insumo"]): fila["total"] for fila in filas}


def consumo(obra, *, al=None) -> dict[tuple[int | None, int | None], Decimal]:
    """La parte del consumo de la obra que pasa por el libro, por imputación (partida, lote):
    el importe (cantidad × costo con que salió: el promedio, o el del pedido en una entrega
    directa; sin IVA) de las salidas con partida menos el de las entradas con partida
    (devoluciones al almacén); en `(None, None)`, su parte del faltante del inventario
    inicial de su almacén. Los traspasos enviados y los
    ajustes en menos no son consumo; las compras previas no pasan por el libro y las suma quien
    reporta. `al` es una fecha local inclusiva sobre `registrado_en`. Solo las imputaciones con
    movimientos, aunque sumen cero. Una consulta."""
    filas = (
        _hasta(al, _del_consumo(obra))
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
        _hasta(al, _del_consumo(obra))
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


def recibido(obras, claves=None, *, al=None) -> dict[tuple[int, str], Decimal]:
    """Lo que cada una de `obras` metió de esas claves (sin ellas, de todas) al almacén hasta `al`,
    fecha local inclusiva, menos lo que devolvió a proveedor, en unidad de Opus: sus entradas menos
    sus salidas, sin las de sus partidas (salidas y devoluciones al almacén). Lo que llegó directo
    al frente se cancela, porque entra y sale por lo mismo; lo de traspasos y ajustes no es de
    ninguna obra. Solo los pares con movimientos. Una consulta."""
    tipo = ContentType.objects.get_for_model
    movimientos = _hasta(al, Movimiento.objects.filter(obra__in=obras))
    if claves is not None:
        movimientos = movimientos.filter(existencia__clave__in=claves)
    filas = (
        movimientos.exclude(origen_tipo__in=[tipo(Salida), tipo(DevolucionAlAlmacen)])
        .order_by()
        .values_list("obra", "existencia__clave")
        .annotate(neto=Sum(_con_signo(F("cantidad"))))
    )
    return {(obra, clave): neto for obra, clave, neto in filas}


@dataclass
class EntreObras:
    """Lo de una clave en una obra (ver «Material entre obras» arriba), en unidad de Opus."""

    entro: Decimal = CERO
    uso: Decimal = CERO
    importe_de_lo_que_uso: Decimal = CERO  # al costo con que salió, sin IVA

    @property
    def tomo(self) -> Decimal:
        """De las demás obras. El residuo de convertir la salida a la unidad de Opus no es material:
        no se tomó nada."""
        de_mas = self.uso - self.entro
        if self.uso <= 0 or de_mas <= 0 or unidades.es_residuo(de_mas, self.uso):
            return CERO
        return de_mas

    @property
    def importe_de_lo_que_tomo(self) -> Decimal:
        """Al costo promedio de lo que usó."""
        return self.tomo * self.importe_de_lo_que_uso / self.uso if self.tomo else CERO


def entre_obras(obras, al: datetime.date) -> dict[tuple[int, str], EntreObras]:
    """Por (pk de la obra, clave), lo que entró por cada una de `obras`, lo que usó y lo que tomó
    hasta `al`, fecha local inclusiva (ver «Material entre obras» arriba). Solo lee lo de `obras`:
    las demás del almacén ni se consultan. Sin los pares en que no entró ni se usó nada. Tres
    consultas."""
    tipo = ContentType.objects.get_for_model
    importe = F("cantidad") * F("costo_unitario")
    por_par: defaultdict[tuple[int, str], EntreObras] = defaultdict(EntreObras)
    for par, neto in recibido(obras, al=al).items():
        por_par[par].entro += neto
    del_frente = [tipo(Salida), tipo(DevolucionAlAlmacen)]
    usado = (
        _hasta(al, Movimiento.objects.filter(obra__in=obras, origen_tipo__in=del_frente))
        .order_by()
        .values_list("obra", "existencia__clave")
        .annotate(
            uso=Sum(_con_signo(F("cantidad"), resta=Sentido.ENTRADA)),
            importe=Sum(
                Case(
                    When(sentido=Sentido.ENTRADA, then=-importe),
                    default=importe,
                    output_field=IMPORTE,
                )
            ),
        )
    )
    for obra, clave, uso, del_uso in usado:
        por_par[obra, clave].uso += uso
        por_par[obra, clave].importe_de_lo_que_uso += del_uso
    partes = ParteDelInventarioInicial.objects.filter(
        obra__in=obras, movimiento__registrado_en__date__lte=al
    ).values_list(
        "obra",
        "movimiento__existencia__clave",
        "movimiento__sentido",
        "cantidad",
        "movimiento__costo_unitario",
    )
    for obra, clave, sentido, cantidad, costo in partes:
        suyo = por_par[obra, clave]
        if sentido == Sentido.ENTRADA:
            suyo.entro += cantidad
        else:
            suyo.uso += cantidad
            suyo.importe_de_lo_que_uso += cantidad * costo
    return {par: suyo for par, suyo in por_par.items() if suyo.entro or suyo.uso}


def _consumido():
    """El importe de un movimiento de `_del_consumo`: la salida suma y la entrada (la devolución al
    almacén) resta; del faltante del inventario inicial, solo la parte de la obra."""
    importe = Coalesce(F("su_parte__cantidad"), F("cantidad")) * F("costo_unitario")
    return Case(When(sentido=Sentido.ENTRADA, then=-importe), default=importe, output_field=IMPORTE)


@dataclass(frozen=True)
class Cuadre:
    """Las cifras del almacén que surte a una obra a una fecha, sin IVA (ver «Cuadre» arriba): con
    lo consumido a la misma fecha, comprado + traspasos + ajustes - en almacén = consumido."""

    comprado: Decimal
    traspasos: Decimal
    ajustes: Decimal
    en_almacen: Decimal


def cuadre(obra, al: datetime.date) -> Cuadre:
    """Las cifras del cuadre del almacén de la obra con lo registrado hasta `al` inclusive; lo
    consumido es `consumo(obra, al=al)` de cada obra que surte, que no se lee aquí. Una
    consulta."""
    tipo = ContentType.objects.get_for_model
    traspaso, ajuste = tipo(Traspaso), tipo(Ajuste)
    propios = [traspaso, ajuste, tipo(Salida), tipo(DevolucionAlAlmacen)]
    importe = F("cantidad") * F("costo_unitario")
    con_signo = Case(
        When(sentido=Sentido.SALIDA, then=-importe), default=importe, output_field=IMPORTE
    )
    sin_imputacion = Q(partida__isnull=True)
    del_almacen = Movimiento.objects.filter(existencia__almacen__surte__obra=obra)
    cifras = _hasta(al, del_almacen).aggregate(
        comprado=Sum(con_signo, filter=sin_imputacion & ~Q(origen_tipo__in=propios)),
        traspasos=Sum(con_signo, filter=sin_imputacion & Q(origen_tipo=traspaso)),
        ajustes=Sum(
            con_signo,
            filter=sin_imputacion & Q(origen_tipo=ajuste) & ~_faltante_inicial(),
        ),
        en_almacen=Sum(con_signo),
    )
    return Cuadre(**{cifra: total or CERO for cifra, total in cifras.items()})


def _del_consumo(obra) -> QuerySet[Movimiento]:
    """Los movimientos que son consumo de la obra: los suyos con partida y el faltante del
    inventario inicial en que tiene parte, con ella en `su_parte` (a lo más una por movimiento)."""
    su_parte = FilteredRelation("partes", condition=Q(partes__obra=obra))
    del_faltante = Q(su_parte__isnull=False, sentido=Sentido.SALIDA)
    return Movimiento.objects.annotate(su_parte=su_parte).filter(
        Q(obra=obra, partida__isnull=False) | del_faltante
    )


def _hasta(al, movimientos) -> QuerySet[Movimiento]:
    """Los registrados hasta `al`, fecha local inclusiva; todos si es None."""
    return movimientos if al is None else movimientos.filter(registrado_en__date__lte=al)


def _faltante_inicial() -> Q:
    """El faltante del inventario inicial que es de alguna obra: las salidas con partes. Es consumo,
    no ajuste."""
    con_partes = ParteDelInventarioInicial.objects.values("movimiento")
    return Q(sentido=Sentido.SALIDA, pk__in=con_partes)


def _del_almacen_de(obra) -> QuerySet[Existencia]:
    """Las existencias del almacén de la obra, cada una con su `ficha`: el pk del insumo que
    representa a la clave ante ella (`almacenes.la_que_representa`)."""
    fichas = Insumo.objects.filter(
        clave=OuterRef("clave"), obra__en_su_almacen__almacen=OuterRef("almacen")
    ).order_by(*almacenes.la_que_representa(obra))
    return (
        Existencia.objects.filter(almacen__surte__obra=obra)
        .order_by()
        .annotate(ficha=Subquery(fichas.values("pk")[:1]))
    )


def _con_signo(cantidad, *, sentido: str = "sentido", resta: str = Sentido.SALIDA):
    """`cantidad` de un movimiento, en negativo si es de las que restan."""
    return Case(
        When(**{sentido: resta}, then=-cantidad),
        default=cantidad,
        output_field=DecimalField(max_digits=24, decimal_places=10),
    )


def _sin_residuo(saldo: Decimal) -> Decimal:
    """La existencia que es un saldo: 0 si es residuo de redondeo."""
    return CERO if unidades.es_residuo(saldo) else saldo


def _ultimo_promedio(existencia) -> Subquery:
    """El costo promedio que dejó el último movimiento de la existencia; nulo si no tiene ninguno.
    El orden es el de `movimiento_por_existencia`, para que lo lea del índice (`existencia_id`:
    por `existencia` a secas, Django ordena por el almacén y la clave)."""
    movimientos = Movimiento.objects.filter(existencia=existencia).order_by("-existencia_id", "-pk")
    return Subquery(movimientos.values("promedio")[:1])


@dataclass
class _Saldo:
    """Lo que hay en una existencia y lo que vale tras un movimiento."""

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


def _tomar(insumos) -> dict[int, int]:
    """Bloquea la existencia de cada insumo (None se ignora) y dice cuál es: {insumo_pk:
    existencia_pk}. Son los tres pasos de la unidad de trabajo (arriba), siempre en ese orden.

    El alta va antes del candado y con todas, ordenadas: quien espera ahí solo tiene filas recién
    insertadas, que nadie más ve, y no hay ciclo. El candado es en orden de pk (el único en que se
    bloquean existencias) y FOR NO KEY UPDATE: forma en fila a quien mueve o ajusta la clave sin
    detener a quien solo inserta algo que la referencia. Solo su fila (`of`)."""
    fijados = almacenes.fijar(insumos)
    if not fijados:
        return {}
    llaves = sorted(set(fijados.values()))
    Existencia.objects.bulk_create(
        [Existencia(almacen_id=almacen, clave=clave) for almacen, clave in llaves],
        ignore_conflicts=True,
    )
    de_cada_almacen = Q()
    for almacen in {almacen for almacen, _ in llaves}:
        claves = [clave for suyo, clave in llaves if suyo == almacen]
        de_cada_almacen |= Q(almacen=almacen, clave__in=claves)
    en_orden = (
        Existencia.objects.select_for_update(no_key=True, of=("self",))
        .filter(de_cada_almacen)
        .order_by("pk")
    )
    tomadas = {
        (almacen, clave): pk
        for pk, almacen, clave in en_orden.values_list("pk", "almacen", "clave")
    }
    if len(tomadas) != len(llaves):
        raise RuntimeError("No se pudieron tomar todas las existencias de la operación.")
    return {insumo: tomadas[llave] for insumo, llave in fijados.items()}


def _pila() -> list[UnidadDeTrabajo]:
    if not hasattr(_abiertas, "pila"):
        _abiertas.pila = []
    return _abiertas.pila


def _ultimo_saldo(existencia: int) -> _Saldo:
    """Cómo dejó a la existencia su último movimiento; la unidad de trabajo ya la bloqueó."""
    ultimo = (
        Movimiento.objects.filter(existencia=existencia)
        .order_by("-existencia_id", "-pk")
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
    insumo,
    existencia: int,
    sentido,
    cantidad,
    costo_unitario,
    *,
    partida,
    lote,
    origen,
    quien,
    saldo: _Saldo,
) -> Movimiento:
    """Registra el movimiento con cómo deja a su existencia (ya bloqueada por la unidad de
    trabajo), que está en `saldo`: lo mueve. Es de la obra del insumo, salvo el de un traspaso o un
    ajuste, que es del almacén."""
    saldo.mover(sentido, cantidad, costo_unitario)
    es_del_almacen = isinstance(origen, Traspaso | Ajuste)
    return Movimiento.objects.create(
        insumo=insumo,
        existencia_id=existencia,
        obra_id=None if es_del_almacen else insumo.obra_id,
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
