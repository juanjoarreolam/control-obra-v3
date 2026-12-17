"""El cuadre de un pedido: sus cuatro cifras, en dinero con IVA, lado a lado, y las diferencias
que valen la pena.

    de(pedido) -> Cuadre
    de_varios(pedidos) -> {pedido_pk: Cuadre}    # en un número fijo de consultas, sean cuantos
                                                 # sean (el cuadre de los pedidos de la obra)
    que_cuentan(pedidos) -> {pedido_pk: [Comprobante]}  # sus facturas que cuentan y sus egresos
                                                 # que restan, cada egreso con `acredita` (lo
                                                 # por pagar, `compras.por_pagar`)
    pagado_de_varios(pedidos) -> {pedido_pk: Decimal}   # los que tienen pagos, en una consulta
    ligadas(pedido) -> [Comprobante]             # sus facturas, sin cifras, cada una con
                                                 # `sustituida`
    de_los_que_depende(pedido) -> [Comprobante]  # los comprobantes de los que dependen sus
                                                 # cifras, sin calcularlas (su «Revisar estatus
                                                 # en el SAT»)
    facturado(pedidos) -> {pedido_pk: Decimal}   # `Cuadre.facturado` de varios, en un número
                                                 # fijo de consultas (los pedidos propuestos de
                                                 # una factura)
    de_su_pedido(egresos) -> {egreso_pk: DeSuPedido}  # los que son de un pedido, con por qué
                                                 # no restan, como en su bloque (la pestaña de
                                                 # egresos de la bandeja de facturas)
    con_sustituta(facturas) -> [Comprobante]     # ligadas o no, cada una con `sustituida_por`
                                                 # (la bandeja y ligar)
    sustituida() -> Exists                       # lo mismo, para filtrar
    ya_no_cuenta(factura) -> bool                # cancelada o sustituida: ni cuenta ni se liga
    ya_no_cuentan() -> Q                         # lo mismo, para filtrar (la cuenta del menú)
    cadena(factura) -> [Comprobante]             # las otras de su cadena de sustituciones, en
                                                 # los dos sentidos (revisar su estatus)

| Cifra     | Cómo sale                                                                         |
|-----------|-----------------------------------------------------------------------------------|
| Pedido    | Su total con IVA y el ajuste de IVA que le toca, de lo que sigue pedido           |
|           | (`Pedido.total`)                                                                  |
| Recibido  | Por renglón: (recibido - devuelto al proveedor) × precio, al centavo, más su IVA  |
|           | al centavo; cuenta la bolsa, lo directo al frente y lo que llegó de más. Más el   |
|           | ajuste de IVA en proporción al IVA calculado de eso, sin tope: lo que llegó de    |
|           | más lleva más que el ajuste completo, y un pedido recibido completo cuadra contra |
|           | lo pedido (`Pedido.con_iva_de`)                                                   |
| Facturado | El importe con IVA de sus facturas que cuentan, menos el de sus egresos que restan|
| Pagado    | La suma de sus pagos                                                              |

La falta por facturar (`Cuadre.falta_por_facturar`, la de «Ligar facturas al pedido») es lo pedido
menos lo facturado: ya resta los egresos que restan y puede ser negativa. No es lo por facturar de
lo por pagar (`compras.por_pagar`), que no resta egresos ni baja de cero.

Qué cuenta lo decide solo `_que_cuentan`: una factura ligada, en pesos, que sigue contando
(`ya_no_cuenta`: el SAT no la reporta cancelada y ninguna otra factura no cancelada la
sustituye, la relaciona con `SUSTITUCION`, aunque el SAT aún la reporte vigente; la misma regla
dice si una por ligar aún se liga); y un egreso cuyas facturas acreditadas (`_que_acredita`), con
cualquier tipo de relación, están todas ligadas a un mismo pedido (su `resta_de`) y que no tiene
motivo para no restar de él (`_por_que_no_resta`, que es también lo que el bloque «Cuadre» dice de
cada uno: `Cuadre.egresos_y_por_que_no_restan`). Un egreso que sustituye a otro egreso (lo
relaciona con `SUSTITUCION`) acredita lo que acreditaba aquel: las facturas que relaciona, sin
contar al que sustituye, esté subido o no, o, si solo relaciona a ese, las que acreditaba aquel, si
ya se subió, y así por la cadena; y el sustituido deja de restar aunque el SAT aún lo reporte
vigente y aunque el que lo sustituye no reste (en dólares, por ejemplo), mientras alguno de los que
van después de él en la cadena (el que lo sustituye, el que sustituye a ese, y así) no esté
cancelado: si el SAT los cancela a todos, vuelve a restar. Una sin consultar en el SAT cuenta como
vigente. Un egreso que relaciona una factura sin ligar, sin subir o de otro pedido no resta de
ninguno: solo se muestra en la bandeja.
Ni lo sustituido ni lo que resta se guarda: sale de los CFDI relacionados al leer, sin importar en
qué orden se subieron.

Contra el pedido y lo recibido va el importe con IVA de las facturas y los egresos; contra los
pagos, el total de sus CFDI, que ya resta lo retenido. Marca tres diferencias, cada una en un
solo sentido y con su monto: lo facturado sobre el pedido, lo facturado sobre lo recibido y lo
pagado sobre lo facturado; hasta `UN_PESO` no se marca. Un pedido sin facturas que cuenten está
«sin factura» y no marca nada. Una factura o un egreso en otra moneda, o cancelados, se listan,
pero no entran a las sumas ni se comparan.

Se calcula al leer; no se guarda. Solo informa: no bloquea nada, no avisa ni crea pendientes.
Quién lo ve lo decide la vista: quien ve costos en la obra del pedido.
"""

