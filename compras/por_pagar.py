"""Lo por pagar de un pedido (ADR 0029): los saldos de sus facturas más lo por facturar. Es la
única lectura de lo que se le debe al proveedor: la leen los topes de un pago y su
rechazo (`compras.pagos`), el «por pagar» del pedido y de sus pagos, lo por pagar de Pagos y la
cifra del pendiente «Lo por pagar».

    de(pedido) -> PorPagar
    de_varios(pedidos, *, al=None) -> {pedido_pk: PorPagar}
                                                 # en un número fijo de consultas, sean cuantos
                                                 # sean; con `al`, como quedó al cierre de ese
                                                 # día (el pasivo del reporte de pagos)
    con_saldo(pedidos) -> QuerySet[Pedido]       # de `pedidos`, los que admiten pagos y tienen
                                                 # algo por pagar, para filtrar en la base
    con_algo_pagable(pedidos) -> QuerySet[Pedido]  # de esos, los que tienen algo que se puede
                                                 # pagar ya (sin lo facturado de más en espera)
    de_los_que_esperan(pedidos) -> {pedido_pk: PorPagar}  # la lectura de los que tienen
                                                 # facturado de más en espera de autorización
    de_los_que_deben(pedidos) -> {pedido_pk: PorPagar}  # la lectura de esos mismos, leídos una
                                                 # sola vez
    con_falta_por_facturar(pedidos) -> QuerySet[Pedido]  # de `pedidos`, los que pueden tener
                                                 # falta por facturar (`cuadre`): fuera, los ya
                                                 # facturados completos, sin leer sus renglones
    de_supuestos(pedido, supuestos, *, se_van=None) -> {llave: PorPagar}  # con cada conjunto
                                                 # supuesto de lo que contaría
                                                 # (`cuadre.como_quedarian`), sin lo que nombra
                                                 # a las facturas que se llevan sus pagos: el
                                                 # aviso de desligar una factura

Sus documentos, en el orden en que se les aplica lo pagado:

- **Factura**: cada una ligada al pedido que cuenta (la regla del cuadre: en pesos, ni cancelada, ni
  sustituida, ni de las que el SAT no encuentra), de la más antigua a la más nueva por su fecha (con
  su hora) y, en un empate, la que se subió primero. Cobra su total, que ya resta lo que la
  constructora le retiene, menos los egresos que la restan: cada egreso que resta del pedido
  (también la regla del cuadre: un egreso que acredita facturas de dos pedidos no resta de ninguno),
  del más antiguo al más reciente, se descuenta por su total de las facturas que acredita y cuentan,
  de la más antigua a la más nueva, sin dejar ninguna bajo cero; lo que sobra no baja nada más, y el
  cuadre lo sigue mostrando.
- **Por facturar**: lo que sigue pedido con IVA (`Pedido.total`, ya sin lo cerrado con faltante,
  lo devuelto ni lo cancelado) menos lo que consume cada una de sus facturas que cuentan
  (`Comprobante.consume_del_pedido`: su importe con IVA o, si es más, su total más lo retenido,
  que trae también los impuestos locales), sin restar egresos ni retenciones; solo cuando da más
  de cero. Una factura que rebasa lo que sigue pedido se debe completa, y lo por facturar no baja
  de cero.

Lo pagado al pedido son sus pagos sin factura y los renglones que nombran a sus facturas, también
los de una que ya no cuenta, ligada o no (`cuadre.pagos_de_varios`, que dice de qué pedido es cada
renglón; el de una factura sin liga que sí cuenta no es de ninguno). Cada renglón que nombra una
factura que cuenta se aplica a esa factura, hasta lo que cobra. Lo demás, la **bolsa del pedido**
(los pagos sin factura, lo que un renglón pagó de más a su factura y lo que nombra a una que ya no
cuenta), se aplica a lo que quede de esos documentos en ese orden, a cada uno hasta lo que cobra;
lo que aún sobra queda **a favor** del pedido: se muestra aparte y no compensa otro documento. El
saldo de todo el pedido es el mismo que si todo se aplicara en orden: cambia solo a qué factura le
toca lo pagado. Nada de esto se guarda: se lee, así que ligar, desligar, cancelar o sustituir una
factura, o que llegue después del pago, vuelve a aplicar lo pagado.

**Lo facturado de más** (`compras.facturado_de_mas`, que dice la regla): cuando lo facturado rebasa
el umbral de hoy de la obra y lo que sigue pedido, lo que sus facturas cobran por encima de lo
pedido y aún no se autoriza espera (`PorPagar.en_espera`, a lo más lo por pagar). Lo por pagar, el
saldo y lo a favor no cambian: lo que se le debe al proveedor se sigue viendo completo. Lo que se
puede pagar ya (`PorPagar.pagable`, el saldo menos lo que espera) es el tope de un pago y lo que se
propone. Los umbrales de los pedidos se leen en una consulta. Al cierre de un día no espera nada.

**Los dos topes de un pago**, cuando algo espera. De cada factura se paga su saldo menos lo que de
ella espera (`Documento.pagable`), y todo lo que un pago le pone al pedido, entre sus facturas y su
lo por facturar, no pasa de su saldo menos lo que espera (`PorPagar.pagable`). Hacen falta los dos.
Con solo el de la factura, pagada una completa, otra de fecha anterior que se liga después deja lo
de más en la ya pagada y saldría libre. Con solo el del pedido, la factura de más se podría pagar
primero y la espera caería en la que sí se pidió. `pagable_de` es lo que se puede pagar ya de un
documento, el menor de los dos: lo leen el tope de cada renglón de un pago y su rechazo
(`compras.pagos`), y `propuestas`, que reparte lo del pedido entre varios.

**Al cierre de un día** (`al`, el pasivo del reporte de pagos de Pagos): con lo que la app sabe
hoy, solo cuentan las facturas y los egresos de fecha hasta ese día (el día, en la hora de la app) y
los pagos de transferencias con fecha hasta ese día. Qué factura cuenta y qué egreso resta es lo de
hoy (una sustituta de después deja fuera a la que sustituye también antes); lo pedido es lo de hoy.
Si el pedido ya estaba emitido ese día lo decide quien lo pide.

`con_saldo` es la misma cuenta en la base, para la bandeja de pendientes, que cuenta los suyos en
una sola consulta. Los egresos solo bajan lo que cobran las facturas que acreditan, y ninguna baja
de cero. Así que la base decide sola a casi todos: con lo que cobran sin egresos descarta a los
pedidos sin nada por pagar, y a los que les queda algo aun sin contar sus facturas acreditadas
(las que algún egreso relaciona) los da por deudores, resten lo que resten sus egresos. Solo al
pedido cuyo saldo depende de sus egresos (lo pagado ya cubre lo demás) lo decide la lectura,
porque qué egreso resta (sus cadenas de sustituciones) y cuánto solo lo sabe el cuadre al leer.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal

from django.db.models import (
    DecimalField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce, Greatest, NullIf, Round
from django.utils import timezone

from compras import cuadre
from compras.models import (
    PEDIDOS_VIGENTES,
    CfdiRelacionado,
    Comprobante,
    Pedido,
    RenglonDePedido,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    TipoDeComprobante,
)

CERO = Decimal(0)
_SIN_PAGOS = cuadre.Pagado()
_DINERO = DecimalField(max_digits=24, decimal_places=4)


@dataclass(frozen=True)
class Documento:
    """Lo que el pedido le debe al proveedor por una de sus facturas que cuentan o, sin factura,
    por lo que sigue pedido sin facturar (lo por facturar)."""

    factura: Comprobante | None  # None: lo por facturar
    cobra: Decimal  # su total menos los egresos que la restan; o lo por facturar
    pagado: Decimal  # lo que le toca de lo pagado al pedido
    # Lo que de su saldo espera autorización: su parte de lo facturado de más (`DeMas.espera`), a lo
    # más su saldo. Cero si el pedido no tiene nada en espera; siempre, en lo por facturar.
    espera: Decimal = CERO

    @property
    def saldo(self) -> Decimal:
        return self.cobra - self.pagado

    @property
    def pagable(self) -> Decimal:
        """Su tope en un pago: su saldo menos lo que de él espera autorización. El del pedido
        (`PorPagar.pagable`) puede dejar menos."""
        return self.saldo - self.espera


@dataclass(frozen=True)
class DeMas:
    """Lo facturado de más de una factura del pedido (`compras.facturado_de_mas`): su parte de más
    (lo que de su consumo neto cae fuera de lo pedido, a lo más lo que cobra) y lo que de eso
    espera autorización (lo que pasa de lo ya autorizado de ella)."""

    factura: Comprobante
    de_mas: Decimal
    espera: Decimal


@dataclass(frozen=True)
class PorPagar:
    """Lo por pagar de un pedido: sus documentos, con lo que le toca a cada uno de lo pagado, y lo
    facturado de más que espera autorización."""

    pedido: Pedido
    # Sus facturas que cuentan, en el orden en que se les aplica lo pagado, y al final lo por
    # facturar, si lo hay.
    documentos: list[Documento]
    pagado: Decimal
    # Lo facturado de más, factura por factura en el mismo orden (vacío si lo facturado no rebasa
    # el umbral de la obra y lo pedido), y lo que de lo por pagar espera autorización.
    de_mas: tuple[DeMas, ...] = ()
    en_espera: Decimal = CERO
    # Los pk de quienes ligaron sus facturas ligadas, cuenten o no (la que ya no cuenta porque otra
    # la sustituye también la ligó alguien): no autorizan lo facturado de más
    # (`compras.facturado_de_mas.autores`). Vacío en una lectura supuesta (`de_supuestos`).
    ligaron: frozenset[int] = frozenset()

    @property
    def esperan(self) -> list[DeMas]:
        """Las facturas con algo que espera autorización; ninguna si no espera nada."""
        return [d for d in self.de_mas if d.espera > 0] if self.en_espera else []

    @property
    def pagable(self) -> Decimal:
        """Lo que se puede pagar ya: el saldo menos lo que espera autorización. Es el tope de todo
        lo que un pago le pone al pedido, y lo más que se propone."""
        return self.saldo - self.en_espera

    def pagable_de(self, documento: Documento, *, puesto: Decimal = CERO) -> Decimal:
        """Lo que se puede pagar ya de uno de sus documentos: el menor de los dos topes, el suyo y
        el del pedido, que baja con `puesto`, lo que el mismo pago ya le puso a otros de sus
        documentos. Cero si no se le puede pagar nada."""
        return max(min(documento.pagable, self.pagable - puesto), CERO)

    def propuestas(self, documentos: Iterable[Documento]) -> list[tuple[Documento, Decimal]]:
        """Lo que se propone pagar ya de cada uno de `documentos` (suyos), juntos: a cada uno, en
        el orden en que llegan, lo que se puede pagar ya de él, sin que entre todos pasen de lo
        que se puede pagar ya del pedido."""
        puesto, propuestas = CERO, []
        for documento in documentos:
            suyo = self.pagable_de(documento, puesto=puesto)
            puesto += suyo
            propuestas.append((documento, suyo))
        return propuestas

    def lo_detiene_el_pedido(self, documento: Documento) -> bool:
        """¿Hay algo de `documento` que se podría pagar por él y el tope del pedido lo detiene o
        lo limita? Con lo facturado de más de otra factura (de una ya pagada, por ejemplo), lo que
        se puede pagar ya del pedido no alcanza para lo de todos sus documentos."""
        return (
            self.en_espera > 0
            and documento.pagable > 0
            and sum((d.pagable for d in self.documentos), CERO) > self.pagable
        )

    @property
    def facturas(self) -> list[Documento]:
        return [d for d in self.documentos if d.factura is not None]

    @property
    def por_facturar(self) -> Documento | None:
        return next((d for d in self.documentos if d.factura is None), None)

    @property
    def por_pagar(self) -> Decimal:
        """La suma de lo que queda de cada documento."""
        return sum((d.saldo for d in self.documentos), CERO)

    @property
    def a_favor(self) -> Decimal:
        """Lo pagado que no le tocó a ningún documento."""
        return self.pagado - sum((d.pagado for d in self.documentos), CERO)

    @property
    def saldo(self) -> Decimal:
        """El por pagar de todo el pedido o, si se pagó de más, lo a favor en negativo. Los topes de
        un pago son otros: `Documento.pagable` y `pagable`."""
        return self.por_pagar - self.a_favor


def de(pedido: Pedido) -> PorPagar:
    """Sin precargarle nada a `pedido`: `Pedido.total` vuelve a leer sus renglones cada vez, así
    que quien lo sigue usando después de cambiarlos (regresar, cerrar con faltante) no lee los de
    antes."""
    return _de_varios([pedido])[pedido.pk]


def de_varios(pedidos, *, al: datetime.date | None = None) -> dict[int, PorPagar]:
    """Lo por pagar de cada uno de `pedidos`, por su pk: lo pagado, y sus facturas y sus egresos
    (`cuadre.que_cuentan`), en un número fijo de consultas sean cuantos sean, más una por cada
    eslabón de más de una cadena de egresos que se sustituyen (`cuadre.de_varios`). De una
    consulta precarga los renglones; una lista los trae precargados o los lee uno por uno. Con
    `al`, como quedó al cierre de ese día (ver arriba)."""
    if isinstance(pedidos, QuerySet):
        pedidos = pedidos.prefetch_related("renglones")
    return _de_varios(list(pedidos), al)


def _de_varios(pedidos: list[Pedido], al: datetime.date | None = None) -> dict[int, PorPagar]:
    if not pedidos:
        return {}
    pks = [p.pk for p in pedidos]
    pagado = cuadre.pagos_de_varios(pks, al)
    leido = cuadre.ligadas_y_que_cuentan(pks)
    que_cuentan = {pk: cuentan for pk, (_, cuentan) in leido.items()}
    ligaron = {
        pk: frozenset(f.decidida_por_id for f in ligadas if f.decidida_por_id is not None)
        for pk, (ligadas, _) in leido.items()
    }
    if al is not None:
        que_cuentan = {
            pk: [c for c in suyos if timezone.localdate(c.fecha_emision) <= al]
            for pk, suyos in que_cuentan.items()
        }
    # Al cierre de un día, todo lo que se debía: lo facturado de más no espera.
    umbrales = _umbrales(pks) if al is None else {}
    return {
        p.pk: replace(
            _de(p, que_cuentan.get(p.pk, []), pagado.get(p.pk, _SIN_PAGOS), umbrales.get(p.pk)),
            ligaron=ligaron.get(p.pk, frozenset()),
        )
        for p in pedidos
    }


def _umbrales(pks: list[int]) -> dict[int, Decimal]:
    """El umbral de autorización de hoy de la obra de cada pedido, en una consulta."""
    return dict(Pedido.objects.filter(pk__in=pks).values_list("pk", "obra__umbral_de_autorizacion"))


def de_supuestos(pedido: Pedido, supuestos: dict, *, se_van: dict | None = None) -> dict:
    """Lo por pagar de `pedido` con cada conjunto supuesto de lo que contaría, por su llave: sus
    facturas que contarían y sus egresos que restarían, cada egreso con `acredita`
    (`cuadre.ComoQuedaria.que_cuentan`), con lo pagado de hoy y la misma cuenta que lo de la
    base. `se_van`, por llave: las facturas (sus pk) que en ese supuesto dejan el pedido y se
    llevan sus pagos; lo que las nombra no entra a lo pagado del pedido (ni a la bolsa del pedido).
    No escribe nada: el aviso de desligar una factura dice así cómo quedaría lo pagado. Una
    consulta, la de lo pagado."""
    pagado = cuadre.pagos_de_varios([pedido.pk]).get(pedido.pk, _SIN_PAGOS)
    umbral = _umbrales([pedido.pk]).get(pedido.pk)
    se_van = se_van or {}
    return {
        llave: _de(pedido, que_cuentan, pagado.sin(se_van.get(llave, ())), umbral)
        for llave, que_cuentan in supuestos.items()
    }


def con_saldo(pedidos: QuerySet[Pedido]) -> QuerySet[Pedido]:
    """De `pedidos`, los que admiten pagos (con folio y vigentes, como `pagos.admite_pagos`) y
    tienen algo por pagar (`PorPagar.por_pagar` > 0), como consulta para filtrar: los que decide
    la base y los que decide la lectura (ver arriba). Una consulta, la de los pedidos cuyo saldo
    depende de sus egresos; si los hay, también las de su lectura (`de_varios`), las mismas sean
    cuantos sean."""
    con_algo = _con_algo_sin_egresos(pedidos).annotate(
        acreditado=_de_sus_facturas(F("total"), _ACREDITADA)
    )
    # Lo que cobra una factura acreditada no baja de cero: con algo por pagar sin contarlas, debe.
    debe_sin_ellas = Q(sin_egresos__gt=F("acreditado"))
    deben = [
        pk for pk, suyo in de_varios(con_algo.exclude(debe_sin_ellas)).items() if suyo.por_pagar > 0
    ]
    return con_algo.filter(debe_sin_ellas | Q(pk__in=deben))


def con_algo_pagable(pedidos: QuerySet[Pedido]) -> QuerySet[Pedido]:
    """De los de `con_saldo`, los que tienen algo que se puede pagar ya (`PorPagar.pagable`): fuera
    queda el pedido cuyo saldo espera completo la autorización de lo facturado de más. La base
    marca a los candidatos (`_con_algo_de_mas`) y la lectura decide; no cambia `con_saldo`, que
    también arma el filtro de empresas de Pagos y ahí se debe ver lo que se debe."""
    deben = con_saldo(pedidos)
    sin_pagable = [
        pk for pk, suyo in de_varios(_con_algo_de_mas(deben)).items() if suyo.pagable <= 0
    ]
    return deben.exclude(pk__in=sin_pagable)


def de_los_que_esperan(pedidos: QuerySet[Pedido]) -> dict[int, PorPagar]:
    """La lectura de los de `pedidos` que admiten pagos y tienen facturado de más que espera
    autorización, por su pk: la base marca a los candidatos (`_con_algo_de_mas`) y la lectura
    decide. Las consultas de `de_varios`."""
    lecturas = de_varios(
        _con_algo_de_mas(pedidos.filter(numero__isnull=False, estado__in=PEDIDOS_VIGENTES))
    )
    return {pk: suyo for pk, suyo in lecturas.items() if suyo.en_espera}


def _con_algo_de_mas(pedidos: QuerySet[Pedido]) -> QuerySet[Pedido]:
    """De `pedidos`, los candidatos a tener facturado de más: lo que consumen sus facturas que
    cuentan, sin restar egresos, rebasa lo que sigue pedido y el umbral de su obra. Lo facturado
    (con egresos) nunca pasa de eso, así que fuera de ellos ninguno lo tiene; la regla completa la
    decide la lectura (`_de_mas`), que no se repite aquí."""
    return pedidos.annotate(
        consumido=_de_sus_facturas(Comprobante.consume_del_pedido_en_la_base()),
        sigue=_lo_que_sigue_pedido(),
    ).filter(Q(consumido__gt=F("sigue")), Q(consumido__gt=F("obra__umbral_de_autorizacion")))


def con_falta_por_facturar(pedidos: QuerySet[Pedido]) -> QuerySet[Pedido]:
    """De `pedidos`, los candidatos a tener falta por facturar (`cuadre.Queda.FALTA`), para no
    leer los renglones de los demás: la base descarta el pedido si lo que consumen sus facturas que
    cuentan llega a lo que sigue pedido, con el peso de tolerancia (`cuadre.UN_PESO`). No descarta
    el que tenga ligada una factura que algún egreso guardado relaciona, cuente o no y en la moneda
    que sea: si ese egreso resta lo decide el cuadre. La falta y si sale las dice la lectura
    (`cuadre.faltas_por_facturar` y `cuadre.como_queda`), que no se repite aquí."""
    puede_restarle = Exists(
        Comprobante.objects.filter(
            _ACREDITADA, pedido=OuterRef("pk"), situacion=SituacionDeLaFactura.LIGADA
        )
    )
    return pedidos.alias(
        consumido=_de_sus_facturas(Comprobante.consume_del_pedido_en_la_base()),
        sigue=_lo_que_sigue_pedido(),
    ).filter(Q(sigue__gt=F("consumido") + cuadre.UN_PESO) | Q(puede_restarle))


def de_los_que_deben(pedidos: QuerySet[Pedido]) -> dict[int, PorPagar]:
    """La lectura de los de `pedidos` que admiten pagos y tienen algo por pagar (los de
    `con_saldo`), por su pk y en el orden de `pedidos`, leídos una sola vez: la base descarta a
    los que no deben nada ni sin egresos, y de los demás quedan los que la lectura dice que deben.
    Las consultas de `de_varios`."""
    lecturas = de_varios(_con_algo_sin_egresos(pedidos))
    return {pk: suyo for pk, suyo in lecturas.items() if suyo.por_pagar > 0}


def _de(
    pedido: Pedido,
    que_cuentan: list[Comprobante],
    pagado: cuadre.Pagado,
    umbral: Decimal | None,
) -> PorPagar:
    """Sus documentos, con lo que cobra cada uno, lo que le toca de `pagado` y lo que de él espera
    autorización, con lo facturado de más contra `umbral` (el de su obra; None, al cierre de un
    día: no espera nada). `que_cuentan`: sus facturas que cuentan y sus egresos que restan, del
    más antiguo al más reciente, con `acredita` (`cuadre.que_cuentan`)."""
    facturas = sorted(
        (c for c in que_cuentan if c.tipo == TipoDeComprobante.FACTURA),
        key=lambda f: (f.fecha_emision, f.subido_en, f.pk),
    )
    egresos = [c for c in que_cuentan if c.tipo == TipoDeComprobante.EGRESO]
    cobra = _menos_sus_egresos(
        facturas, egresos, {f.pk: f.total for f in facturas}, {e.pk: e.total for e in egresos}
    )
    por_cobrar = [(f, cobra[f.pk]) for f in facturas]
    por_facturar = pedido.total - sum((f.consume_del_pedido for f in facturas), CERO)
    if por_facturar > 0:
        por_cobrar.append((None, por_facturar))
    # Primero, a cada factura lo que la nombra, hasta lo que cobra.
    a_su_factura = {f.pk: min(pagado.por_factura.get(f.pk, CERO), cobra[f.pk]) for f in facturas}
    # Lo demás, la bolsa del pedido, a lo que quede de cada documento, en orden.
    documentos, bolsa_del_pedido = [], pagado.total - sum(a_su_factura.values(), CERO)
    for factura, monto in por_cobrar:
        directo = a_su_factura[factura.pk] if factura else CERO
        de_la_bolsa_del_pedido = min(bolsa_del_pedido, monto - directo)
        documentos.append(Documento(factura, monto, directo + de_la_bolsa_del_pedido))
        bolsa_del_pedido -= de_la_bolsa_del_pedido
    sin_espera = PorPagar(pedido, documentos, pagado.total)
    de_mas = _de_mas(pedido, facturas, egresos, cobra, umbral)
    if not de_mas:
        return sin_espera
    suma = sum((d.espera for d in de_mas), CERO)
    en_espera = CERO if suma <= cuadre.UN_PESO else max(min(suma, sin_espera.por_pagar), CERO)
    if en_espera:
        espera = {d.factura.pk: d.espera for d in de_mas}
        documentos = [
            replace(d, espera=min(espera[d.factura.pk], d.saldo)) if d.factura else d
            for d in documentos
        ]
    return PorPagar(pedido, documentos, pagado.total, tuple(de_mas), en_espera)


def _menos_sus_egresos(
    facturas: list[Comprobante],
    egresos: list[Comprobante],
    montos: dict[int, Decimal],
    restan: dict[int, Decimal],
) -> dict[int, Decimal]:
    """`montos` de cada factura (por pk) menos lo que le toca de lo que resta cada egreso que la
    acredita (`restan`, por pk del egreso: la misma cifra que `montos`, del egreso): cada
    egreso, del más antiguo al más reciente, se descuenta de las facturas que acredita, de la más
    antigua a la más nueva, sin dejar ninguna bajo cero."""
    montos = dict(montos)
    for egreso in egresos:
        falta = restan[egreso.pk]
        for factura in (f for f in facturas if f.uuid in egreso.acredita):
            resta = min(falta, montos[factura.pk])
            montos[factura.pk] -= resta
            falta -= resta
    return montos


def _de_mas(
    pedido: Pedido,
    facturas: list[Comprobante],
    egresos: list[Comprobante],
    cobra: dict[int, Decimal],
    umbral: Decimal | None,
) -> list[DeMas]:
    """Lo facturado de más de cada factura (`compras.facturado_de_mas`): solo si lo facturado (lo
    que consumen sus facturas menos lo que consumen sus egresos, como `cuadre.Cuadre.facturado`)
    rebasa el umbral y lo que sigue pedido. Lo pedido se llena con las facturas más antiguas, con
    su consumo neto (sin lo que les restan sus egresos, repartido como lo que cobran); la parte de
    más de cada una es lo que de su consumo neto cae fuera, a lo más lo que cobra, y espera lo que
    pase de lo que ya se le autorizó, si aún vale (`_autorizado`)."""
    if umbral is None or not facturas:
        return []
    facturado = sum((f.consume_del_pedido for f in facturas), CERO) - sum(
        (e.consume_del_pedido for e in egresos), CERO
    )
    pedido_hoy = pedido.total
    if not (facturado > umbral and facturado > pedido_hoy):
        return []
    neto = _menos_sus_egresos(
        facturas,
        egresos,
        {f.pk: f.consume_del_pedido for f in facturas},
        {e.pk: e.consume_del_pedido for e in egresos},
    )
    cuentan = {f.pk for f in facturas}
    lo_pedido, de_mas = max(pedido_hoy, CERO), []
    for factura in facturas:
        cubre = min(neto[factura.pk], lo_pedido)
        lo_pedido -= cubre
        suya = max(min(neto[factura.pk] - cubre, cobra[factura.pk]), CERO)
        de_mas.append(DeMas(factura, suya, max(suya - _autorizado(factura, cuentan), CERO)))
    return de_mas


def _autorizado(factura: Comprobante, cuentan: set[int]) -> Decimal:
    """Lo facturado de más que se le autorizó a `factura` y sigue valiendo. Vale mientras sigan
    contando (`cuentan`, los pk de las que cuentan hoy en el pedido) todas las que contaban al
    autorizar (`Comprobante.de_mas_autorizado_con`): lo que se vio de más era con ellas. Si una se
    desligó, se canceló, se sustituyó o el SAT no la encuentra, no vale nada, hasta que esa misma
    vuelva a contar; una de más, o un egreso, no la acaba."""
    if factura.de_mas_autorizado is None or factura.de_mas_autorizado_con is None:
        return CERO
    return factura.de_mas_autorizado if cuentan.issuperset(factura.de_mas_autorizado_con) else CERO


# La misma cuenta en la base, sin egresos.

# Sobre `Comprobante`: la factura que algún egreso guardado relaciona, con cualquier relación. Solo
# de esas puede bajar un egreso lo que cobran: lo que acredita, o lo que hereda del egreso al que
# sustituye, sale de lo que relaciona un egreso guardado (`cuadre`).
_ACREDITADA = Exists(
    CfdiRelacionado.objects.filter(
        comprobante__tipo=TipoDeComprobante.EGRESO, uuid=OuterRef("uuid")
    )
)


def _con_algo_sin_egresos(pedidos: QuerySet[Pedido]) -> QuerySet[Pedido]:
    """De `pedidos`, los que admiten pagos y tendrían algo por pagar si ningún egreso restara,
    anotados con eso (`sin_egresos`): fuera de ellos ninguno debe."""
    return (
        pedidos.filter(numero__isnull=False, estado__in=PEDIDOS_VIGENTES)
        .annotate(sin_egresos=_sin_egresos())
        .filter(sin_egresos__gt=0)
    )


def _sin_egresos():
    """Lo por pagar de cada pedido de una consulta como si ningún egreso restara: lo que cobran
    sus facturas que cuentan, sin egresos, más lo por facturar, menos lo pagado: la suma de sus
    renglones (`cuadre.renglones_en_la_base`). Negativo, a favor."""
    consumido = _de_sus_facturas(Comprobante.consume_del_pedido_en_la_base())
    por_facturar = Greatest(_lo_que_sigue_pedido() - consumido, Value(CERO))
    por_pagar = _de_sus_facturas(F("total")) + por_facturar
    for renglones in cuadre.renglones_en_la_base():
        por_pagar -= _suma(renglones)
    return ExpressionWrapper(por_pagar, output_field=_DINERO)


def _suma(renglones: QuerySet[RenglonDeTransferencia]) -> Coalesce:
    """La suma de lo de `renglones` (una subconsulta), o cero."""
    suma = (
        renglones.order_by()
        .annotate(uno=Value(1))
        .values("uno")
        .annotate(suma=Sum("monto"))
        .values("suma")
    )
    return Coalesce(Subquery(suma), Value(CERO), output_field=_DINERO)


def _de_sus_facturas(campo, solo: Exists | None = None) -> Coalesce:
    """La suma de `campo` de las facturas que cuentan del pedido (`cuadre`: ligadas a él, en
    pesos, ni canceladas, ni sustituidas, ni de las que el SAT no encuentra), o cero; con `solo`, de
    las que lo cumplen."""
    que_cuentan = Comprobante.objects.filter(
        pedido=OuterRef("pk"), situacion=SituacionDeLaFactura.LIGADA, moneda=cuadre.PESOS
    ).exclude(cuadre.ya_no_cuentan())
    if solo is not None:
        que_cuentan = que_cuentan.filter(solo)
    suma = que_cuentan.values("pedido").annotate(suma=Sum(campo)).values("suma")
    return Coalesce(Subquery(suma), Value(CERO), output_field=_DINERO)


def _lo_que_sigue_pedido() -> Coalesce:
    """`Pedido.total` en la base: por renglón, el subtotal de lo que sigue pedido a centavos y su
    IVA a centavos; más el ajuste de IVA que le toca a ese IVA calculado
    (`Pedido.ajuste_de_iva_para`: el ajuste × el IVA calculado de lo que sigue pedido ÷ el de lo
    pedido al crearlo, a centavos; sin IVA al crearlo, cero). ROUND de Postgres redondea la mitad
    lejos del cero, como HALF_UP también en los negativos. Lo comparan con `Pedido.total` las
    pruebas del redondeo y del ajuste de IVA de lo por pagar en `config/tests/test_pendientes.py`, y
    con la lectura, las de `con_saldo` en `compras/tests/test_lo_por_pagar_del_pedido.py`."""

    def al_centavo(expresion):
        return Round(ExpressionWrapper(expresion, output_field=_DINERO), 2)

    def iva_de(sin_iva):
        return al_centavo(sin_iva * F("tasa_de_iva") / Value(100))

    ajuste_de_iva = al_centavo(
        OuterRef("ajuste_de_iva") * Sum("iva_calculado") / NullIf(Sum("iva_al_crearlo"), CERO)
    )
    importe = (
        RenglonDePedido.objects.filter(pedido=OuterRef("pk"))
        .annotate(
            sigue=al_centavo((F("cantidad") - F("regresada")) * F("precio")),
            al_crearlo=al_centavo(F("cantidad") * F("precio")),
        )
        .annotate(iva_calculado=iva_de(F("sigue")), iva_al_crearlo=iva_de(F("al_crearlo")))
        .values("pedido")
        .annotate(
            suma=ExpressionWrapper(
                Sum(F("sigue") + F("iva_calculado")) + Coalesce(ajuste_de_iva, Value(CERO)),
                output_field=_DINERO,
            )
        )
        .values("suma")
    )
    return Coalesce(Subquery(importe), Value(CERO), output_field=_DINERO)
