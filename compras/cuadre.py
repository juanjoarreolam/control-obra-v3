"""El cuadre de un pedido: sus cuatro cifras, en dinero con IVA, lado a lado, y las diferencias
que valen la pena.

    de(pedido) -> Cuadre
    de_varios(pedidos) -> {pedido_pk: Cuadre}    # en un número fijo de consultas, sean cuantos
                                                 # sean (el cuadre de los pedidos de la obra)
    como_quedaria(pedido, mas=(), menos=()) -> ComoQuedaria  # lo facturado y la falta por
                                                 # facturar con un conjunto supuesto de ligadas,
                                                 # y los egresos que cambian (ligar facturas)
    como_quedarian(supuestos) -> {Supuesto: ComoQuedaria}  # lo mismo para varios supuestos y
                                                 # pedidos, en un número fijo de consultas
    que_cuentan(pedidos) -> {pedido_pk: [Comprobante]}  # sus facturas que cuentan y sus egresos
                                                 # que restan, cada egreso con `acredita` (lo
                                                 # por pagar, `compras.por_pagar`)
    ligadas_y_que_cuentan(pedidos) -> {pedido_pk: ([Comprobante], [Comprobante])}  # todas sus
                                                 # ligadas, cuenten o no, y lo de `que_cuentan`
    renglones_de(pedidos) -> QuerySet[RenglonDeTransferencia]  # sus pagos: sin factura, los que
                                                 # nombran a sus facturas ligadas y los de una
                                                 # que ya no cuenta, sin liga, si él fue el último
    renglones_sin_pedido(pedidos) -> QuerySet[RenglonDeTransferencia]  # los que nombran una
                                                 # factura que estuvo ligada a uno de ellos y hoy
                                                 # no son de ningún pedido
    de_su_pedido_en_la_base(campo) -> Case       # un campo del pedido de cada renglón, para
                                                 # anotarlo o filtrar
    renglones_en_la_base() -> [QuerySet[RenglonDeTransferencia]]  # los de cada pedido de una
                                                 # consulta de `Pedido`, en subconsultas que no
                                                 # se repiten entre sí, para sumarlos
    con_pagos() -> Q                             # los pedidos que tienen alguno, para filtrar
    pagos_de_varios(pedidos, al=None) -> {pedido_pk: Pagado}  # los que tienen pagos, en una
                                                 # consulta: sin factura y por factura
    pagado_de_varios(pedidos, al=None) -> {pedido_pk: Decimal}  # su total
    pagado_a_las_facturas(facturas) -> {factura_pk: Decimal}  # lo de los renglones que nombran
                                                 # a cada una, ligada o por ligar: el aviso de
                                                 # desligar
    con_sus_pagos(facturas) -> [Comprobante]     # cada una con `pagos_que_la_nombran` y el
                                                 # pedido en que cuentan, `sus_pagos_cuentan_en`
                                                 # (la bandeja: una sin liga que ya tiene pagos)
    ligadas(pedido) -> [Comprobante]             # sus facturas, sin cifras, cada una con
                                                 # `sustituida`
    de_los_que_depende(pedido) -> [Comprobante]  # los comprobantes de los que dependen sus
                                                 # cifras, sin calcularlas (su «Revisar estatus
                                                 # en el SAT»), con las que se le desligaron con
                                                 # pagos
    depende_de_alguno(pedido, su_cuadre) -> bool  # si esa lista trae algo, sin leerla (si el
                                                 # bloque lleva el botón)
    facturado(pedidos) -> {pedido_pk: Decimal}   # `Cuadre.facturado` de varios, en un número
                                                 # fijo de consultas (los pedidos propuestos de
                                                 # una factura)
    faltas_por_facturar(pedidos) -> {pedido_pk: Decimal}  # `Cuadre.falta_por_facturar` de
                                                 # varios, sin lo recibido ni lo pagado, en un
                                                 # número fijo de consultas (la pestaña «Pedidos
                                                 # por facturar» de la bandeja)
    de_su_pedido(egresos) -> {egreso_pk: DeSuPedido}  # los que son de un pedido, con por qué
                                                 # no restan, como en su bloque (la pestaña de
                                                 # egresos de la bandeja de facturas)
    con_sustituta(facturas) -> [Comprobante]     # ligadas o no, cada una con `sustituida_por`
                                                 # (la bandeja y ligar)
    sustituida(de="") -> ExpressionWrapper       # si otra la sustituye, para filtrar o anotar; con
                                                 # `de`, a través de una relación (`"factura__"`)
    ya_no_cuenta(factura) -> bool                # cancelada, no encontrada en el SAT o sustituida:
                                                 # ni cuenta ni se liga
    ya_no_cuentan(de="") -> Q                    # lo mismo, para filtrar (la cuenta del menú); con
                                                 # `de`, como en `sustituida`
    cadena(factura) -> [Comprobante]             # las otras de su cadena de sustituciones, en
                                                 # los dos sentidos (revisar su estatus)
    cadenas(facturas) -> [Comprobante]           # las de varias, juntas, en un número fijo de
                                                 # consultas por eslabón (revisar las marcadas)
    como_queda(falta) -> Queda                   # igual, falta o rebasa, con un peso hacia los
                                                 # dos lados

| Cifra     | Cómo sale                                                                         |
|-----------|-----------------------------------------------------------------------------------|
| Pedido    | Su total con IVA y el ajuste de IVA que le toca, de lo que sigue pedido           |
|           | (`Pedido.total`)                                                                  |
| Recibido  | Por renglón: (recibido - devuelto al proveedor) × precio, al centavo, más su IVA  |
|           | al centavo; cuenta la bolsa, lo directo al frente y lo que llegó de más. Más el   |
|           | ajuste de IVA en proporción al IVA calculado de eso, sin tope: lo que llegó de    |
|           | más lleva más que el ajuste completo, y un pedido recibido completo cuadra contra |
|           | lo pedido (`Pedido.con_iva_de`)                                                   |
| Facturado | Lo que consumen sus facturas que cuentan (su importe con IVA o, si es más, su     |
|           | total más lo retenido: `Comprobante.consume_del_pedido`), menos lo mismo de sus   |
|           | egresos que restan                                                                |
| Pagado    | La suma de sus pagos                                                              |

Qué cuenta lo decide solo `_que_cuentan`: una factura ligada, en pesos, que sigue contando
(`ya_no_cuenta`: el SAT no la reporta cancelada ni dice que no la encuentra, y ninguna otra
factura que cuente en el SAT la sustituye: la relaciona con `SUSTITUCION`, es de su mismo emisor
y de su misma empresa, y está ligada o ella no lo está, aunque el SAT aún la reporte vigente; una
ligada sigue contando mientras la que dice sustituirla sigue por ligar, y lo que dice sustituir
una de otro emisor o de otra empresa no se toma en cuenta; la misma regla dice si una por ligar
aún se liga); y un egreso cuyas facturas acreditadas (`_que_acredita`), con cualquier tipo de
relación, están todas ligadas a un mismo pedido (su `resta_de`) y que no tiene motivo para no
restar de él (`_por_que_no_resta`, que es también lo que el bloque «Cuadre» dice de cada uno:
`Cuadre.egresos_y_por_que_no_restan`). Un egreso solo acredita y solo sustituye lo de su mismo
emisor y su misma empresa.
Un egreso que sustituye a otro egreso (lo relaciona con `SUSTITUCION`) acredita lo que acreditaba
aquel: las facturas que relaciona, sin contar al que sustituye, esté subido o no, o, si solo
relaciona a ese, las que acreditaba aquel, si ya se subió, y así por la cadena; y el sustituido deja
de restar aunque el SAT aún lo reporte vigente y aunque el que lo sustituye no reste (en dólares,
por ejemplo), mientras alguno de los que van después de él en la cadena (el que lo sustituye, el que
sustituye a ese, y así) no esté cancelado: si el SAT los cancela a todos, vuelve a restar. Lo que el
SAT no encuentra («No Encontrado») tampoco cuenta, no resta ni sustituye, hasta que el SAT lo
reconozca. Una sin consultar en el SAT cuenta como vigente: si el SAT no contesta, los pagos no se
frenan. Un egreso que relaciona una factura sin ligar, sin subir o de otro pedido no resta de
ninguno: solo se muestra en la bandeja.
Ni lo sustituido ni lo que resta se guarda: sale de los CFDI relacionados al leer, sin importar en
qué orden se subieron.

La falta por facturar es el pedido menos lo facturado, que ya resta los egresos; puede ser
negativa, si lo facturado rebasa (no es lo por facturar de `compras.por_pagar`). Cómo queda
(`como_queda`) tiene un peso de tolerancia hacia los dos lados, con los bordes: hasta `UN_PESO`
es «igual»; por encima, falta; por debajo, rebasa. Es la única regla de ese peso: la dicen, de la
falta por facturar, el botón de ligar, la suma de lo marcado, el mensaje después de ligar, la
tabla «Pedidos a {proveedor}» y la pestaña «Pedidos por facturar» de la bandeja; y, de lo recibido
contra lo facturado (`ContraLoRecibido`), el encabezado del pedido elegido en esa pestaña y la
suma de lo marcado.

Cómo quedaría el pedido (`como_quedaria`) aplica la misma regla a un conjunto supuesto de
ligadas, las de hoy más unas facturas o menos alguna, sin escribir nada: un egreso restaría
cuando todas las facturas que acredita estarían ligadas a ese pedido y no tiene motivo para no
restar. Dice lo facturado que resultaría, la falta por facturar, los egresos que empezarían o
dejarían de restar, los que no empezarían por un motivo del cuadre y, de los que acreditan una de
las facturas de más, los que no empezarían porque les faltan facturas que podrían ligarse a ese
pedido, con cuáles. El cuadre, lo por pagar y los pagos siguen saliendo de las ligadas de la base.

Contra el pedido y lo recibido va lo que consume cada factura (su importe con IVA, o su total más
lo retenido si es más, que trae también sus impuestos locales) y, con la misma regla, lo que resta
cada egreso: el que acredita completa una factura deja lo facturado como estaba antes de ella.
Contra los pagos, el total de sus CFDI, que ya resta lo retenido. Marca tres
diferencias, cada una en un solo sentido y con su monto: lo facturado sobre el pedido, lo
facturado sobre lo recibido y lo pagado sobre lo facturado; hasta `UN_PESO` no se marca. Un
pedido sin facturas que cuenten está «sin factura» y no marca nada. Una factura o un egreso en
otra moneda, o cancelados, se listan, pero no entran a las sumas ni se comparan.

Se calcula al leer; no se guarda. Solo informa: no bloquea nada, no avisa ni crea pendientes.
Quién lo ve lo decide la vista: quien ve costos en la obra del pedido.
"""