import datetime
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db import models
from django.db.models import Exists, OuterRef, Q, Sum, prefetch_related_objects

from cfdi import estatus
from compras import recepciones
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    Pago,
    Pedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)

CERO = Decimal(0)

# Hasta un peso, dos cifras se dan por iguales: no se marca la diferencia.
UN_PESO = Decimal("1.00")

# Solo las facturas en pesos entran a las sumas.
PESOS = "MXN"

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
    SUSTITUIDO = "sustituido", "no resta: lo sustituye otro egreso"
    OTRA_MONEDA = "otra_moneda", "no resta: no es en pesos"
    NINGUNA_CUENTA = "ninguna_cuenta", "no resta: acredita facturas que ya no cuentan"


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
        """El importe con IVA de las facturas que cuentan menos el de los egresos que restan: va
        contra el pedido y lo recibido."""
        return _importe_con_iva(self.que_cuentan)

    @property
    def falta_por_facturar(self) -> Decimal:
        """Su total con IVA (de lo que sigue pedido) menos lo facturado, que ya resta los egresos
        que restan: lo que la pantalla «Ligar facturas al pedido» dice que le falta. Negativa,
        lo facturado lo rebasa. No es lo por facturar de lo por pagar (`compras.por_pagar`), que
        no resta egresos ni baja de cero."""
        return self.pedido - self.facturado

    @property
    def lo_que_restan_los_egresos(self) -> Decimal:
        """El importe con IVA de sus egresos que restan, sin signo: lo que bajan lo facturado."""
        return sum((e.importe_con_iva for e in self.egresos_que_restan), CERO)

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


def ligadas(pedido: Pedido) -> list[Comprobante]:
    """Sus facturas ligadas (las de `Cuadre.facturas`, con `sustituida`), sin calcular el cuadre:
    para quien no lee importes."""
    return list(_ligadas([pedido]))


