"""Lo por pagar de un pedido (ADR 0029): los saldos de sus facturas más lo por facturar. Es la
única lectura de lo que se le debe al proveedor: la leen el tope de cada renglón de un pago y su
rechazo (`compras.pagos`), el «por pagar» del pedido y de sus pagos, lo por pagar de Pagos y la
cifra del pendiente «Lo por pagar».

    de(pedido) -> PorPagar
    de_varios(pedidos, *, al=None) -> {pedido_pk: PorPagar}
                                                 # en un número fijo de consultas, sean cuantos
                                                 # sean; con `al`, como quedó al cierre de ese
                                                 # día (el pasivo del reporte de pagos)
    con_saldo(pedidos) -> QuerySet[Pedido]       # de `pedidos`, los que admiten pagos y tienen
                                                 # algo por pagar, para filtrar en la base
    de_los_que_deben(pedidos) -> {pedido_pk: PorPagar}  # la lectura de esos mismos, leídos una
                                                 # sola vez
    de_supuestos(pedido, supuestos, *, se_van=None) -> {llave: PorPagar}  # con cada conjunto
                                                 # supuesto de lo que contaría
                                                 # (`cuadre.como_quedarian`), sin lo que nombra
                                                 # a las facturas que se llevan sus pagos: el
                                                 # aviso de desligar una factura

Sus documentos, en el orden en que se les aplica lo pagado:

- **Factura**: cada una ligada al pedido que cuenta (la regla del cuadre: en pesos, ni cancelada
  ni sustituida), de la más antigua a la más nueva por su fecha (con su hora) y, en un empate, la
  que se subió primero. Cobra su total, que ya resta lo que la constructora le retiene, menos los
  egresos que la restan: cada egreso que resta del pedido (también la regla del cuadre: un egreso
  que acredita facturas de dos pedidos no resta de ninguno), del más antiguo al más reciente, se
  descuenta por su total de las facturas que acredita y cuentan, de la más antigua a la más nueva,
  sin dejar ninguna bajo cero; lo que sobra no baja nada más, y el cuadre lo sigue mostrando.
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
from dataclasses import dataclass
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

    @property
    def saldo(self) -> Decimal:
        return self.cobra - self.pagado


@dataclass(frozen=True)
class PorPagar:
    """Lo por pagar de un pedido: sus documentos, con lo que le toca a cada uno de lo pagado."""

    pedido: Pedido
    # Sus facturas que cuentan, en el orden en que se les aplica lo pagado, y al final lo por
    # facturar, si lo hay.
    documentos: list[Documento]
    pagado: Decimal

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
        """El por pagar de todo el pedido o, si se pagó de más, lo a favor en negativo. El tope de
        un pago no es este: es el de cada renglón, el saldo de su documento."""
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
    que_cuentan = cuadre.que_cuentan(pks)
    if al is not None:
        que_cuentan = {
            pk: [c for c in suyos if timezone.localdate(c.fecha_emision) <= al]
            for pk, suyos in que_cuentan.items()
        }
    return {p.pk: _de(p, que_cuentan.get(p.pk, []), pagado.get(p.pk, _SIN_PAGOS)) for p in pedidos}


def de_supuestos(pedido: Pedido, supuestos: dict, *, se_van: dict | None = None) -> dict:
    """Lo por pagar de `pedido` con cada conjunto supuesto de lo que contaría, por su llave: sus
    facturas que contarían y sus egresos que restarían, cada egreso con `acredita`
    (`cuadre.ComoQuedaria.que_cuentan`), con lo pagado de hoy y la misma cuenta que lo de la
    base. `se_van`, por llave: las facturas (sus pk) que en ese supuesto dejan el pedido y se
    llevan sus pagos; lo que las nombra no entra a lo pagado del pedido (ni a la bolsa del pedido).
    No escribe nada: el aviso de desligar una factura dice así cómo quedaría lo pagado. Una
    consulta, la de lo pagado."""
    pagado = cuadre.pagos_de_varios([pedido.pk]).get(pedido.pk, _SIN_PAGOS)
    se_van = se_van or {}
    return {
        llave: _de(pedido, que_cuentan, pagado.sin(se_van.get(llave, ())))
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


def de_los_que_deben(pedidos: QuerySet[Pedido]) -> dict[int, PorPagar]:
    """La lectura de los de `pedidos` que admiten pagos y tienen algo por pagar (los de
    `con_saldo`), por su pk y en el orden de `pedidos`, leídos una sola vez: la base descarta a
    los que no deben nada ni sin egresos, y de los demás quedan los que la lectura dice que deben.
    Las consultas de `de_varios`."""
    lecturas = de_varios(_con_algo_sin_egresos(pedidos))
    return {pk: suyo for pk, suyo in lecturas.items() if suyo.por_pagar > 0}


def _de(pedido: Pedido, que_cuentan: list[Comprobante], pagado: cuadre.Pagado) -> PorPagar:
    """Sus documentos, con lo que cobra cada uno y lo que le toca de `pagado`. `que_cuentan`: sus
    facturas que cuentan y sus egresos que restan, del más antiguo al más reciente, con
    `acredita` (`cuadre.que_cuentan`)."""
    facturas = sorted(
        (c for c in que_cuentan if c.tipo == TipoDeComprobante.FACTURA),
        key=lambda f: (f.fecha_emision, f.subido_en, f.pk),
    )
    cobra = {f.pk: f.total for f in facturas}
    for egreso in (c for c in que_cuentan if c.tipo == TipoDeComprobante.EGRESO):
        falta = egreso.total
        for factura in (f for f in facturas if f.uuid in egreso.acredita):
            resta = min(falta, cobra[factura.pk])
            cobra[factura.pk] -= resta
            falta -= resta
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
    return PorPagar(pedido, documentos, pagado.total)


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
    pesos, ni canceladas ni sustituidas), o cero; con `solo`, de las que lo cumplen."""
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