import datetime
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import models
from django.db.models import (
    Case,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    QuerySet,
    Sum,
    When,
    prefetch_related_objects,
)

from cfdi import estatus
from compras import recepciones
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    Pedido,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    TipoDeComprobante,
)

CERO = Decimal(0)

# Hasta un peso, dos cifras se dan por iguales: no se marca la diferencia.
UN_PESO = Decimal("1.00")

# Solo las facturas en pesos entran a las sumas.
PESOS = "MXN"

# Los estados del SAT con los que un comprobante no cuenta (`Comprobante.no_cuenta_en_el_sat`).
NO_CUENTAN_EN_EL_SAT = (estatus.CANCELADO, estatus.NO_ENCONTRADO)

# El tipo de relación de un comprobante que sustituye a otro: una factura sustituida deja de
# contar; un egreso sustituido, de restar.
SUSTITUCION = "04"


class TipoDeDiferencia(models.TextChoices):
    """Lo que el cuadre marca, cada una en un solo sentido."""

    FACTURADO_SOBRE_PEDIDO = "facturado_sobre_pedido", "Facturado mayor que el pedido"
    FACTURADO_SOBRE_RECIBIDO = "facturado_sobre_recibido", "Facturado mayor que lo recibido"
    PAGADO_SOBRE_FACTURADO = "pagado_sobre_facturado", "Pagado mayor que lo facturado"


class NoResta(models.TextChoices):
    """Por qué un egreso de un pedido no resta de lo facturado (`_por_que_no_resta`): uno solo,
    el primero en este orden."""

    CANCELADO = "cancelado", "no resta: está cancelado"
    NO_ENCONTRADO = "no_encontrado", "no resta: el SAT no lo encuentra"
    SUSTITUIDO = "sustituido", "no resta: lo sustituye otro egreso"
    OTRA_MONEDA = "otra_moneda", "no resta: no es en pesos"
    NINGUNA_CUENTA = "ninguna_cuenta", "no resta: acredita facturas que ya no cuentan"


class Queda(models.TextChoices):
    """Cómo queda lo que falta, con un peso de tolerancia hacia los dos lados (`como_queda`)."""

    IGUAL = "igual", "Igual"  # a lo más `UN_PESO` hacia un lado o el otro, con los bordes
    FALTA = "falta", "Falta"  # aún falta más de un peso
    REBASA = "rebasa", "Rebasa"  # lo que lo cubre lo rebasa por más de un peso


def como_queda(falta: Decimal) -> Queda:
    """Cómo queda `falta` (lo que se espera menos lo que lo cubre: la falta por facturar, o lo
    recibido menos lo facturado; negativa, si lo rebasa): igual a lo más `UN_PESO` hacia un lado
    o el otro, incluidos los dos bordes; fuera, falta o rebasa."""
    if abs(falta) <= UN_PESO:
        return Queda.IGUAL
    return Queda.FALTA if falta > 0 else Queda.REBASA


@dataclass(frozen=True)
class DeSuPedido:
    """De un egreso que es de un pedido: ese pedido y por qué no resta de él, como lo dice su
    bloque «Cuadre» (None: resta)."""

    pedido: Pedido
    no_resta: NoResta | None


@dataclass(frozen=True)
class Diferencia:
    tipo: TipoDeDiferencia
    monto: Decimal  # en cuánto la primera cifra rebasa a la segunda


@dataclass(frozen=True)
class ContraLoRecibido:
    """Lo recibido menos lo facturado (`diferencia`), con un peso de tolerancia hacia los dos
    lados (`como_queda`): entre los dos, `igual`; por encima, lo que `falta` facturar de lo
    recibido; por debajo, lo facturado lo `rebasa`: la misma diferencia, con el mismo umbral, que
    `Cuadre.diferencias`. Lo dicen el encabezado del pedido elegido en «Pedidos por facturar» y
    la suma de lo marcado (`compras/_contra_lo_recibido.html`)."""

    diferencia: Decimal

    @property
    def queda(self) -> Queda:
        return como_queda(self.diferencia)

    @property
    def igual(self) -> bool:
        return self.queda == Queda.IGUAL

    @property
    def falta(self) -> Decimal | None:
        return self.diferencia if self.queda == Queda.FALTA else None

    @property
    def rebasa(self) -> Diferencia | None:
        if self.queda == Queda.REBASA:
            return Diferencia(TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO, -self.diferencia)
        return None


@dataclass(frozen=True)
class Cuadre:
    """Las cuatro cifras del cuadre de un pedido, con IVA, sus facturas y sus egresos."""

    pedido: Decimal  # su total con IVA
    recibido: Decimal
    pagado: Decimal
    # Las ligadas, de la más antigua a la más reciente, cada una con `sustituida`.
    facturas: list[Comprobante]
    # Los egresos cuyas facturas acreditadas están todas ligadas a él (su `resta_de`), del más
    # antiguo al más reciente: restan los que cuentan.
    egresos: list[Comprobante]

    @property
    def que_cuentan(self) -> list[Comprobante]:
        """Las facturas y los egresos que entran a sus sumas."""
        return _que_cuentan(self.facturas + self.egresos)

    @property
    def egresos_y_por_que_no_restan(self) -> list[tuple[Comprobante, NoResta | None]]:
        """Cada uno de sus egresos con el motivo por el que no resta; None, el que resta."""
        return [(e, _por_que_no_resta(e)) for e in self.egresos]

    @property
    def egresos_que_restan(self) -> list[Comprobante]:
        return [c for c in self.que_cuentan if c.tipo == TipoDeComprobante.EGRESO]

    @property
    def en_otra_moneda(self) -> list[Comprobante]:
        """Las ligadas y los egresos que no son en pesos: se listan, pero no se comparan."""
        return [c for c in self.facturas + self.egresos if c.moneda != PESOS]

    @property
    def sin_factura(self) -> bool:
        return not any(c.tipo == TipoDeComprobante.FACTURA for c in self.que_cuentan)

    @property
    def facturado(self) -> Decimal:
        """Lo que consumen las facturas que cuentan menos lo que restan los egresos que restan,
        con la misma regla (`_facturado`): va contra el pedido y lo recibido."""
        return _facturado(self.que_cuentan)

    @property
    def falta_por_facturar(self) -> Decimal:
        """Su total con IVA (de lo que sigue pedido) menos lo facturado, que ya resta los egresos
        que restan: lo que el pedido elegido en «Pedidos por facturar» dice que le falta. Negativa,
        lo facturado lo rebasa. No es lo por facturar de lo por pagar (`compras.por_pagar`), que
        no resta egresos ni baja de cero."""
        return self.pedido - self.facturado

    @property
    def contra_lo_recibido(self) -> ContraLoRecibido:
        """Lo recibido menos lo facturado, con un peso de tolerancia hacia los dos lados."""
        return ContraLoRecibido(self.recibido - self.facturado)

    @property
    def lo_que_restan_los_egresos(self) -> Decimal:
        """Lo que bajan lo facturado sus egresos que restan, sin signo: de cada uno, lo que
        consumiría si fuera factura (`Comprobante.consume_del_pedido`)."""
        return sum((e.consume_del_pedido for e in self.egresos_que_restan), CERO)

    @property
    def total_de_las_facturas(self) -> Decimal:
        """Lo mismo con el total de sus CFDI, que ya resta lo retenido: va contra los pagos."""
        return sum((_con_signo(c, c.total) for c in self.que_cuentan), CERO)

    @property
    def diferencias(self) -> list[Diferencia]:
        """Las que rebasan un peso, en el orden de `TipoDeDiferencia`; ninguna sin factura."""
        if self.sin_factura:
            return []
        comparadas = [
            (TipoDeDiferencia.FACTURADO_SOBRE_PEDIDO, self.facturado - self.pedido),
            (TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO, self.facturado - self.recibido),
            (TipoDeDiferencia.PAGADO_SOBRE_FACTURADO, self.pagado - self.total_de_las_facturas),
        ]
        return [Diferencia(tipo, monto) for tipo, monto in comparadas if monto > UN_PESO]