def de_los_que_depende(pedido: Pedido) -> list[Comprobante]:
    """Los comprobantes de los que dependen las cifras de `pedido`, sin calcular lo recibido ni lo
    pagado: los que consulta su «Revisar estatus en el SAT». Cada uno una vez, por fecha de
    emisión, con su empresa:

    - sus ligadas;
    - las facturas guardadas que sustituyen a una de ellas y que la app no tiene por canceladas
      (`_sustituciones`), ligadas o no: de ellas depende que la ligada cuente;
    - sus egresos (los de `Cuadre.egresos`) y, de cada uno, los que van después de él en su
      cadena de sustituciones (`lo_siguen`), aunque resten de otro pedido o de ninguno y aunque
      estén cancelados: de ellos depende que el sustituido reste;
    - y todo egreso que relaciona una de sus ligadas, aunque no reste de él (el que acredita
      facturas de dos pedidos).

    Dos consultas, más las de `_egresos_por_pedido`."""
    suyas = ligadas(pedido)
    egresos = _egresos_por_pedido([pedido.pk])[pedido.pk]
    del_bloque = {e.pk for e in egresos} | {pk for e in egresos for pk in e.lo_siguen}
    uuids = [f.uuid for f in suyas]
    sustitutas = Q(pk__in=_sustituciones().filter(uuid__in=uuids).values("comprobante"))
    relacionan = Q(tipo=TipoDeComprobante.EGRESO, relacionados__uuid__in=uuids)
    return list(
        Comprobante.objects.filter(
            Q(pk__in={f.pk for f in suyas} | del_bloque) | sustitutas | relacionan
        )
        .distinct()
        .select_related("empresa")
        .order_by("fecha_emision", "pk")
    )


def facturado(pedidos) -> dict[int, Decimal]:
    """Lo facturado de cada uno de `pedidos` (o sus pk) que tenga facturas ligadas."""
    return {pk: _importe_con_iva(suyos) for pk, suyos in que_cuentan(pedidos).items()}


def que_cuentan(pedidos) -> dict[int, list[Comprobante]]:
    """De cada uno de `pedidos` (o sus pk) que tenga facturas ligadas, las que cuentan y los
    egresos que restan de él (`Cuadre.que_cuentan`), cada uno de los dos de los más antiguos a los
    más recientes, y cada egreso con `acredita`: los UUID de lo que acredita (`_que_acredita`).
    Las consultas de `_ligadas_por_pedido` y `_egresos_por_pedido`."""
    egresos = _egresos_por_pedido(pedidos)
    return {
        pk: _que_cuentan(suyas + egresos[pk]) for pk, suyas in _ligadas_por_pedido(pedidos).items()
    }


def pagado_de_varios(pedidos, al: datetime.date | None = None) -> dict[int, Decimal]:
    """Lo pagado (`Pago`) de cada uno de `pedidos` (o sus pk) que tenga pagos, en una consulta;
    con `al`, solo los pagos con fecha hasta ese día."""
    pagos = Pago.objects.filter(pedido__in=pedidos)
    if al is not None:
        pagos = pagos.filter(fecha__lte=al)
    return dict(
        pagos.values("pedido").annotate(suma=Sum("monto")).order_by().values_list("pedido", "suma")
    )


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


def sustituida() -> Exists:
    """Para filtrar o anotar facturas: está sustituida (ver `_sustituciones`)."""
    return Exists(_sustituciones().filter(uuid=OuterRef("uuid")))


def ya_no_cuentan() -> Q:
    """`ya_no_cuenta`, para filtrar: cancelada en el SAT (como `Comprobante.cancelado`) o
    sustituida."""
    return Q(estado=estatus.CANCELADO) | Q(sustituida())


def con_sustituta(facturas) -> list[Comprobante]:
    """`facturas`, ligadas o no, cada una con `sustituida_por`: la factura que la sustituye (ver
    `_sustituciones`; si son varias, la más reciente), o None; y con `sustituida`, si la hay.
    Una consulta, para todas."""
    facturas = list(facturas)
    sustitutas: dict[str, Comprobante] = {}
    for relacion in (
        _sustituciones()
        .filter(uuid__in=[f.uuid for f in facturas])
        .select_related("comprobante")
        .order_by("comprobante__fecha_emision", "comprobante__pk")
    ):
        sustitutas[relacion.uuid] = relacion.comprobante  # la más reciente se queda
    for factura in facturas:
        factura.sustituida_por = sustitutas.get(factura.uuid)
        factura.sustituida = factura.sustituida_por is not None
    return facturas


