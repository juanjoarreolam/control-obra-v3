"""Libro de movimientos del almacén: el único lugar que escribe y calcula existencias y costos.

    with unidad_de_trabajo(insumos, obras=(), altas_en=()) as trabajo:  # bloquea de entrada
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
    preparar_existencias(insumos)                  # antes de abrir una unidad por insumo
    apartar_claves(almacen, claves)                # antes de dar de alta en él las que no tiene
    bloquear_para_publicar(obra, unidades)         # lo que toma `presupuesto` al publicar
    registrar_entrada / registrar_salida / registrar_entrega_directa(insumo, …)
                                                   # atajos de un insumo, en su unidad (pruebas)
    MovimientoRechazado(insumo, causa)             # el único rechazo: `.insumo`, `.causa`
    existencia(insumo) -> Decimal                  # en unidad de Opus
    existencias(obra) -> {insumo_pk: Decimal}      # de todo su almacén, una por clave; solo las
                                                   # distintas de 0 (un residuo se lee 0)
    costo_promedio(insumo) -> Decimal | None       # por unidad de Opus; None si nunca entró nada
    costos_promedio(obra) -> {insumo_pk: Decimal}  # de todo su almacén, lo que alguna vez entró
    costos_promedio_de(insumos) -> {insumo_pk: Decimal}
    del_origen(origen) -> QuerySet[Movimiento]     # lo que registró un origen (una recepción…)
    de_los_origenes(origenes) -> QuerySet[Movimiento]  # de varios del mismo modelo
    cargado(partidas, insumos=None) -> {(partida_pk, insumo_pk): Decimal}  # salidas - devueltas
    recibido_neto(obra, *, claves=None, al=None, hasta=None) -> {(clave, obra_pk): Decimal}
                                                   # recibido en su almacén por cada obra que surte,
                                                   # menos lo devuelto a proveedor; sin lo que llegó
                                                   # directo al frente
    consumo(obra, *, al=None) -> {(partida_pk, lote_pk | None): Decimal}
                                                   # importe por imputación; (None, None) es su
                                                   # parte del faltante del inventario inicial
    consumo_por_dia(obra, *, al) -> ConsumoPorDia  # con partida por día local; el faltante
                                                   # del inventario inicial, aparte
    consumido(obras, *, al) -> {obra_pk: Decimal}  # el total del consumo de cada una
    entro_y_uso(obras, *, al) -> {(clave, obra_pk): EntroYUso}  # lo que pasó por la bodega: lo que
                                                   # entró por cada obra y lo que usó (abajo)
    cuadre(obra, al) -> Cuadre                     # de su almacén: comprado, traspasos, ajustes
                                                   # y en almacén
    IMPORTE                                        # el campo de cantidad × costo sin redondear,
                                                   # para sumar importes en una consulta

Existencias, saldos y lo cargado van en **unidad de Opus**. Los movimientos reciben la cantidad
en su unidad (`almacen.unidades.Cantidad`) y la convierten ellos: lo que guarda el documento
(`cantidad.en_opus` en una entrada, `trabajo.lo_que_sale` en una salida) y lo que guarda el
libro no pueden discrepar; quien ya tiene la cantidad en unidad de Opus manda
`unidades.Cantidad(en_opus)`. El costo es por unidad de
Opus y sin IVA. `origen` es cualquier instancia de modelo: el almacén guarda la referencia sin
conocer su app (la recepción de compras, una salida, un traspaso, un ajuste…).

**Por almacén y clave** (ADR 0038). La existencia, el saldo y el costo promedio son de una clave en
un almacén, que puede surtir a varias obras (`almacen.almacenes`). Los insumos son por obra: el
cemento de dos obras del mismo almacén son dos insumos y una sola existencia (`models.Existencia`),
y `existencia` y `costo_promedio` leen lo mismo con cualquiera de los dos. `existencias` y
`costos_promedio` dan un renglón por clave, con el insumo que la representa ante la obra
(`almacenes.representante`): el suyo, o el de otra obra del almacén si ella no lo tiene.

**De quién es un movimiento**: el de una recepción, una devolución a proveedor, una salida, una
devolución al almacén o una entrega directa es de la obra de su insumo; el de un traspaso o un
ajuste (también el de un conteo) es del almacén y no lleva obra. Lo deduce el libro del `origen`.

**Imputación**: `partida` (una `PartidaDeControl`) y `lote` (un `Lote`, None en urbanización), los
dos en el movimiento y fijados el día del registro: no cambian si una versión mueve la partida a
otro lote. El lote lo manda quien registra (el de hoy de la partida en una salida, el de la salida
en su devolución, el de la requisición en una entrega directa): el libro no lo deduce ni comprueba
que sea del presupuesto de la partida (eso lo hacen los llamadores con `vigente.admite_cargos`).
Con partida, `lote=` se escribe siempre (olvidarlo es un error de programación, `RuntimeError`,
como `exigir`); sin partida no se admite. Una salida con partida se carga a ella; una entrada con
partida (la devolución al almacén) le resta. Sin partida, el movimiento no se carga a ninguna
(recepciones, traspasos, ajustes, el consumo previo del inventario inicial). `consumo` es, de los
movimientos de la obra, el importe (cantidad × costo del movimiento) de las salidas con partida
menos las entradas con partida, por (partida, lote), más, en `(None, None)`, su parte del faltante
del inventario inicial: el importe de su `models.ParteDeAjuste` en cada salida cuyo origen es un
ajuste repartido. Esas partes se fijan al autorizarlo y no cambian si otra obra se conecta después.
Un faltante sin partes, los traspasos enviados y los demás ajustes en menos no son consumo. `al`
corta por fecha local de `registrado_en`, inclusiva.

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
Cada movimiento guarda cómo deja la existencia (`saldo`, `valor`, `promedio`): el siguiente parte
del último, con ella bloqueada para que dos movimientos a la vez se formen en fila.

**Unidad de trabajo**: toda operación que mueve el almacén la abre con todos los insumos que va a
tocar (`unidad_de_trabajo`), que bloquea sus existencias (FOR NO KEY UPDATE, solo su fila) hasta el
fin de la transacción, de una vez y siempre por pk: dos operaciones con el mismo material en
distinto orden, desde la misma obra o desde dos que comparten almacén, se forman en fila en vez de
quedar en deadlock (ADR 0010: el documento antes, los orígenes del pedido después). Antes que ellas
comparte (FOR SHARE) la liga de cada obra con su almacén: ninguna se conecta a otro ni se separa
(`almacenes.conectar`) mientras se mueve su material; si ya se estaba moviendo de almacén, espera y
todo queda en el nuevo. La existencia que falte se crea antes de bloquear, por almacén y clave.
Después toma FOR SHARE los insumos que cubre: así mover el almacén espera a la publicación que les
está cambiando la unidad de Opus, y al revés, sin formar en fila a dos obras entre sí. Todo va en
una consulta (`_CANDADOS`). Es el único que bloquea existencias e insumos. `obras` son las que la
operación toca además de las de sus insumos (el destino de un traspaso), y `altas_en`, las obras
donde va a dar de alta un insumo, cuyo almacén comparte también: así ninguna obra entra mientras se
compara la unidad de la clave nueva. Cubre a un insumo si entró su obra y la existencia de su clave:
con el cemento de una obra y otra obra de su mismo almacén, cubre también el cemento de esa otra.
Dentro, los movimientos y las lecturas de saldo ya no bloquean; las reglas del llamador que
necesitan la fila (fuera de explosión, lo devuelto de una salida, un solo ajuste pendiente, lo
contado) corren dentro. Es reentrante: dentro de otra que ya cubre los insumos, se une a ella sin
SQL (así un atajo de un insumo sirve dentro de una operación más grande); pedir uno que no cubre es
un error de programación. Los candados son por hilo, como la conexión. Las operaciones del almacén y
de compras abren la suya; los atajos de un insumo son para preparar pruebas.

**Cuadre** (el reporte de costo, ADR 0016): las cifras del almacén de la obra, con los movimientos
de todas las que surte, con lo registrado hasta el día `al` inclusive, valuado con la cantidad y el
costo de cada movimiento, sin IVA. Lo consumido no es una de ellas: es el **consumo** a la misma
fecha (`consumo(obra, al=al)`, todas sus imputaciones y su parte del faltante del inventario
inicial; el de todas sus obras si surte a varias). **Comprado** es lo que entró de fuera del almacén
(las recepciones) menos lo que salió hacia fuera sin imputación (las devoluciones a proveedor); lo
que llegó directo al frente entra a comprado y su salida es consumo. **Traspasos**, recibidos menos
enviados; **ajustes**, en más menos en menos, sin el faltante del inventario inicial que se repartió
entre las obras, que es su consumo (el sobrante sí cuenta). **En almacén** es la suma con signo de
todos los movimientos. Así comprado + traspasos + ajustes - en almacén = consumido, exacto, y es una
prueba: el cuadre y el consumo se calculan por separado, y un movimiento que una regla deje fuera de
los dos, o en los dos, lo descuadra. Lo consumido por todas las obras de un almacén lo suma
`consumido`, con las reglas de `consumo`. En almacén difiere de la existencia × el costo promedio
solo por el residuo de salir a un promedio redondeado (diez decimales), que queda a la vista en vez
de esconderse.

**Lo que entró y lo que usó cada obra** (`entro_y_uso`, para Material entre obras:
`almacen.entre_obras`), por clave, en cantidad y en importe. **Entró**: lo recibido de sus pedidos
menos lo que devolvió a proveedor (`recibido_neto`), más su parte del sobrante del inventario
inicial. Lo que se quedó de lo recibido vale lo que costó: el precio medio de lo que ella recibió, y
no el promedio del almacén, con que sale lo devuelto y que mezcla los precios de las demás; el
cuadre sí lo resta a ese promedio. **Usó**: sus salidas menos sus devoluciones al almacén, más su
parte del faltante. La entrega directa, que es una entrada y una salida del mismo origen, no está en
ninguna de las dos: no pasó por la bodega. Tampoco los traspasos ni los ajustes sin partes, que no
son de ninguna obra.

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
from django.db import connection, transaction
from django.db.models import (
    Case,
    DecimalField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    When,
)
from django.db.models.functions import TruncDate

from almacen import almacenes, unidades
from almacen.cifras import exacta
from almacen.models import (
    Ajuste,
    Almacen,
    DevolucionAlAlmacen,
    Existencia,
    Movimiento,
    ObraDelAlmacen,
    ParteDeAjuste,
    Salida,
    Sentido,
    Traspaso,
)
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo

CERO = Decimal(0)
_DIEZ_DECIMALES = Decimal("1E-10")  # del costo y el promedio; las cantidades, el valor
_SIN_LOTE = object()  # centinela: el llamador no escribió `lote=`
# Cantidad × costo sin redondear.
IMPORTE = DecimalField(max_digits=52, decimal_places=20)
_CANTIDAD = DecimalField(max_digits=24, decimal_places=10)


class MovimientoRechazado(Exception):
    """El movimiento no se puede registrar: el único rechazo del almacén. Nombra el insumo y la
    causa (`str`: «descripción: causa»); el mensaje es para quien lo intentó."""

    def __init__(self, insumo, causa: str):
        super().__init__(f"{insumo.descripcion}: {causa}")
        self.insumo = insumo
        self.causa = causa


class UnidadDeTrabajo:
    """Los insumos cuya existencia una operación ya tiene bloqueada; dentro se mueven y se leen sus
    saldos. Se obtiene con `unidad_de_trabajo(insumos)`; pedirle un insumo que no cubre es un error
    de programación (`RuntimeError`): bloquearlo tarde rompería el orden."""

    def __init__(
        self,
        almacenes_de: dict[int, int],
        existencias: dict[tuple[int, str], int],
        altas: frozenset[int] = frozenset(),
    ):
        self._almacenes = almacenes_de  # {obra_pk: almacen_pk}, las obras que entraron
        self._existencias = existencias  # {(almacen_pk, clave): existencia_pk}, las bloqueadas
        self._altas = altas  # las obras (pk) donde puede dar de alta un insumo

    def _existencia_de(self, insumo) -> int | None:
        """La existencia (pk) del insumo si la unidad lo cubre: entró su obra y su clave."""
        return self._existencias.get((self._almacenes.get(insumo.obra_id), insumo.clave))

    def exigir(self, insumos, obras=(), altas_en=()) -> None:
        """Truena si alguno de `insumos` (None se ignora) o de `obras` no está en la unidad, o si
        no se abrió para dar de alta un insumo en alguna de `altas_en`; para las reglas del
        llamador que necesitan su fila bloqueada."""
        sin_pedirla = [str(obra) for obra in altas_en if obra.pk not in self._altas]
        if sin_pedirla:
            raise RuntimeError(
                f"{', '.join(sin_pedirla)}: la unidad de trabajo del almacén no se abrió para dar "
                "de alta un insumo ahí; ábrela de entrada con `altas_en`."
            )
        otras = [str(obra) for obra in obras if obra.pk not in self._almacenes]
        if otras:
            raise RuntimeError(
                f"{', '.join(otras)}: no está en la unidad de trabajo del almacén; ábrela de "
                "entrada con todas las obras que va a tocar."
            )
        fuera = [i for i in insumos if i is not None and self._existencia_de(i) is None]
        if fuera:
            nombres = ", ".join(f"{i.clave} ({i.descripcion})" for i in fuera)
            raise RuntimeError(
                f"{nombres}: no está en la unidad de trabajo del almacén; ábrela de entrada "
                "con todos los insumos que va a tocar."
            )

    def existencia(self, insumo) -> Decimal:
        """En unidad de Opus, leída con su fila ya bloqueada; un residuo de redondeo es 0
        (`existencia`)."""
        return _sin_residuo(self._saldo(insumo).cantidad)

    def costo_promedio(self, insumo) -> Decimal | None:
        return self._saldo(insumo).promedio

    def _saldo(self, insumo) -> "_Saldo":
        self.exigir([insumo])
        return _ultimo_saldo(self._existencia_de(insumo))

    def lo_que_sale(self, insumo, cantidad: unidades.Cantidad) -> Decimal:
        """Lo que `salida` sacaría con `cantidad` del insumo, en unidad de Opus (la salida en
        otra unidad, arriba), sin revisar que alcance ni moverlo: lo que guarda el documento."""
        return self.en_fila(insumo).lo_que_sale(cantidad)

    def cargado(self, partida, insumo) -> Decimal:
        """Lo cargado del insumo a la partida (`cargado`), con su existencia ya bloqueada."""
        return self.cargado_a([partida], insumo)[partida.pk]

    def cargado_a(self, partidas, insumo) -> dict[int, Decimal]:
        """Lo cargado del insumo a cada una de `partidas` (`cargado`): {partida_pk: Decimal},
        cero en las que no tienen nada, con su existencia ya bloqueada. Una consulta."""
        self.exigir([insumo])
        cargados = cargado(partidas, [insumo])
        return {p.pk: cargados.get((p.pk, insumo.pk), CERO) for p in partidas}

    def en_fila(self, insumo) -> "SalidasEnFila":
        """Para sacar el insumo varias veces seguidas (el envío a varias partidas) leyendo su
        saldo una sola vez: cada salida de la fila parte de lo que dejó la anterior."""
        saldo = self._saldo(insumo)
        return SalidasEnFila(insumo, self._existencia_de(insumo), saldo)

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
            self._existencia_de(insumo),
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
            entrada.existencia_id,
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

    def __init__(self, insumo, existencia_pk: int, saldo: "_Saldo"):
        self._insumo = insumo
        self._existencia_pk = existencia_pk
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
            self._existencia_pk,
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
def unidad_de_trabajo(insumos, obras=(), altas_en=()) -> Iterator[UnidadDeTrabajo]:
    """Abre la unidad de trabajo con todos los `insumos` que la operación va a tocar (None se
    ignora) y las `obras` que toca además de las de ellos: bloquea sus existencias de entrada, en
    una sola consulta y por pk, hasta el fin de la transacción. `altas_en`: las obras donde puede
    dar de alta un insumo; ninguna otra entra ni sale de su almacén hasta entonces, así que quien
    compara su unidad de Opus con la de las demás obras las ve a todas. Si ya hay una abierta en
    este hilo que los cubre, se une a ella sin volver a bloquear; si la abierta no los cubre, es un
    error de programación (`RuntimeError`). No está atada a la transacción: al salir deja de
    cubrirlos (los candados siguen hasta el COMMIT)."""
    insumos = [insumo for insumo in insumos if insumo is not None]
    obras, altas_en = [*obras, *altas_en], list(altas_en)
    pila = _pila()
    with transaction.atomic():
        if pila:
            pila[-1].exigir(insumos, obras, altas_en)
            yield pila[-1]
            return
        pila.append(_tomar(insumos, obras, altas_en))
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
    return _sin_residuo(_del_ultimo(insumo, "saldo") or CERO)


def existencias(obra) -> dict[int, Decimal]:
    """Lo que hay en el almacén de la obra (`existencia`), una por clave, con el insumo que la
    representa ante ella: sin las que solo tienen un resto."""
    return {pk: saldo for pk, saldo in _los_ultimos(obra, "saldo").items() if _sin_residuo(saldo)}


def costo_promedio(insumo) -> Decimal | None:
    """Costo ponderado por unidad de Opus de lo que hay del insumo; None si nunca entró nada."""
    return _del_ultimo(insumo, "promedio")


def costos_promedio(obra) -> dict[int, Decimal]:
    """El `costo_promedio` de cada clave del almacén de la obra, con las llaves de `existencias`."""
    return _los_ultimos(obra, "promedio")


def costos_promedio_de(insumos) -> dict[int, Decimal]:
    """El `costo_promedio` de cada uno de `insumos` (o sus pks) de lo que alguna vez entró."""
    # Dos veces hacia afuera: del insumo al movimiento y del movimiento a su existencia.
    su_obra, su_clave = OuterRef(OuterRef("obra")), OuterRef(OuterRef("clave"))
    promedio = _ultimo_de(su_obra, su_clave).values("promedio")
    pks = [getattr(insumo, "pk", insumo) for insumo in insumos]
    filas = Insumo.objects.filter(pk__in=pks).annotate(promedio=Subquery(promedio[:1]))
    pares = filas.order_by().values_list("pk", "promedio")
    return {pk: promedio for pk, promedio in pares if promedio is not None}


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


def recibido_neto(obra, *, claves=None, al=None, hasta=None) -> dict[tuple[str, int], Decimal]:
    """Lo recibido en el almacén de la obra por cada una de las que surte, por (clave, obra pk) y en
    unidad de Opus: sus recepciones menos lo devuelto a proveedor. Sin los traspasos ni los ajustes,
    que no son de ninguna, ni las entregas directas al frente: la entrada cuyo mismo origen la sacó
    a una partida. Con `claves`, solo ellas. `al`: fecha local inclusiva; `hasta`: el instante, o la
    expresión que lo dice en cada movimiento. Solo los pares con movimientos. Una consulta."""
    recibidos = _recibidos(_registrados(obra, al=al))
    if claves is not None:
        recibidos = recibidos.filter(existencia__clave__in=claves)
    if hasta is not None:
        recibidos = recibidos.filter(registrado_en__lte=hasta)
    neto = Sum(_neto(F("cantidad"), _CANTIDAD, resta=Sentido.SALIDA))
    filas = recibidos.order_by().values("existencia__clave", "obra").annotate(total=neto)
    return {(fila["existencia__clave"], fila["obra"]): fila["total"] for fila in filas}


def consumo(obra, *, al=None) -> dict[tuple[int | None, int | None], Decimal]:
    """La parte del consumo de la obra que pasa por el libro, por imputación (partida, lote):
    el importe (cantidad × costo con que salió: el promedio, o el del pedido en una entrega
    directa; sin IVA) de las salidas con partida menos el de las entradas con partida
    (devoluciones al almacén); en `(None, None)`, su parte del faltante del inventario inicial, la
    que se fijó al autorizarlo. Los traspasos enviados y los ajustes en menos no son consumo; las
    compras previas no pasan por el libro y las suma quien reporta. `al` es una fecha local
    inclusiva sobre `registrado_en`. Solo las imputaciones con movimientos, aunque sumen cero. Una
    consulta."""
    filas = (
        _del_consumo(obra, al=al)
        .order_by()
        .values("partida", "lote")
        .annotate(total=Sum("consumido"))
    )
    return {(fila["partida"], fila["lote"]): fila["total"] for fila in filas}


@dataclass(frozen=True)
class ConsumoPorDia:
    """`con_partida`: el consumo con partida de cada día local de registro con movimientos con
    partida, aunque sumen cero; `faltante_inicial`: su parte del faltante del inventario inicial,
    sin días."""

    con_partida: dict[datetime.date, Decimal]
    faltante_inicial: Decimal


def consumo_por_dia(obra, *, al: datetime.date) -> ConsumoPorDia:
    """El `consumo` de la obra hasta `al` inclusive, con partida por día local de registro (sin
    separar imputaciones) y el faltante del inventario inicial aparte: la vista por semana del
    reporte de costo lo reparte en sus semanas. Una consulta."""
    con_partida = _con_partida(obra)
    filas = (
        _del_consumo(obra, al=al)
        .annotate(dia=TruncDate("registrado_en"))
        .order_by()
        .values("dia")
        .annotate(
            con_partida=Sum("consumido", filter=con_partida),
            faltante=Sum("consumido", filter=~con_partida),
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


def consumido(obras, *, al: datetime.date) -> dict[int, Decimal]:
    """Lo consumido por cada una de `obras` hasta `al` inclusive: lo que suman todas las
    imputaciones de su `consumo`, también su parte del faltante del inventario inicial. Todas las
    obras están, aunque sea en cero. Dos consultas, con pocas obras o con muchas."""
    con_partida = _hasta(Movimiento.objects.filter(obra__in=obras, partida__isnull=False), al)
    neto = Sum(_neto(F("cantidad") * F("costo_unitario"), IMPORTE, resta=Sentido.ENTRADA))
    faltantes = _partes(obras, al=al).filter(ajuste__en_mas=False)
    totales = {getattr(obra, "pk", obra): CERO for obra in obras}
    for filas in (
        con_partida.order_by().values("obra").annotate(total=neto),
        faltantes.values("obra").annotate(total=Sum("importe")),
    ):
        for fila in filas:
            totales[fila["obra"]] += fila["total"]
    return totales


@dataclass(frozen=True)
class EntroYUso:
    """Lo que entró por una obra a la bodega y lo que usó de ella, de una clave: en unidad de Opus y
    en importe, sin IVA."""

    entro: Decimal = CERO
    importe_de_lo_que_entro: Decimal = CERO
    uso: Decimal = CERO
    importe_de_lo_que_uso: Decimal = CERO

    def __add__(self, otro: "EntroYUso") -> "EntroYUso":
        return EntroYUso(
            self.entro + otro.entro,
            self.importe_de_lo_que_entro + otro.importe_de_lo_que_entro,
            self.uso + otro.uso,
            self.importe_de_lo_que_uso + otro.importe_de_lo_que_uso,
        )


def entro_y_uso(obras, *, al: datetime.date) -> dict[tuple[str, int], EntroYUso]:
    """De cada clave, lo que entró por cada una de `obras` y lo que usó («Lo que entró y lo que usó
    cada obra», arriba), hasta `al` inclusive, por (clave, obra pk). Solo los pares con algo que
    contar, aunque sume cero. Tres consultas, con pocos insumos y obras o con muchos."""
    importe = F("cantidad") * F("costo_unitario")
    entrada, salida = Q(sentido=Sentido.ENTRADA), Q(sentido=Sentido.SALIDA)
    suyos = _hasta(Movimiento.objects.filter(obra__in=obras), al)
    tipo = ContentType.objects.get_for_model
    usados = suyos.filter(origen_tipo__in=[tipo(Salida), tipo(DevolucionAlAlmacen)])
    recibidos = (
        _recibidos(suyos)
        .order_by()
        .values_list("existencia__clave", "obra")
        .annotate(
            recibido=Sum("cantidad", filter=entrada),
            costo=Sum(importe, filter=entrada, output_field=IMPORTE),
            devuelto=Sum("cantidad", filter=salida, default=CERO),
        )
    )
    partes = (
        _partes(obras, al=al)
        .values_list("ajuste__en_mas", "ajuste__insumo__clave", "obra")
        .annotate(Sum("cantidad"), Sum("importe"))
    )
    # Solo se devuelve a proveedor lo que antes se recibió: `recibido` nunca es cero.
    entraron = [
        (clave, obra, recibido - devuelto, costo * ((recibido - devuelto) / recibido))
        for clave, obra, recibido, costo, devuelto in recibidos
    ]
    usaron = [
        *usados.order_by()
        .values_list("existencia__clave", "obra")
        .annotate(
            de_cantidad=Sum(_neto(F("cantidad"), _CANTIDAD, resta=Sentido.ENTRADA)),
            de_importe=Sum(_neto(importe, IMPORTE, resta=Sentido.ENTRADA)),
        )
    ]
    for en_mas, *de_la_obra in partes:
        (entraron if en_mas else usaron).append(de_la_obra)
    todo: dict[tuple[str, int], EntroYUso] = {}
    for clave, obra, cantidad, importe in entraron:
        todo[clave, obra] = todo.get((clave, obra), EntroYUso()) + EntroYUso(cantidad, importe)
    for clave, obra, cantidad, importe in usaron:
        todo[clave, obra] = todo.get((clave, obra), EntroYUso()) + EntroYUso(
            uso=cantidad, importe_de_lo_que_uso=importe
        )
    return todo


def _del_consumo(obra, *, al) -> QuerySet[Movimiento]:
    """Los movimientos del consumo de la obra, cada uno con lo que es de ella (`consumido`): con
    partida, su importe, que la salida suma y la entrada (la devolución al almacén) resta; del
    faltante del inventario inicial, el de su parte."""
    con_partida = _con_partida(obra)
    importe = F("cantidad") * F("costo_unitario")
    su_parte = ParteDeAjuste.objects.filter(obra=obra, ajuste=OuterRef("origen_id")).order_by()
    return (
        _registrados(obra, al=al)
        .filter(con_partida | _faltante_repartido(obra=obra))
        .annotate(
            consumido=Case(
                When(con_partida & Q(sentido=Sentido.ENTRADA), then=-importe),
                When(con_partida, then=importe),
                default=Subquery(su_parte.values("importe")[:1]),
                output_field=IMPORTE,
            )
        )
    )


@dataclass(frozen=True)
class Cuadre:
    """Las cifras del almacén de una obra a una fecha, sin IVA (ver «Cuadre» arriba): con lo
    consumido a la misma fecha, comprado + traspasos + ajustes - en almacén = consumido."""

    comprado: Decimal
    traspasos: Decimal
    ajustes: Decimal
    en_almacen: Decimal


def cuadre(obra, al: datetime.date) -> Cuadre:
    """Las cifras del cuadre del almacén de la obra, con los movimientos de todas las que surte
    registrados hasta `al` inclusive; lo consumido es la suma de `consumo(obra, al=al)` de esas
    obras (`consumido`), que no se lee aquí. Una consulta."""
    tipo = ContentType.objects.get_for_model
    traspaso, ajuste = tipo(Traspaso), tipo(Ajuste)
    propios = [traspaso, ajuste, tipo(Salida), tipo(DevolucionAlAlmacen)]
    con_signo = _neto(F("cantidad") * F("costo_unitario"), IMPORTE, resta=Sentido.SALIDA)
    sin_imputacion = Q(partida__isnull=True)
    cifras = _registrados(obra, al=al).aggregate(
        comprado=Sum(con_signo, filter=sin_imputacion & ~Q(origen_tipo__in=propios)),
        traspasos=Sum(con_signo, filter=sin_imputacion & Q(origen_tipo=traspaso)),
        ajustes=Sum(
            con_signo,
            filter=sin_imputacion & Q(origen_tipo=ajuste) & ~_faltante_repartido(),
        ),
        en_almacen=Sum(con_signo),
    )
    return Cuadre(**{cifra: total or CERO for cifra, total in cifras.items()})


def _registrados(obra, *, al=None) -> QuerySet[Movimiento]:
    """Los movimientos del almacén de la obra registrados hasta `al`, fecha local inclusiva."""
    return _hasta(_del_almacen(obra), al)


def _hasta(movimientos: QuerySet[Movimiento], al) -> QuerySet[Movimiento]:
    """De `movimientos`, los registrados hasta `al`, fecha local inclusiva; todos si es None."""
    return movimientos if al is None else movimientos.filter(registrado_en__date__lte=al)


def _del_almacen(obra) -> QuerySet[Movimiento]:
    """Los movimientos del almacén que surte a la obra: los suyos, los de las demás y los que no son
    de ninguna."""
    return Movimiento.objects.filter(existencia__almacen__ligas__obra=obra)


def _neto(valor, campo: DecimalField, *, resta: str) -> Case:
    """`valor` de cada movimiento, con signo: el de los de sentido `resta` se resta."""
    return Case(When(sentido=resta, then=-valor), default=valor, output_field=campo)


def _recibidos(movimientos: QuerySet[Movimiento]) -> QuerySet[Movimiento]:
    """De `movimientos`, los de lo recibido de un proveedor en el almacén y lo que se le devolvió:
    los que son de una obra y no llevan partida, sin la entrada de una entrega directa al frente
    (la que su mismo origen sacó a una partida)."""
    salio_a_la_partida = Movimiento.objects.filter(
        origen_tipo=OuterRef("origen_tipo"),
        origen_id=OuterRef("origen_id"),
        existencia=OuterRef("existencia"),
        sentido=Sentido.SALIDA,
        partida__isnull=False,
    )
    return movimientos.filter(~Exists(salio_a_la_partida), obra__isnull=False, partida__isnull=True)


def _partes(obras, *, al) -> QuerySet[ParteDeAjuste]:
    """Las partes de `obras` en el inventario inicial, de los ajustes que entraron al libro hasta
    `al`, fecha local inclusiva."""
    movimiento = _hasta(Movimiento.objects.all(), al).filter(
        origen_tipo=ContentType.objects.get_for_model(Ajuste), origen_id=OuterRef("ajuste")
    )
    return ParteDeAjuste.objects.filter(Exists(movimiento), obra__in=obras).order_by()


def _con_partida(obra) -> Q:
    """Los movimientos de la obra cargados a una partida."""
    return Q(obra=obra, partida__isnull=False)


def _faltante_repartido(**de) -> Q:
    """El faltante del inventario inicial que es consumo previo de las obras, y no ajuste: las
    salidas de los ajustes con partes; con `obra=`, solo aquellos en los que ella tiene una."""
    return Q(
        partida__isnull=True,
        sentido=Sentido.SALIDA,
        origen_tipo=ContentType.objects.get_for_model(Ajuste),
        origen_id__in=ParteDeAjuste.objects.filter(**de).order_by().values("ajuste"),
    )


def _sin_residuo(saldo: Decimal) -> Decimal:
    """La existencia que es un saldo: 0 si es residuo de redondeo."""
    return CERO if unidades.es_residuo(saldo) else saldo


def _ultimo_de(obra, clave) -> QuerySet[Movimiento]:
    """Los movimientos de una clave en el almacén de una obra, el último primero. La existencia va
    en una subconsulta para que se lean por su índice, del último hacia atrás."""
    suya = Existencia.objects.filter(almacen__ligas__obra=obra, clave=clave).order_by()
    return Movimiento.objects.filter(existencia=Subquery(suya.values("pk")[:1])).order_by("-pk")


def _del_ultimo(insumo, campo: str) -> Decimal | None:
    """Cómo dejó `campo` (saldo, promedio) el último movimiento de la existencia del insumo; None
    si no tiene ninguno."""
    return _ultimo_de(insumo.obra_id, insumo.clave).values_list(campo, flat=True).first()


def _los_ultimos(obra, campo: str) -> dict[int, Decimal | None]:
    """Cómo dejó `campo` el último movimiento de cada existencia del almacén de la obra, con el
    insumo que representa a su clave ante ella. Una consulta, que parte de las existencias y busca
    el último de cada una por su índice: no recorre la historia."""
    ultimo = Movimiento.objects.filter(existencia=OuterRef("pk")).order_by("-pk")
    existencias = (
        Existencia.objects.filter(almacen__ligas__obra=obra)
        .annotate(del_ultimo=Subquery(ultimo.values("insumo")[:1]))
        .annotate(
            como_quedo=Subquery(ultimo.values(campo)[:1]),
            ante_la_obra=almacenes.representante(obra, "clave", "del_ultimo"),
        )
        .order_by()
    )
    filas = existencias.values_list("ante_la_obra", "del_ultimo", "como_quedo")
    return {pk: valor for pk, del_ultimo, valor in filas if del_ultimo is not None}


@dataclass
class _Saldo:
    """Lo que hay de una existencia y lo que vale tras un movimiento."""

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


# Los candados de la unidad, en una sola consulta y en el orden del ADR 0010. Cada `WITH` se
# completa antes de que el siguiente bloquee (contar las ligas obliga a tomarlas todas): primero las
# ligas de las obras, compartidas; luego las existencias pedidas, por pk; al final, por pk, los
# insumos que la unidad va a cubrir (esas claves en todas las obras que entraron). Si falta alguna
# existencia, o el almacén de una obra, no bloquea existencias ni insumos ni devuelve nada; las
# ligas sí quedan compartidas. Lo que devuelve salió de `tomadas`: está bloqueado.
#
# Si otro estaba cambiando la liga de una obra (`almacenes.conectar`), espera y lee la nueva, pero
# lo demás lo ve como estaba al empezar: el almacén nuevo, o su existencia, puede no verse. Entonces
# tampoco devuelve nada, y se vuelve a pedir ya con la liga quieta (`_tomar`).
#
# `_CANDADOS_CON_ALTAS`, además, entre las ligas y las existencias comparte los almacenes de las
# obras donde se dará de alta un insumo.
_MOLDE = f"""
WITH ligas AS MATERIALIZED (
    SELECT obra_id, almacen_id FROM "{ObraDelAlmacen._meta.db_table}"
    WHERE obra_id = ANY(%(obras)s) ORDER BY obra_id FOR SHARE
)<almacenes>, pedidas AS MATERIALIZED (
    SELECT e.id
    FROM unnest(%(de)s::bigint[], %(claves)s::text[]) AS p (obra_id, clave)
    LEFT JOIN ligas l ON l.obra_id = p.obra_id
    LEFT JOIN "{Existencia._meta.db_table}" e
        ON e.almacen_id = l.almacen_id AND e.clave = p.clave
    WHERE (SELECT count(*) FROM ligas) = cardinality(%(obras)s)<todos>
), tomadas AS MATERIALIZED (
    SELECT id, almacen_id, clave FROM "{Existencia._meta.db_table}"
    WHERE id IN (SELECT id FROM pedidas)
        AND NOT EXISTS (SELECT 1 FROM pedidas WHERE id IS NULL)
    ORDER BY id FOR NO KEY UPDATE
)
SELECT l.obra_id, t.almacen_id, t.clave, t.id
FROM tomadas t
JOIN ligas l ON l.almacen_id = t.almacen_id
JOIN "{Insumo._meta.db_table}" i ON i.obra_id = l.obra_id AND i.clave = t.clave
ORDER BY i.id FOR SHARE OF i
"""
_CANDADOS = _MOLDE.replace("<almacenes>", "").replace("<todos>", "")
_CANDADOS_CON_ALTAS = _MOLDE.replace(
    "<almacenes>",
    f""", almacenes AS MATERIALIZED (
    SELECT id FROM "{Almacen._meta.db_table}"
    WHERE id IN (SELECT almacen_id FROM ligas WHERE obra_id = ANY(%(altas)s))
    ORDER BY id FOR SHARE
)""",
).replace(
    "<todos>",
    """
        AND (SELECT count(*) FROM almacenes)
            = (SELECT count(DISTINCT almacen_id) FROM ligas WHERE obra_id = ANY(%(altas)s))""",
)


def preparar_existencias(insumos) -> None:
    """Crea las existencias que falten de `insumos`, todas en una consulta. La unidad de trabajo lo
    hace sola; quien va a abrir una por insumo (la captura del conteo) lo pide antes, para que
    ninguna tenga que crear la suya. En una transacción: las ligas siguen compartidas al crearlas, y
    nadie borra el almacén de una obra que se conecta a otro (`almacenes.conectar`)."""
    if insumos:
        with transaction.atomic():
            _crear_las_que_falten({(i.obra_id, i.clave) for i in insumos}, set())


def apartar_claves(almacen: Almacen, claves) -> None:
    """Crea en `almacen` las existencias que falten de `claves`, sin moverlas ni bloquearlas: quien
    aparta a la vez la misma clave espera, por clave, a que el primero confirme. Lo pide quien va a
    dar de alta un insumo que ninguna obra del almacén tiene: sin esto, dos que eligen obras
    distintas la darían de alta en las dos sin verse, quizá en otra unidad."""
    Existencia.objects.bulk_create(
        [Existencia(almacen=almacen, clave=clave) for clave in sorted(claves)],
        ignore_conflicts=True,
    )


def bloquear_para_publicar(obra, unidades: dict[str, str]) -> None:
    """Lo que toma quien publica en `obra`, con su presupuesto ya tomado y antes de comparar claves:
    su almacén (`almacenes.bloquear_para_publicar`) y, por pk, sus insumos que pasarían a otra
    unidad de Opus con `unidades` (las del archivo, por clave). Así espera a quien ya los está
    moviendo, que los comparte, y al comparar ve su movimiento aunque sea el primero de la clave;
    y quien los quiera mover espera a la publicación."""
    almacenes.bloquear_para_publicar(obra)
    suyos = Insumo.objects.filter(obra=obra, clave__in=unidades)
    cambian = [i.pk for i in suyos if not unidad_de_opus.misma(i.unidad, unidades[i.clave])]
    if cambian:
        tomados = Insumo.objects.select_for_update(no_key=True, of=("self",))
        list(tomados.filter(pk__in=cambian).order_by("pk"))


def _tomar(insumos, obras, altas_en=()) -> UnidadDeTrabajo:
    """La unidad con los candados de `insumos` y `obras` ya tomados (`_CANDADOS`). Si falta alguna
    existencia, la crea sin tener bloqueada ninguna y los vuelve a pedir; también si una obra cambió
    de almacén mientras esperaba. A la segunda ya no puede pasar: tiene las ligas compartidas."""
    pares = {(insumo.obra_id, insumo.clave) for insumo in insumos}
    otras = {obra.pk for obra in obras} - {obra for obra, _ in pares}
    altas = frozenset(obra.pk for obra in altas_en)
    unidad = _bloquear(pares, otras, altas)
    if unidad is None:
        _crear_las_que_falten(pares, otras, altas)
        unidad = _bloquear(pares, otras, altas)
    if unidad is None:
        raise RuntimeError(
            f"No se pudo abrir la unidad de trabajo del almacén: {sorted(pares)}, {sorted(otras)}."
        )
    return unidad


def _bloquear(
    pares: set[tuple[int, str]], otras: set[int], altas: frozenset[int]
) -> UnidadDeTrabajo | None:
    """Toma las existencias de `pares` (obra, clave) y comparte sus insumos, también los de esas
    claves en las `otras` obras, y los almacenes de `altas` (ya entre esas obras). None, sin
    bloquear ninguna existencia, si alguna no existe todavía.

    FOR NO KEY UPDATE en la existencia: forma en fila a quien la mueve o la ajusta sin detener a
    quien solo inserta algo que la referencia. FOR SHARE en el insumo: nadie le cambia la unidad de
    Opus mientras se mueve, y quien ya se la está cambiando (publicar) termina primero. En SQL
    directo: Django no trae FOR SHARE, y así abrir la unidad cuesta una consulta."""
    obras = {obra for obra, _ in pares} | otras
    almacenes_de, existencias = {}, {}
    if pares:
        de, claves = zip(*sorted(pares), strict=True)
        with connection.cursor() as cursor:
            cursor.execute(
                _CANDADOS_CON_ALTAS if altas else _CANDADOS,
                {
                    "obras": sorted(obras),
                    "altas": sorted(altas),
                    "de": list(de),
                    "claves": list(claves),
                },
            )
            for obra, almacen, clave, pk in cursor.fetchall():
                almacenes_de[obra] = almacen
                existencias[almacen, clave] = pk
        if any((almacenes_de.get(obra), clave) not in existencias for obra, clave in pares):
            return None
    if sin_insumo := obras - almacenes_de.keys():  # solo una de `otras`: ninguna de esas claves
        almacenes_de |= almacenes.compartir(sin_insumo)
    if not obras <= almacenes_de.keys():
        return None
    if altas and not pares:
        almacenes.fijar(altas)
    return UnidadDeTrabajo(almacenes_de, existencias, altas)


def _crear_las_que_falten(
    pares: set[tuple[int, str]], otras: set[int], altas: frozenset[int] = frozenset()
) -> None:
    """Las existencias de `pares` (obra, clave) que no hay, por almacén y clave: quien crea la misma
    a la vez espera aquí, cuando todavía no tiene bloqueada ninguna, y el orden fijo evita que dos
    se crucen. A la obra que se quedó sin almacén le da el suyo (`almacenes.asegurar`). Los
    almacenes, antes, y a la vez los de `altas` (`almacenes.pedir`)."""
    almacenes_de = almacenes.asegurar({obra for obra, _ in pares} | otras)
    los_que_toca = {obra for obra, _ in pares} | altas
    almacenes.pedir({almacenes_de[obra] for obra in los_que_toca}, para_dar_de_alta=bool(altas))
    Existencia.objects.bulk_create(
        [
            Existencia(almacen_id=almacen, clave=clave)
            for almacen, clave in sorted({(almacenes_de[obra], clave) for obra, clave in pares})
        ],
        ignore_conflicts=True,
    )


def _pila() -> list[UnidadDeTrabajo]:
    if not hasattr(_abiertas, "pila"):
        _abiertas.pila = []
    return _abiertas.pila


def _ultimo_saldo(existencia_pk: int) -> _Saldo:
    """Cómo dejó a la existencia su último movimiento; la unidad de trabajo ya la tiene
    bloqueada."""
    ultimo = (
        Movimiento.objects.filter(existencia=existencia_pk)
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
    insumo,
    existencia_pk,
    sentido,
    cantidad,
    costo_unitario,
    *,
    partida,
    lote,
    origen,
    quien,
    saldo=None,
) -> Movimiento:
    """Registra el movimiento con cómo deja la existencia (ya bloqueada por la unidad de trabajo);
    `saldo`, si quien llama ya lo leyó. El de un traspaso o un ajuste es del almacén; los demás, de
    la obra del insumo."""
    saldo = saldo or _ultimo_saldo(existencia_pk)
    saldo.mover(sentido, cantidad, costo_unitario)
    return Movimiento.objects.create(
        existencia_id=existencia_pk,
        obra_id=None if isinstance(origen, Traspaso | Ajuste) else insumo.obra_id,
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