def de(pedido: Pedido) -> Cuadre:
    return de_varios([pedido])[pedido.pk]


def de_varios(pedidos: Iterable[Pedido]) -> dict[int, Cuadre]:
    """El cuadre de cada uno de `pedidos`, por su pk, en nueve consultas sin importar cuántos
    sean (sus renglones, si no los traen precargados; lo recibido, lo pagado, sus facturas y sus
    egresos, y cinco más, y una por cada eslabón de más, si a una cadena de egresos que se
    sustituyen le faltan los de después: `_egresos_por_pedido`): el de todos los pedidos del
    cuadre de la obra."""
    pedidos = list(pedidos)
    prefetch_related_objects(pedidos, "renglones")
    pks = [p.pk for p in pedidos]
    neto = recepciones.recibido_de_varios(pks)
    pagado = pagado_de_varios(pks)
    facturas = _ligadas_por_pedido(pks)
    egresos = _egresos_por_pedido(pks)
    return {
        p.pk: Cuadre(
            pedido=p.total,
            recibido=p.con_iva_de(neto),
            pagado=pagado.get(p.pk, CERO),
            facturas=facturas[p.pk],
            egresos=egresos[p.pk],
        )
        for p in pedidos
    }


@dataclass(frozen=True)
class Supuesto:
    """Un pedido con un conjunto supuesto de ligadas: las de hoy, más las facturas de `mas` y
    menos las de `menos`. Dos son iguales si son del mismo pedido con las mismas facturas, en
    cualquier orden."""

    pedido: Pedido
    mas: frozenset[Comprobante] = frozenset()
    menos: frozenset[Comprobante] = frozenset()

    def __post_init__(self):
        object.__setattr__(self, "mas", frozenset(self.mas))
        object.__setattr__(self, "menos", frozenset(self.menos))


@dataclass(frozen=True)
class EgresoQueCambia:
    """Un egreso que cambia con un conjunto supuesto de ligadas (`ComoQuedaria`): con el motivo
    por el que no restaría, si lo tiene, y las facturas que le faltan para restar."""

    egreso: Comprobante
    no_resta: NoResta | None = None
    le_faltan: tuple[Comprobante, ...] = ()

    @property
    def importe(self) -> Decimal:
        """Lo que resta, en negativo: con la regla de lo facturado (`_facturado`)."""
        return _con_signo(self.egreso, self.egreso.consume_del_pedido)


@dataclass(frozen=True)
class ComoQuedaria:
    """Cómo quedaría un pedido con un conjunto supuesto de ligadas (`como_quedarian`). Cada
    lista de egresos va del más antiguo al más reciente."""

    pedido: Decimal  # su total con IVA, de lo que sigue pedido (`Cuadre.pedido`)
    facturado: Decimal  # como `Cuadre.facturado`, con el conjunto supuesto
    # Los que restarían y hoy no restan, y los que hoy restan y ya no restarían (con el motivo,
    # si aún serían del pedido).
    empiezan_a_restar: list[EgresoQueCambia]
    dejan_de_restar: list[EgresoQueCambia]
    # Los que serían del pedido y hoy no lo son, pero no restarían por un motivo del cuadre.
    no_empiezan: list[EgresoQueCambia]
    # Los que acreditan alguna de las facturas de más y no restarían porque les faltan facturas
    # que podrían ligarse al pedido, con `le_faltan`.
    incompletos: list[EgresoQueCambia]
    # Lo que contaría (como `Cuadre.que_cuentan`): las facturas que contarían y los egresos que
    # restarían, del más antiguo al más reciente, cada egreso con `acredita`; lo lee lo por
    # pagar de un conjunto supuesto (`por_pagar.de_supuestos`).
    que_cuentan: list[Comprobante]
    # Las ligadas de hoy que cuentan y dejarían de contar porque otra las sustituiría: una de las
    # de más que dice sustituirlas (`la_sustituye`). Primero las del pedido, en el orden de las
    # ligadas, y luego las de otro (`de_otro_pedido`), por fecha de emisión: las ligadas a él y
    # las que ya no contaban y tienen pagos que se quedan ahí (`ya_no_contaba`).
    dejan_de_contar: list["FacturaQueDejaDeContar"] = field(default_factory=list)
    # De las de menos, los pk de las que, ya por ligar, no contarían: canceladas o no encontradas en
    # el SAT, o sustituidas por otra, también si esa sigue por ligar y hoy, ligadas, sí cuentan. Los
    # pagos que las nombran se quedan en el pedido (`_a_su_pedido`).
    desligadas_que_no_contarian: frozenset[int] = frozenset()

    @property
    def falta_por_facturar(self) -> Decimal:
        """Como `Cuadre.falta_por_facturar`: negativa si lo facturado rebasa."""
        return self.pedido - self.facturado


@dataclass(frozen=True)
class FacturaQueDejaDeContar:
    """Una ligada que dejaría de contar con un conjunto supuesto de ligadas, y la que la
    sustituiría. `de_otro_pedido`: no está ligada al del supuesto, sino al suyo, y ahí deja de
    contar, o ya no contaba y tiene pagos en él (`ya_no_contaba`); cuál es y lo que se queda en él
    lo dice `facturas.dejan_de_contar`, según quién lea."""

    factura: Comprobante
    sustituta: Comprobante
    de_otro_pedido: bool = False

    @property
    def ya_desligada(self) -> bool:
        """Sin liga: ya no contaba, porque la que la sustituye no necesita estar ligada para
        sustituirla (`la_sustituye`), y sus pagos son del último pedido que tuvo
        (`_a_su_pedido`)."""
        return self.factura.pedido_id is None

    @property
    def ya_no_contaba(self) -> bool:
        """De otro pedido, no contaba desde antes: ya se desligó de él, o sigue ligada y el SAT la
        canceló o no la encuentra. Se avisa solo por sus pagos, que se quedan en su pedido."""
        return self.ya_desligada or self.factura.no_cuenta_en_el_sat

    @property
    def su_pedido(self) -> Pedido:
        """El de su liga o, sin ella, el último que tuvo: donde se queda lo pagado de ella."""
        return self.factura.ultimo_pedido if self.ya_desligada else self.factura.pedido

    def __str__(self) -> str:
        """«A-1 deja de contar: la sustituye S-1»."""
        return (
            f"{self.factura.folio_mostrado} deja de contar: la sustituye "
            f"{self.sustituta.folio_mostrado}"
        )


def como_quedaria(
    pedido: Pedido, *, mas: Iterable[Comprobante] = (), menos: Iterable[Comprobante] = ()
) -> ComoQuedaria:
    """Cómo quedaría `pedido` con sus ligadas de hoy, más las facturas de `mas` y menos las de
    `menos` (`como_quedarian`)."""
    supuesto = Supuesto(pedido, mas, menos)
    return como_quedarian([supuesto])[supuesto]