def ya_no_cuenta(factura: Comprobante) -> bool:
    """Cancelada en el SAT o sustituida por otra (con `sustituida`): deja de contar y ya no se
    liga, esté ligada o por ligar."""
    return factura.cancelado or factura.sustituida


def cadena(factura: Comprobante) -> list[Comprobante]:
    """Las otras facturas de la cadena de sustituciones de `factura`, con su empresa, por fecha de
    emisión: las guardadas que ella relaciona con `SUSTITUCION` y las que así la relacionan, y así
    en los dos sentidos, sin volver a una ya vista (lo que relacionan llega de fuera y puede dar la
    vuelta); canceladas o no, en cualquier situación. Una que no se ha subido no la continúa. Qué
    está sustituida no lo dice esto, sino `_sustituciones`. Dos consultas por eslabón, y una más."""
    guardadas = Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA)
    vistas = sin_leer = {factura.uuid}
    while sin_leer:
        vecinas = {
            uuid
            for par in CfdiRelacionado.objects.filter(
                Q(comprobante__uuid__in=sin_leer) | Q(uuid__in=sin_leer),
                tipo_relacion=SUSTITUCION,
                comprobante__tipo=TipoDeComprobante.FACTURA,
            ).values_list("comprobante__uuid", "uuid")
            for uuid in par
        }
        sin_leer = set(guardadas.filter(uuid__in=vecinas - vistas).values_list("uuid", flat=True))
        vistas = vistas | sin_leer
    return list(
        guardadas.filter(uuid__in=vistas - {factura.uuid})
        .select_related("empresa")
        .order_by("fecha_emision", "pk")
    )


def _sustituciones():
    """Las relaciones con `SUSTITUCION` de las facturas guardadas que el SAT no reporta
    canceladas: la factura con el UUID que relaciona cada una está sustituida, sin importar cuál se
    subió primero. Si el SAT cancela la que sustituye, la otra vuelve a contar. (Un egreso
    sustituido sigue a toda su cadena: `_los_de_despues`.)"""
    return CfdiRelacionado.objects.filter(
        tipo_relacion=SUSTITUCION,
        comprobante__tipo=TipoDeComprobante.FACTURA,
    ).exclude(comprobante__estado=estatus.CANCELADO)  # como `Comprobante.cancelado`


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
    reciente, con el cancelado de una cadena que se sustituye. Cuatro consultas, para todos; si a
    una cadena de egresos que se sustituyen le faltan los de después (el 92, que sustituye al 90,
    que sustituye al 88), cinco más, y una más por cada eslabón de más."""
    egresos = Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO)
    acreditan = Q(relacionados__uuid__in=_ligadas(pedidos).values("uuid"))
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
    por_pedido: dict[int, list[Comprobante]] = defaultdict(list)
    for egreso in leidos:
        if egreso.resta_de is not None:
            por_pedido[egreso.resta_de.pk].append(egreso)
    return por_pedido


# Lo que relaciona cada comprobante, por su UUID: cada tipo de relación con el UUID que relaciona.
Relaciones = dict[str, list[tuple[str, str]]]


def _con_el_pedido_del_que_restan(egresos: list[Comprobante]) -> list[Comprobante]:
    """Les pone a `egresos` su `resta_de`: el pedido al que están ligadas todas las facturas que
    acredita cada uno (`_que_acredita`), con cualquier relación; None si alguna está sin ligar o
    sin subir, si son de dos pedidos o si no acredita ninguna. Su `acredita`: los UUID de lo que
    acredita. Su `ninguna_cuenta`: si todas las que acredita están ligadas y ya no cuentan
    (`ya_no_cuenta`). Su `lo_siguen`: los pk de los egresos que van después de él en su cadena de
    sustituciones (`_los_de_despues`), aunque el SAT los reporte cancelados. Y su
    `lo_sustituyen`: los de esos que el SAT no reporta cancelados; con alguno, está sustituido.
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
        egreso.ninguna_cuenta = all(f is not None and ya_no_cuenta(f) for f in relacionadas)
        egreso.lo_siguen = set(despues[egreso.uuid])
        egreso.lo_sustituyen = {pk for pk, vigente in despues[egreso.uuid].items() if vigente}
    return egresos