def como_quedarian(supuestos: Iterable[Supuesto]) -> dict[Supuesto, ComoQuedaria]:
    """Cómo quedaría cada pedido con su conjunto supuesto de ligadas, por su `Supuesto`, sin
    escribir nada: cada candidata sola, las marcadas juntas, el pedido sin una ligada, y de varios
    pedidos a la vez. Una factura de más que hoy está ligada a otro pedido pasa a este; una que no
    es factura no cuenta. Lo que cuenta lo decide la regla del cuadre (`_que_cuentan`), con el
    conjunto supuesto en lugar de las ligadas de la base.

    Qué está sustituida también lo decide el conjunto supuesto (`la_sustituye`): una de más que
    dice sustituir a una ligada la sustituye, y una de menos ya no sustituye a nadie. La ligada que
    así dejaría de contar va en `ComoQuedaria.dejan_de_contar`, con la que la sustituiría; también
    la ligada a otro pedido y la que ya no contaba y tiene pagos en otro (ya desligada de él, o
    ligada y cancelada o no encontrada en el SAT), que no mueven las cifras de este.

    Nueve consultas, sean cuantos sean los supuestos, los pedidos y las facturas: los renglones y
    el proveedor de los pedidos (si no los traen), las facturas, las que las de más dicen
    sustituir, las cuatro de `_egresos_que_acreditan` (y las de sus eslabones de más) y las que
    sustituyen a alguna (`sustitutas_de`)."""
    supuestos = list(supuestos)
    pedidos = list({s.pedido.pk: s.pedido for s in supuestos}.values())
    prefetch_related_objects(pedidos, "renglones", "proveedor")
    de_mas = {f.pk for s in supuestos for f in s.mas}
    leidas = list(
        Comprobante.objects.filter(
            Q(pedido__in=pedidos, situacion=SituacionDeLaFactura.LIGADA)
            | Q(pk__in=de_mas, tipo=TipoDeComprobante.FACTURA)
        )
        .annotate(sustituida=sustituida())
        .order_by("fecha_emision", "pk")
    )
    # Las ligadas, a cualquier pedido, y las que se desligaron con pagos, que las de más dicen
    # sustituir.
    que_sustituirian = list(
        Comprobante.objects.filter(
            Q(situacion=SituacionDeLaFactura.LIGADA) | _se_desligo_con_pagos(),
            uuid__in=_sustituciones().filter(comprobante__in=de_mas).values("uuid"),
        )
        .annotate(sustituida=sustituida(), con_pagos=_la_nombra_un_pago())
        .order_by("fecha_emision", "pk")
    )
    por_pk = {f.pk: f for f in leidas}
    ligadas: dict[int, list[Comprobante]] = defaultdict(list)
    for factura in leidas:
        if factura.situacion == SituacionDeLaFactura.LIGADA:
            ligadas[factura.pedido_id].append(factura)
    egresos = _egresos_que_acreditan([f.uuid for f in leidas])
    acreditadas = [f for e in egresos for f in e.acreditadas if f is not None]
    sustitutas = sustitutas_de([*leidas, *que_sustituirian, *acreditadas])
    return {
        s: _como_quedaria(
            s,
            ligadas[s.pedido.pk],
            [por_pk[f.pk] for f in s.mas if f.pk in por_pk],
            [f for f in que_sustituirian if (f.pedido_id or f.ultimo_pedido_id) != s.pedido.pk],
            egresos,
            sustitutas,
        )
        for s in supuestos
    }


def _como_quedaria(
    supuesto: Supuesto,
    ligadas: list[Comprobante],
    de_mas: list[Comprobante],
    de_otros: list[Comprobante],
    egresos: list[Comprobante],
    sustitutas: dict[str, list[Comprobante]],
) -> ComoQuedaria:
    """`como_quedarian` de un supuesto, en memoria: con las `ligadas` de hoy de su pedido, sus
    facturas `de_mas` como se leyeron, las `de_otros` pedidos que alguna factura de más dice
    sustituir (ligadas, con `con_pagos`, o ya desligadas con pagos), los `egresos` que acreditan a
    alguna (con `acreditadas`, de `_con_el_pedido_del_que_restan`) y las `sustitutas` de todas
    (`sustitutas_de`)."""
    pedido = supuesto.pedido
    sin = {f.pk for f in supuesto.menos}
    con = {f.pk for f in de_mas}

    def hoy(factura: Comprobante | None) -> bool:
        return (
            factura is not None
            and factura.situacion == SituacionDeLaFactura.LIGADA
            and factura.pedido_id == pedido.pk
        )

    def supuesta(factura: Comprobante | None) -> bool:
        return factura is not None and (
            factura.pk in con or (hoy(factura) and factura.pk not in sin)
        )

    def ligada(factura: Comprobante) -> bool:
        """Estaría ligada, a este pedido o a otro."""
        return factura.pk in con or (
            factura.situacion == SituacionDeLaFactura.LIGADA and factura.pk not in sin
        )

    def sustituta(factura: Comprobante, *, de_las_de_mas: bool = False) -> Comprobante | None:
        """La que la sustituiría con el conjunto supuesto (la más reciente), o None. Con
        `de_las_de_mas`, solo si es una de ellas."""
        suyas = [
            s
            for s in sustitutas[factura.uuid]
            if la_sustituye(s, factura, ligada=ligada) and (s.pk in con or not de_las_de_mas)
        ]
        return suyas[-1] if suyas else None

    def no_contaria(factura: Comprobante) -> bool:
        return factura.no_cuenta_en_el_sat or sustituta(factura) is not None

    def motivo(egreso: Comprobante) -> NoResta | None:
        """`_por_que_no_resta` de un egreso del pedido con el conjunto supuesto: todas las que
        acredita estarían ligadas a él."""
        return _por_que_no_resta(egreso, all(no_contaria(f) for f in egreso.acreditadas))

    facturas = [f for f in ligadas if f.pk not in sin and f.pk not in con] + de_mas
    del_pedido_hoy = [e for e in egresos if _todas(e.acreditadas, hoy)]
    del_pedido = [e for e in egresos if _todas(e.acreditadas, supuesta)]
    restan_hoy = {e.pk for e in del_pedido_hoy if _por_que_no_resta(e) is None}
    restan = [e for e in del_pedido if motivo(e) is None]
    restarian = {e.pk for e in restan}
    serian = {e.pk for e in del_pedido}
    ya_eran = {e.pk for e in del_pedido_hoy}
    incompletos = []
    for egreso in egresos:
        if egreso.pk in serian or not any(
            f is not None and f.pk in con for f in egreso.acreditadas
        ):
            continue
        faltan = [f for f in egreso.acreditadas if not supuesta(f)]
        # Ligadas también las que le faltan, que siguen contando, restaría.
        if all(f is not None and _se_ligaria(f, pedido, sin) for f in faltan) and (
            _por_que_no_resta(egreso, ninguna_cuenta=False) is None
        ):
            faltan.sort(key=lambda f: (f.fecha_emision, f.pk))
            incompletos.append(EgresoQueCambia(egreso, le_faltan=tuple(faltan)))
    que_cuentan = [f for f in facturas if f.moneda == PESOS and not no_contaria(f)] + restan
    # De otro pedido se avisa la ligada que hoy cuenta y, de las que ya no contaban, las que tienen
    # pagos: las que ya se desligaron y las ligadas que el SAT canceló o no encuentra.
    de_otros_por_avisar = [
        f
        for f in de_otros
        if f.pedido_id is None or _cuenta(f) or (f.no_cuenta_en_el_sat and f.con_pagos)
    ]
    return ComoQuedaria(
        pedido=pedido.total,
        facturado=_facturado(que_cuentan),
        dejan_de_contar=[
            FacturaQueDejaDeContar(f, s)
            for f in facturas
            if hoy(f) and _cuenta(f) and (s := sustituta(f)) is not None
        ]
        + [
            FacturaQueDejaDeContar(f, s, de_otro_pedido=True)
            for f in de_otros_por_avisar
            if (s := sustituta(f, de_las_de_mas=True)) is not None
        ],
        empiezan_a_restar=[EgresoQueCambia(e) for e in restan if e.pk not in restan_hoy],
        dejan_de_restar=[
            EgresoQueCambia(e, motivo(e) if e.pk in serian else None)
            for e in del_pedido_hoy
            if e.pk in restan_hoy and e.pk not in restarian
        ],
        no_empiezan=[
            EgresoQueCambia(e, por_que)
            for e in del_pedido
            if e.pk not in ya_eran and (por_que := motivo(e)) is not None
        ],
        incompletos=incompletos,
        que_cuentan=que_cuentan,
        desligadas_que_no_contarian=frozenset(
            f.pk for f in ligadas if f.pk in sin and no_contaria(f)
        ),
    )


def _todas(facturas: list[Comprobante | None], ligada) -> bool:
    """Hay al menos una y todas cumplen `ligada`: el egreso que las acredita es del pedido."""
    return bool(facturas) and all(ligada(f) for f in facturas)


def _se_ligaria(factura: Comprobante, pedido: Pedido, desligadas: set[int]) -> bool:
    """`factura` podría ligarse a `pedido`: está por ligar (o se supone desligada de él), sigue
    contando y es de su empresa y su proveedor, como lo pide `compras.facturas` para ligarla."""
    return (
        (factura.situacion == SituacionDeLaFactura.POR_LIGAR or factura.pk in desligadas)
        and not ya_no_cuenta(factura)
        and factura.empresa_id == pedido.empresa_id
        and factura.rfc_emisor == pedido.proveedor.rfc
    )


def ligadas(pedido: Pedido) -> list[Comprobante]:
    """Sus facturas ligadas (las de `Cuadre.facturas`, con `sustituida`), sin calcular el cuadre:
    para quien no lee importes."""
    return list(_ligadas([pedido]))


def de_los_que_depende(pedido: Pedido) -> list[Comprobante]:
    """Los comprobantes de los que dependen las cifras de `pedido`, sin calcular lo recibido ni lo
    pagado: los que consulta su «Revisar estatus en el SAT». Cada uno una vez, por fecha de
    emisión, con su empresa:

    - sus ligadas;
    - las que se le desligaron con pagos (`_desligadas_con_pagos`), cuenten hoy o no: de que
      cuenten depende que esos pagos sean suyos (`_a_su_pedido`);
    - las facturas guardadas que relacionan a una de esas o de sus ligadas con `SUSTITUCION`, de
      cualquier emisor, ligadas o no, salvo las que el SAT reporta canceladas: de ellas depende que
      la otra cuente o que la que la sustituye se ligue, y así se consulta también la que el SAT no
      encontró o la que sigue por ligar;
    - sus egresos (los de `Cuadre.egresos`) y, de cada uno, los que van después de él en su
      cadena de sustituciones (`lo_siguen`), aunque resten de otro pedido o de ninguno y aunque
      estén cancelados: de ellos depende que el sustituido reste;
    - y todo egreso que relaciona una de sus ligadas, aunque no reste de él (el que acredita
      facturas de dos pedidos).

    Tres consultas, más las de `_egresos_por_pedido`."""
    suyas = ligadas(pedido)
    desligadas = list(_desligadas_con_pagos(pedido))
    egresos = _egresos_por_pedido([pedido.pk])[pedido.pk]
    del_bloque = {e.pk for e in egresos} | {pk for e in egresos for pk in e.lo_siguen}
    facturas = suyas + desligadas
    sustituyen = (
        _relaciones_de_sustitucion()
        .filter(uuid__in=[f.uuid for f in facturas])
        .exclude(comprobante__estado=estatus.CANCELADO)
    )
    relacionan = Q(tipo=TipoDeComprobante.EGRESO, relacionados__uuid__in=[f.uuid for f in suyas])
    return list(
        Comprobante.objects.filter(
            Q(pk__in={f.pk for f in facturas} | del_bloque)
            | Q(pk__in=sustituyen.values("comprobante"))
            | relacionan
        )
        .distinct()
        .select_related("empresa")
        .order_by("fecha_emision", "pk")
    )


def depende_de_alguno(pedido: Pedido, su_cuadre: Cuadre) -> bool:
    """`de_los_que_depende` trae algo que revisar en el SAT, sin leerlo: `pedido`, cuyo cuadre es
    `su_cuadre`, tiene alguna ligada o alguna desligada con pagos (`_desligadas_con_pagos`). Todo
    lo demás que trae sale de unas u otras. Una consulta, y solo si no tiene ligadas."""
    return bool(su_cuadre.facturas) or _desligadas_con_pagos(pedido).exists()


def _desligadas_con_pagos(pedido: Pedido) -> QuerySet[Comprobante]:
    """Las que se desligaron de `pedido` con pagos (`_se_desligo_con_pagos`), cuenten hoy o no: si
    dejan de contar, esos pagos son suyos, y si vuelven a contar, dejan de serlo (`_a_su_pedido`).
    La desligada sin pagos no mueve ninguna cifra."""
    return Comprobante.objects.filter(_se_desligo_con_pagos(), ultimo_pedido=pedido)


def _se_desligo_con_pagos() -> Q:
    """Para filtrar facturas: sin liga (por ligar o «no es de pedido»), estuvo ligada a algún pedido
    (`ultimo_pedido`) y algún pago la nombra."""
    return Q(_la_nombra_un_pago(), pedido__isnull=True, ultimo_pedido__isnull=False)


def _la_nombra_un_pago() -> Exists:
    """Para filtrar o anotar facturas: algún renglón de transferencia la nombra."""
    return Exists(RenglonDeTransferencia.objects.filter(factura=OuterRef("pk")))


def facturado(pedidos) -> dict[int, Decimal]:
    """Lo facturado de cada uno de `pedidos` (o sus pk) que tenga facturas ligadas."""
    return {pk: _facturado(suyos) for pk, suyos in que_cuentan(pedidos).items()}


def faltas_por_facturar(pedidos: Iterable[Pedido]) -> dict[int, Decimal]:
    """`Cuadre.falta_por_facturar` de cada uno de `pedidos`, por su pk, sin leer lo recibido ni lo
    pagado: sus renglones (si no los traen precargados) y las consultas de `facturado`, sean
    cuantos sean. Lee completos todos los que recibe: la bandeja le pasa solo los que la base no
    descarta por ya facturados (`por_pagar.con_falta_por_facturar`)."""
    pedidos = list(pedidos)
    prefetch_related_objects(pedidos, "renglones")
    ya_facturado = facturado(pedidos)
    return {p.pk: p.total - ya_facturado.get(p.pk, CERO) for p in pedidos}


def que_cuentan(pedidos) -> dict[int, list[Comprobante]]:
    """De cada uno de `pedidos` (o sus pk) que tenga facturas ligadas, las que cuentan y los
    egresos que restan de él (`Cuadre.que_cuentan`), cada uno de los dos de los más antiguos a los
    más recientes, y cada egreso con `acredita`: los UUID de lo que acredita (`_que_acredita`).
    Las consultas de `_ligadas_por_pedido` y `_egresos_por_pedido`."""
    return {pk: cuentan for pk, (_, cuentan) in ligadas_y_que_cuentan(pedidos).items()}


def ligadas_y_que_cuentan(pedidos) -> dict[int, tuple[list[Comprobante], list[Comprobante]]]:
    """De cada uno de `pedidos` (o sus pk) que tenga facturas ligadas, todas sus ligadas, cuenten
    o no, y lo de `que_cuentan`, con sus mismas consultas: lo por pagar lee de las primeras quién
    ligó cada una (`compras.por_pagar.PorPagar.ligaron`)."""
    egresos = _egresos_por_pedido(pedidos)
    return {
        pk: (suyas, _que_cuentan(suyas + egresos[pk]))
        for pk, suyas in _ligadas_por_pedido(pedidos).items()
    }


@dataclass(frozen=True)
class Pagado:
    """Lo pagado a un pedido: sus pagos sin factura y, por factura, los renglones que nombran a
    sus facturas ligadas (cuenten o no) y a las que ya no cuentan, sin liga, cuyo último pedido es
    él."""

    sin_factura: Decimal = Decimal(0)
    por_factura: dict[int, Decimal] = field(default_factory=dict)  # por el pk de la factura

    @property
    def total(self) -> Decimal:
        return self.sin_factura + sum(self.por_factura.values(), Decimal(0))

    def sin(self, facturas: Iterable[int]) -> "Pagado":
        """Lo pagado sin lo que nombra a `facturas` (sus pk): las que dejan el pedido, al
        desligarlas, se llevan sus pagos."""
        se_van = set(facturas)
        return Pagado(
            self.sin_factura,
            {pk: monto for pk, monto in self.por_factura.items() if pk not in se_van},
        )


def _a_su_pedido() -> list[tuple[str, Q]]:
    """Por dónde llega un renglón de transferencia a su pedido, el único lugar que lo dice: cada
    camino, desde `RenglonDeTransferencia`, con cuándo vale. A lo más uno vale para cada renglón,
    así que ninguno cuenta en dos pedidos:

    - el que es sin factura, al suyo;
    - el que nombra una factura ligada, al de la liga de hoy de su factura (el renglón no lo
      guarda: la sigue al desligarla y volverla a ligar);
    - el que nombra una factura sin liga (por ligar o «no es de pedido») que ya no cuenta
      (`ya_no_cuentan`, según lo que vale hoy), al último al que estuvo ligada
      (`Comprobante.ultimo_pedido`): ya no se liga a otro, y sin él lo pagado se perdería de vista
      y su sustituta saldría por pagar completa.

    El que nombra una factura sin liga que sí cuenta no es de ninguno hasta que se ligue."""
    sin_liga = Q(factura__pedido__isnull=True)
    return [
        ("pedido", Q(pedido__isnull=False)),
        ("factura__pedido", Q(factura__pedido__isnull=False)),
        ("factura__ultimo_pedido", sin_liga & ya_no_cuentan("factura__")),
    ]


def renglones_de(pedidos) -> QuerySet[RenglonDeTransferencia]:
    """Los pagos de `pedidos` (o sus pk): los renglones que llegan a uno de ellos
    (`_a_su_pedido`)."""
    suyos = Q()
    for camino, vale in _a_su_pedido():
        suyos |= Q(**{f"{camino}__in": pedidos}) & vale
    return RenglonDeTransferencia.objects.filter(suyos)


def renglones_sin_pedido(pedidos) -> QuerySet[RenglonDeTransferencia]:
    """Los pagos que nombran una factura cuyo último pedido fue uno de `pedidos` (o sus pk) y que
    hoy no son de ninguno (`_a_su_pedido`): quedó por ligar, o marcada «no es de pedido», y sigue
    contando. No son de `renglones_de`: no cuentan en ninguna obra mientras no se ligue."""
    return (
        RenglonDeTransferencia.objects.filter(factura__ultimo_pedido__in=pedidos)
        .alias(su_pedido=de_su_pedido_en_la_base("pk"))
        .filter(su_pedido__isnull=True)
    )