def _los_de_despues(uuids: set[str]) -> dict[str, dict[int, bool]]:
    """Para cada egreso con un UUID de `uuids`, los egresos que van después de él en su cadena de
    sustituciones, por su pk, cada uno con True si el SAT no lo reporta cancelado (como
    `Comprobante.cancelado`): los que lo relacionan con `SUSTITUCION`, los que así relacionan a
    esos, y así por la cadena, lo reporte como lo reporte el SAT, sin volver a uno ya leído (lo que
    relacionan llega de fuera y puede dar la vuelta). Una consulta, y una más por cada eslabón que
    no venga en `uuids` (el 92, que sustituye al 90, que sustituye al 88, con solo el 88)."""
    siguen: dict[str, list[tuple[str, int, bool]]] = defaultdict(list)
    leidos: set[str] = set()
    sin_leer = set(uuids)
    while sin_leer:
        leidos |= sin_leer
        for sustituido, quien, pk, estado in CfdiRelacionado.objects.filter(
            tipo_relacion=SUSTITUCION,
            comprobante__tipo=TipoDeComprobante.EGRESO,
            uuid__in=sin_leer,
        ).values_list("uuid", "comprobante__uuid", "comprobante", "comprobante__estado"):
            siguen[sustituido].append((quien, pk, estado != estatus.CANCELADO))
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
    una con `sustituida`. Dos consultas."""
    a_los_que_sustituyen = CfdiRelacionado.objects.filter(
        comprobante__tipo=TipoDeComprobante.EGRESO,
        comprobante__uuid__in=uuids,
        tipo_relacion=SUSTITUCION,
    ).values("uuid")
    leido: Relaciones = defaultdict(list)
    for quien, tipo, uuid in CfdiRelacionado.objects.filter(
        Q(comprobante__uuid__in=uuids) | Q(comprobante__uuid__in=a_los_que_sustituyen),
        comprobante__tipo=TipoDeComprobante.EGRESO,
    ).values_list("comprobante__uuid", "tipo_relacion", "uuid"):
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
            else c.moneda == PESOS and not ya_no_cuenta(c)
        )
    ]


def _por_que_no_resta(egreso: Comprobante) -> NoResta | None:
    """Por qué `egreso`, que tiene pedido del que restar (con `ninguna_cuenta` y `lo_sustituyen`, de
    `_con_el_pedido_del_que_restan`), no resta de lo facturado, o None si resta. El primer motivo
    que aplique, en el orden de `NoResta`: el SAT lo reporta cancelado (uno sin consultar cuenta),
    otro egreso lo sustituye (aunque el SAT aún lo reporte vigente a él: alguno de los que van
    después de él en su cadena no está cancelado), no es en pesos, o todas las facturas que
    acredita ya no cuentan (canceladas o sustituidas): restarlo dejaría lo facturado en negativo
    o por debajo de lo que sí cuenta (`CONTEXT.md`, Egreso). Uno que relaciona alguna factura que
    sí cuenta resta como cualquiera."""
    if egreso.cancelado:
        return NoResta.CANCELADO
    if egreso.lo_sustituyen:
        return NoResta.SUSTITUIDO
    if egreso.moneda != PESOS:
        return NoResta.OTRA_MONEDA
    if egreso.ninguna_cuenta:
        return NoResta.NINGUNA_CUENTA
    return None


def _importe_con_iva(comprobantes: list[Comprobante]) -> Decimal:
    return sum((_con_signo(c, c.importe_con_iva) for c in comprobantes), CERO)


def _con_signo(comprobante: Comprobante, monto: Decimal) -> Decimal:
    """Un egreso resta."""
    return -monto if comprobante.tipo == TipoDeComprobante.EGRESO else monto