def de_su_pedido_en_la_base(campo: str) -> Case:
    """`campo` del pedido de cada renglón de transferencia (`_a_su_pedido`), para una consulta de
    `RenglonDeTransferencia`; vacío en el que no es de ninguno."""
    return Case(*(When(vale, then=F(f"{camino}__{campo}")) for camino, vale in _a_su_pedido()))


def renglones_en_la_base() -> list[QuerySet[RenglonDeTransferencia]]:
    """Los pagos de cada pedido de una consulta de `Pedido`, como subconsultas: una por camino
    (`_a_su_pedido`), para que la base busque cada una por su llave. Ningún renglón está en dos:
    lo pagado del pedido es la suma de las sumas."""
    return [
        RenglonDeTransferencia.objects.filter(vale, **{camino: OuterRef("pk")})
        for camino, vale in _a_su_pedido()
    ]


def con_pagos() -> Q:
    """Para filtrar pedidos: tiene algún pago (`renglones_en_la_base`)."""
    con_alguno = Q()
    for suyos in renglones_en_la_base():
        con_alguno |= Q(Exists(suyos))
    return con_alguno


def pagos_de_varios(pedidos, al: datetime.date | None = None) -> dict[int, Pagado]:
    """Lo pagado de cada uno de `pedidos` (o sus pk) que tenga pagos, en una consulta: sus
    renglones (`renglones_de`), los sin factura y, por factura, los que la nombran. Con `al`, solo
    los de transferencias con fecha hasta ese día."""
    pagos = renglones_de(pedidos)
    if al is not None:
        pagos = pagos.filter(transferencia__fecha__lte=al)
    sin_factura: dict[int, Decimal] = defaultdict(Decimal)
    por_factura: dict[int, dict[int, Decimal]] = defaultdict(dict)
    sumas = (
        pagos.values("factura", su_pedido=de_su_pedido_en_la_base("pk"))
        .annotate(suma=Sum("monto"))
        .order_by()
        .values_list("su_pedido", "factura", "suma")
    )
    for pedido, factura, suma in sumas:
        if factura is None:
            sin_factura[pedido] = suma
        else:
            por_factura[pedido][factura] = suma
    return {
        pk: Pagado(sin_factura.get(pk, Decimal(0)), por_factura.get(pk, {}))
        for pk in sin_factura.keys() | por_factura.keys()
    }


def pagado_a_las_facturas(facturas) -> dict[int, Decimal]:
    """Lo de los renglones que nombran a cada una de `facturas` (o sus pk) que tenga pagos, por
    su pk, en una consulta: estén ligadas o por ligar, cuenten o no. En qué pedido cuentan lo dice
    `_a_su_pedido`."""
    return dict(
        RenglonDeTransferencia.objects.filter(factura__in=facturas)
        .values("factura")
        .annotate(suma=Sum("monto"))
        .order_by()
        .values_list("factura", "suma")
    )


def con_sus_pagos(facturas) -> list[Comprobante]:
    """`facturas`, cada una con `pagos_que_la_nombran`: lo de los renglones que la nombran (cero,
    sin ellos); y con `sus_pagos_cuentan_en`: el pk del pedido en que cuentan (`_a_su_pedido`), o
    None si en ninguno. Una consulta, para todas."""
    facturas = list(facturas)
    nombran = {
        factura: (suma, pedido)
        for factura, pedido, suma in RenglonDeTransferencia.objects.filter(
            factura__in=[f.pk for f in facturas]
        )
        .values("factura", su_pedido=de_su_pedido_en_la_base("pk"))
        .annotate(suma=Sum("monto"))
        .order_by()
        .values_list("factura", "su_pedido", "suma")
    }
    for factura in facturas:
        factura.pagos_que_la_nombran, factura.sus_pagos_cuentan_en = nombran.get(
            factura.pk, (Decimal(0), None)
        )
    return facturas


def pagado_de_varios(pedidos, al: datetime.date | None = None) -> dict[int, Decimal]:
    """Todo lo pagado (`Pagado.total`) de cada uno de `pedidos` (o sus pk) que tenga pagos, en
    una consulta (`pagos_de_varios`)."""
    return {pk: pagado.total for pk, pagado in pagos_de_varios(pedidos, al).items()}


def de_su_pedido(egresos) -> dict[int, DeSuPedido]:
    """De `egresos` (solo egresos), los que son de un pedido (su `resta_de`), por su pk, cada uno
    con ese pedido y por qué no resta de él (`_por_que_no_resta`; None, el que resta): lo mismo
    que dice de él el bloque «Cuadre» de ese pedido. Uno que no es de ningún pedido no viene. Tres
    consultas, para todos, dos más por cada eslabón de una cadena de herencias que haga falta leer
    y una más por cada eslabón de los de después que no le pasen
    (`_con_el_pedido_del_que_restan`)."""
    return {
        e.pk: DeSuPedido(e.resta_de, _por_que_no_resta(e))
        for e in _con_el_pedido_del_que_restan(list(egresos))
        if e.resta_de is not None
    }


def sustituida(de: str = "") -> ExpressionWrapper:
    """Para filtrar o anotar facturas: está sustituida (ver `_sustituciones`). La regla de
    `la_sustituye`, en la base: también aquí, la que se relaciona a sí misma no se sustituye. Con
    `de`, la de esa relación (`"factura__"`: la que nombra un renglón de transferencia)."""
    suyas = _sustituciones().filter(
        ~Q(comprobante=OuterRef(f"{de}pk")),
        uuid=OuterRef(f"{de}uuid"),
        comprobante__rfc_emisor=OuterRef(f"{de}rfc_emisor"),
        comprobante__empresa=OuterRef(f"{de}empresa"),
    )
    ligada = Q(**{f"{de}situacion": SituacionDeLaFactura.LIGADA})
    return ExpressionWrapper(
        Q(Exists(suyas.filter(comprobante__situacion=SituacionDeLaFactura.LIGADA)))
        | (~ligada & Q(Exists(suyas))),
        output_field=models.BooleanField(),
    )


def ya_no_cuentan(de: str = "") -> Q:
    """`ya_no_cuenta`, para filtrar: cancelada o no encontrada en el SAT (como
    `Comprobante.no_cuenta_en_el_sat`) o sustituida. Con `de`, la de esa relación, como en
    `sustituida`."""
    return Q(**{f"{de}estado__in": NO_CUENTAN_EN_EL_SAT}) | Q(sustituida(de))


def con_sustituta(facturas) -> list[Comprobante]:
    """`facturas`, ligadas o no, cada una con `sustituida_por`: la factura que la sustituye (ver
    `_sustituciones`; si son varias, la más reciente), o None; y con `sustituida`, si la hay.
    Una consulta, para todas."""
    facturas = list(facturas)
    sustitutas = sustitutas_de(facturas)
    for factura in facturas:
        suyas = [s for s in sustitutas[factura.uuid] if la_sustituye(s, factura)]
        factura.sustituida_por = suyas[-1] if suyas else None  # la más reciente
        factura.sustituida = factura.sustituida_por is not None
    return facturas


def sustitutas_de(facturas) -> dict[str, list[Comprobante]]:
    """Por el UUID de cada una de `facturas`, las facturas guardadas que cuentan en el SAT y la
    relacionan con `SUSTITUCION` (`_sustituciones`), de la más antigua a la más reciente, de
    cualquier emisor y en cualquier situación: cuáles la sustituyen lo dice `la_sustituye`.
    Una consulta, para todas."""
    sustitutas: dict[str, list[Comprobante]] = defaultdict(list)
    for relacion in (
        _sustituciones()
        .filter(uuid__in={f.uuid for f in facturas})
        .select_related("comprobante")
        .order_by("comprobante__fecha_emision", "comprobante__pk")
    ):
        sustitutas[relacion.uuid].append(relacion.comprobante)
    return sustitutas


def la_sustituye(sustituta: Comprobante, factura: Comprobante, *, ligada=None) -> bool:
    """`sustituta`, que relaciona a `factura` con `SUSTITUCION` y cuenta en el SAT, la sustituye
    (ver `_sustituciones`): es del mismo emisor y de la misma empresa, y está ligada o `factura`
    no lo está. Con `ligada`, una función que dice si una factura estaría ligada (un conjunto
    supuesto de ligadas, `_como_quedaria`), en lugar de su situación de hoy."""
    if ligada is None:
        ligada = _ligada_hoy
    return (
        sustituta.pk != factura.pk
        and sustituta.rfc_emisor == factura.rfc_emisor
        and sustituta.empresa_id == factura.empresa_id
        and not sustituta.no_cuenta_en_el_sat
        and (ligada(sustituta) or not ligada(factura))
    )


def _ligada_hoy(factura: Comprobante) -> bool:
    return factura.situacion == SituacionDeLaFactura.LIGADA


def ya_no_cuenta(factura: Comprobante) -> bool:
    """Cancelada o no encontrada en el SAT, o sustituida por otra (con `sustituida`): deja de
    contar y ya no se liga, esté ligada o por ligar."""
    return factura.no_cuenta_en_el_sat or factura.sustituida


def cadena(factura: Comprobante) -> list[Comprobante]:
    """Las otras facturas de la cadena de sustituciones de `factura` (`cadenas`, de una)."""
    return cadenas([factura])


def cadenas(facturas: Iterable[Comprobante]) -> list[Comprobante]:
    """Las otras facturas de las cadenas de sustituciones de `facturas`, todas juntas, con su
    empresa, por fecha de emisión: las guardadas que alguna relaciona con `SUSTITUCION` y las que
    así la relacionan, y así en los dos sentidos, sin volver a una ya vista (lo que relacionan
    llega de fuera y puede dar la vuelta); canceladas o no, en cualquier situación. Una que no se
    ha subido no la continúa. No trae ninguna de `facturas`, aunque esté en la cadena de otra. Qué
    está sustituida no lo dice esto, sino `_sustituciones`. Dos consultas por eslabón de la más
    larga, y una más, sean cuantas sean `facturas`."""
    guardadas = Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA)
    de_ellas = {factura.uuid for factura in facturas}
    vistas = sin_leer = de_ellas
    while sin_leer:
        vecinas = {
            uuid
            for par in _relaciones_de_sustitucion()
            .filter(Q(comprobante__uuid__in=sin_leer) | Q(uuid__in=sin_leer))
            .values_list("comprobante__uuid", "uuid")
            for uuid in par
        }
        sin_leer = set(guardadas.filter(uuid__in=vecinas - vistas).values_list("uuid", flat=True))
        vistas = vistas | sin_leer
    return list(
        guardadas.filter(uuid__in=vistas - de_ellas)
        .select_related("empresa")
        .order_by("fecha_emision", "pk")
    )


def _sustituciones():
    """Las relaciones con `SUSTITUCION` de las facturas guardadas que cuentan en el SAT (no las
    reporta canceladas ni dice que no las encuentra). La factura con el UUID que relaciona una
    está sustituida, sin importar cuál se subió primero, si la que la relaciona es otra, de su mismo
    emisor y de su misma empresa, y está ligada o la otra no lo está (`la_sustituye`, y
    `sustituida` en la base): una ligada sigue contando mientras la que dice sustituirla sigue
    por ligar, y una por ligar ya no se liga: se liga la otra. Lo que dice sustituir una factura
    de otro emisor o de otra empresa no se toma en cuenta. Si el SAT cancela la que sustituye, o
    no la encuentra, la otra vuelve a contar. (Un egreso sustituido sigue a toda su cadena:
    `_los_de_despues`.)"""
    return _relaciones_de_sustitucion().exclude(
        comprobante__estado__in=NO_CUENTAN_EN_EL_SAT  # `Comprobante.no_cuenta_en_el_sat`
    )


def _relaciones_de_sustitucion():
    """Las relaciones con `SUSTITUCION` de las facturas guardadas, las cuente o no el SAT: de
    ellas salen las que sustituyen (`_sustituciones`), las cadenas (`cadenas`) y las que se
    consultan con un pedido (`de_los_que_depende`)."""
    return CfdiRelacionado.objects.filter(
        tipo_relacion=SUSTITUCION, comprobante__tipo=TipoDeComprobante.FACTURA
    )


def _ligadas(pedidos):
    """Las facturas ligadas a `pedidos`, cada una con `sustituida`."""
    return (
        Comprobante.objects.filter(pedido__in=pedidos, situacion=SituacionDeLaFactura.LIGADA)
        .annotate(sustituida=sustituida())
        .order_by("fecha_emision", "pk")
    )


def _ligadas_por_pedido(pedidos) -> dict[int, list[Comprobante]]:
    """Las ligadas de cada uno de `pedidos` (o sus pk) que tenga, en una consulta."""
    por_pedido: dict[int, list[Comprobante]] = defaultdict(list)
    for factura in _ligadas(pedidos):
        por_pedido[factura.pedido_id].append(factura)
    return por_pedido


def _egresos_por_pedido(pedidos) -> dict[int, list[Comprobante]]:
    """Los egresos de cada uno de `pedidos` (o sus pk) que tenga: aquellos cuyas facturas
    acreditadas (`_que_acredita`) están todas ligadas a él (`resta_de`), del más antiguo al más
    reciente, con el cancelado de una cadena que se sustituye. Las consultas de
    `_egresos_que_acreditan`."""
    por_pedido: dict[int, list[Comprobante]] = defaultdict(list)
    for egreso in _egresos_que_acreditan(_ligadas(pedidos).values("uuid")):
        if egreso.resta_de is not None:
            por_pedido[egreso.resta_de.pk].append(egreso)
    return por_pedido


def _egresos_que_acreditan(uuids) -> list[Comprobante]:
    """Los egresos que relacionan alguna de las facturas con `uuids` (una lista o una
    subconsulta), con cualquier relación, y los que sustituyen a uno de esos, y los que van después
    de uno de esos en su cadena, del más antiguo al más reciente, con lo que les pone
    `_con_el_pedido_del_que_restan`. Cuatro consultas, para todos; si a una cadena de egresos que
    se sustituyen le faltan los de después (el 92, que sustituye al 90, que sustituye al 88),
    cinco más, y una más por cada eslabón de más."""
    egresos = Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO)
    acreditan = Q(relacionados__uuid__in=uuids)
    # Y los que sustituyen a uno de esos: si no relacionan nada más, heredan lo que acredita.
    sustituyen = Q(
        relacionados__tipo_relacion=SUSTITUCION,
        relacionados__uuid__in=egresos.filter(acreditan).values("uuid"),
    )
    encontrados = egresos.filter(acreditan | sustituyen).distinct()
    while True:
        leidos = _con_el_pedido_del_que_restan(list(encontrados.order_by("fecha_emision", "pk")))
        # Y los que van después de uno de esos en su cadena, aunque el SAT los reporte cancelados
        # (`lo_siguen`): también heredan, y el cancelado se lista con su motivo.
        pks = {e.pk for e in leidos}
        faltan = {pk for e in leidos for pk in e.lo_siguen} - pks
        if not faltan:
            break
        encontrados = egresos.filter(pk__in=pks | faltan)
    return leidos


# Lo que relaciona cada comprobante, por su UUID: cada tipo de relación con el UUID que relaciona.
Relaciones = dict[str, list[tuple[str, str]]]


def _con_el_pedido_del_que_restan(egresos: list[Comprobante]) -> list[Comprobante]:
    """Les pone a `egresos` su `resta_de`: el pedido al que están ligadas todas las facturas que
    acredita cada uno (`_que_acredita`), con cualquier relación; None si alguna está sin ligar o
    sin subir, si son de dos pedidos o si no acredita ninguna. Su `acredita`: los UUID de lo que
    acredita; su `acreditadas`, esas facturas, ligadas o no, con None por cada una sin subir. Su
    `ninguna_cuenta`: si todas las que acredita están ligadas y ya no cuentan (`ya_no_cuenta`).
    Su `lo_siguen`: los pk de los egresos que van después de él en su cadena de sustituciones
    (`_los_de_despues`), aunque el SAT los reporte cancelados. Y su
    `lo_sustituyen`: los de esos que cuentan en el SAT; con alguno, está sustituido.
    Tres consultas, para todos, dos más por cada eslabón de una cadena de herencias que no venga
    en `egresos` (el 92, que solo sustituye al 90, que solo sustituye al 88, sin el 88) y una más
    por cada eslabón de los de después que no venga."""
    relaciona: Relaciones = {}
    guardadas: dict[str, Comprobante] = {}
    acredita: dict[str, set[str]] = {}
    sin_leer = {e.uuid for e in egresos}
    while sin_leer:  # otra vuelta solo si alguno hereda de un egreso que aún no se lee
        _leer_lo_que_relacionan(sin_leer, relaciona, guardadas)
        sin_leer = set()
        acredita = {e.uuid: _que_acredita(e.uuid, relaciona, guardadas, sin_leer) for e in egresos}
    despues = _los_de_despues({e.uuid for e in egresos})
    for egreso in egresos:
        relacionadas = [
            f if f is not None and f.situacion == SituacionDeLaFactura.LIGADA else None
            for f in (guardadas.get(u) for u in acredita[egreso.uuid])
        ]
        pedidos = {f.pedido if f else None for f in relacionadas}
        egreso.resta_de = pedidos.pop() if len(pedidos) == 1 else None
        egreso.acredita = acredita[egreso.uuid]
        egreso.acreditadas = [guardadas.get(u) for u in acredita[egreso.uuid]]
        egreso.ninguna_cuenta = all(f is not None and ya_no_cuenta(f) for f in relacionadas)
        egreso.lo_siguen = set(despues[egreso.uuid])
        egreso.lo_sustituyen = {pk for pk, vigente in despues[egreso.uuid].items() if vigente}
    return egresos


def _los_de_despues(uuids: set[str]) -> dict[str, dict[int, bool]]:
    """Para cada egreso con un UUID de `uuids`, los egresos que van después de él en su cadena de
    sustituciones, por su pk, cada uno con True si cuenta en el SAT (al revés de
    `Comprobante.no_cuenta_en_el_sat`): los que lo relacionan con `SUSTITUCION`, los que así
    relacionan a esos, y así por la cadena, lo reporte como lo reporte el SAT, sin volver a uno
    ya leído (lo que relacionan llega de fuera y puede dar la vuelta). Solo de su mismo emisor y su
    misma empresa (`_de_otro_emisor_o_empresa`). Una consulta, y una más por
    cada eslabón que no venga en `uuids` (el 92, que sustituye al 90, que sustituye al 88, con
    solo el 88)."""
    siguen: dict[str, list[tuple[str, int, bool]]] = defaultdict(list)
    leidos: set[str] = set()
    sin_leer = set(uuids)
    while sin_leer:
        leidos |= sin_leer
        for sustituido, quien, pk, estado in (
            CfdiRelacionado.objects.filter(
                tipo_relacion=SUSTITUCION,
                comprobante__tipo=TipoDeComprobante.EGRESO,
                uuid__in=sin_leer,
            )
            .exclude(_de_otro_emisor_o_empresa())
            .values_list("uuid", "comprobante__uuid", "comprobante", "comprobante__estado")
        ):
            siguen[sustituido].append((quien, pk, estado not in NO_CUENTAN_EN_EL_SAT))
        sin_leer = {quien for de_uno in siguen.values() for quien, _, _ in de_uno} - leidos
    de_cada_uno: dict[str, dict[int, bool]] = {}
    for uuid in uuids:
        despues: dict[int, bool] = {}
        vistos, pendientes = {uuid}, [uuid]
        while pendientes:
            for quien, pk, vigente in siguen[pendientes.pop()]:
                despues[pk] = vigente
                if quien not in vistos:
                    vistos.add(quien)
                    pendientes.append(quien)
        de_cada_uno[uuid] = despues
    return de_cada_uno


def _leer_lo_que_relacionan(
    uuids: set[str], relaciona: Relaciones, guardadas: dict[str, Comprobante]
) -> None:
    """Pone en `relaciona` lo que relaciona cada egreso con un UUID de `uuids` y cada egreso al
    que esos sustituyen, con una entrada para cada uno, vacía si no se ha subido; y en
    `guardadas`, las facturas guardadas en la app, ligadas o no, entre lo que relacionan, cada
    una con `sustituida`. Lo que relaciona un egreso y está guardado con otro emisor o en otra
    empresa no se toma en cuenta (`_de_otro_emisor_o_empresa`): un egreso solo acredita y solo
    sustituye lo de su mismo emisor y su misma empresa. Dos consultas."""
    a_los_que_sustituyen = (
        CfdiRelacionado.objects.filter(
            comprobante__tipo=TipoDeComprobante.EGRESO,
            comprobante__uuid__in=uuids,
            tipo_relacion=SUSTITUCION,
        )
        .exclude(_de_otro_emisor_o_empresa())
        .values("uuid")
    )
    leido: Relaciones = defaultdict(list)
    for quien, tipo, uuid in (
        CfdiRelacionado.objects.filter(
            Q(comprobante__uuid__in=uuids) | Q(comprobante__uuid__in=a_los_que_sustituyen),
            comprobante__tipo=TipoDeComprobante.EGRESO,
        )
        .exclude(_de_otro_emisor_o_empresa())
        .values_list("comprobante__uuid", "tipo_relacion", "uuid")
    ):
        leido[quien].append((tipo, uuid))
    quienes = uuids | {u for q in uuids for tipo, u in leido[q] if tipo == SUSTITUCION}
    relaciona.update((q, leido[q]) for q in quienes)
    guardadas.update(
        (f.uuid, f)
        for f in Comprobante.objects.filter(
            uuid__in={u for q in quienes for _, u in leido[q]},
            tipo=TipoDeComprobante.FACTURA,
        )
        .annotate(sustituida=sustituida())
        .select_related("pedido__empresa")
    )


def _de_otro_emisor_o_empresa() -> Exists:
    """Para excluir relaciones (`CfdiRelacionado`): el comprobante que relaciona está guardado
    con otro RFC emisor o en otra empresa que el que lo relaciona. Lo que no se ha subido no lo
    es."""
    return Exists(
        Comprobante.objects.filter(uuid=OuterRef("uuid")).exclude(
            rfc_emisor=OuterRef("comprobante__rfc_emisor"),
            empresa=OuterRef("comprobante__empresa"),
        )
    )


def _que_acredita(
    uuid_del_egreso: str,
    relaciona: Relaciones,
    guardadas: dict[str, Comprobante],
    sin_leer: set[str],
    en_la_cadena: frozenset[str] = frozenset(),
) -> set[str]:
    """Los UUID de lo que acredita el egreso con el UUID `uuid_del_egreso`, lo que cuenta para su
    `resta_de`: lo que relaciona (`relaciona`), sin lo que relaciona con `SUSTITUCION` y no es
    una de las facturas `guardadas` en la app, ligadas o no (el egreso al que sustituye, esté
    subido o no). Si no le queda nada, hereda lo que acredita, con esta misma regla, el egreso al
    que sustituye, si ya se subió; y así por la cadena, sin volver a uno de `en_la_cadena`, los
    que ya heredan. Si lo que relaciona ese aún no se lee (no está en `relaciona`), lo anota en
    `sin_leer`."""
    suyas = relaciona[uuid_del_egreso]
    propias = {uuid for tipo, uuid in suyas if tipo != SUSTITUCION or uuid in guardadas}
    if propias:
        return propias
    en_la_cadena |= {uuid_del_egreso}
    heredadas: set[str] = set()
    for _, sustituido in suyas:  # solo le quedan los egresos a los que sustituye
        if sustituido in en_la_cadena:
            continue
        if sustituido in relaciona:
            heredadas |= _que_acredita(sustituido, relaciona, guardadas, sin_leer, en_la_cadena)
        else:
            sin_leer.add(sustituido)
    return heredadas


def _que_cuentan(comprobantes: list[Comprobante]) -> list[Comprobante]:
    """De las facturas ligadas y los egresos de un pedido, los que entran a sus sumas: de las
    facturas, las que son en pesos y siguen contando (`ya_no_cuenta`); de los egresos, los que
    tienen pedido del que restar (`resta_de`) y ningún motivo para no restar de él."""
    return [
        c
        for c in comprobantes
        if (
            c.resta_de is not None and _por_que_no_resta(c) is None
            if c.tipo == TipoDeComprobante.EGRESO
            else _cuenta(c)
        )
    ]


def _cuenta(factura: Comprobante) -> bool:
    """Una factura del pedido que entra a sus sumas: en pesos y sigue contando."""
    return factura.moneda == PESOS and not ya_no_cuenta(factura)


def _por_que_no_resta(egreso: Comprobante, ninguna_cuenta: bool | None = None) -> NoResta | None:
    """Por qué `egreso`, que tiene pedido del que restar (con `ninguna_cuenta` y `lo_sustituyen`, de
    `_con_el_pedido_del_que_restan`), no resta de lo facturado, o None si resta. El primer motivo
    que aplique, en el orden de `NoResta`: el SAT lo reporta cancelado, o no lo encuentra (uno sin
    consultar cuenta), otro egreso lo sustituye (aunque el SAT aún lo reporte vigente a él: alguno
    de los que van después de él en su cadena cuenta en el SAT), no es en pesos, o todas las
    facturas que acredita ya no cuentan (canceladas, no encontradas o sustituidas): restarlo
    dejaría lo facturado en negativo o por debajo de lo que sí cuenta (`CONTEXT.md`, Egreso). Uno
    que relaciona alguna factura que sí cuenta resta como cualquiera. Con `ninguna_cuenta`, ese en
    lugar del del egreso (con un conjunto supuesto de ligadas, `_como_quedaria`)."""
    if ninguna_cuenta is None:
        ninguna_cuenta = egreso.ninguna_cuenta
    if egreso.cancelado:
        return NoResta.CANCELADO
    if egreso.no_encontrado:
        return NoResta.NO_ENCONTRADO
    if egreso.lo_sustituyen:
        return NoResta.SUSTITUIDO
    if egreso.moneda != PESOS:
        return NoResta.OTRA_MONEDA
    if ninguna_cuenta:
        return NoResta.NINGUNA_CUENTA
    return None


def _facturado(comprobantes: list[Comprobante]) -> Decimal:
    """Lo que cada factura consume del pedido (`Comprobante.consume_del_pedido`, la misma regla
    de lo por facturar de `compras.por_pagar`) menos lo que resta cada egreso, con esa misma
    regla: su importe con IVA o, si es más, su total más lo retenido, que trae sus impuestos
    locales."""
    return sum((_con_signo(c, c.consume_del_pedido) for c in comprobantes), CERO)


def _con_signo(comprobante: Comprobante, monto: Decimal) -> Decimal:
    """Un egreso resta."""
    return -monto if comprobante.tipo == TipoDeComprobante.EGRESO else monto
