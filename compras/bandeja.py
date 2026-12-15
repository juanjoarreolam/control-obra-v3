"""La bandeja de facturas: lo que compras ve de las facturas, egresos y complementos de pago que
subió el administrador (`compras.facturas`).

    por_ligar() -> int                             # las facturas por ligar de todas las
                                                   # empresas, sin las canceladas ni las
                                                   # sustituidas: la cuenta del menú
    ultima_subida() -> datetime | None             # cuándo llegó el último comprobante
    empresas() -> list[Empresa]                    # cada una con `por_ligar`, la misma
                                                   # cuenta
    PESTANAS: dict[str, Pestana]                   # por ligar, ligadas, no son de pedido, y
                                                   # egresos y complementos de pago
    cuentas(empresa) -> dict[str, int]             # cuántos hay en cada pestaña
    de(empresa, pestana) -> QuerySet[Comprobante]  # los de la pestaña, con `proveedor` (su nombre)
    egresos_y_pagos(comprobantes) -> list[EgresoOPago]  # con las facturas que relaciona cada uno
                                                   # y, de cada egreso, su pedido y por qué no
                                                   # resta de él
    siguiente(factura) -> Comprobante | None       # la que espera que le sigue en la lista; tras
                                                   # la última, la primera
    primera(lista) -> Comprobante | None           # la que abre el detalle sin factura elegida:
                                                   # la primera que espera, o la primera
    sin_registrar(rfc=None) -> list[EmisorSinRegistrar] # al pie, para el administrador: los
                                                   # emisores de facturas guardadas que no son
                                                   # proveedores, por RFC
    mostrados() -> QuerySet[Comprobante]           # los de proveedores registrados: donde las
                                                   # acciones buscan el que se pulsó
    sin_comprobantes(quien, empresa) -> list[Proveedor]  # el aviso para compras: los de pedidos
                                                   # de `empresa` en obras donde `quien` liga
                                                   # (todas, el administrador) a los que les
                                                   # falta el RFC o la validación

Cada comprobante sale en una sola pestaña: una factura, en la de su situación; un egreso o un
complemento de pago, en la última. Solo muestra los de proveedores registrados: el emisor es el
proveedor que tiene su RFC (`proveedores.comprobantes`). Uno de un emisor sin registrar se guarda
igual y aparece, sin volver a subirlo, en cuanto se registra un proveedor con ese RFC.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db.models import Count, Max, OuterRef, Q, QuerySet, Subquery

from compras import acceso, cuadre, proveedores
from compras.models import (
    Comprobante,
    Empresa,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)


@dataclass(frozen=True)
class Pestana:
    clave: str
    texto: str
    filtro: Q
    de_facturas: bool = True  # sus comprobantes son facturas: lista y detalle


def _facturas(situacion: SituacionDeLaFactura) -> Q:
    return Q(tipo=TipoDeComprobante.FACTURA, situacion=situacion)


PESTANAS = {
    p.clave: p
    for p in (
        Pestana("por_ligar", "Por ligar", _facturas(SituacionDeLaFactura.POR_LIGAR)),
        Pestana("ligadas", "Ligadas", _facturas(SituacionDeLaFactura.LIGADA)),
        Pestana(
            "no_son_de_pedido", "No son de pedido", _facturas(SituacionDeLaFactura.NO_ES_DE_PEDIDO)
        ),
        Pestana(
            "egresos_y_pagos",
            "Egresos y complementos de pago",
            Q(tipo__in=[TipoDeComprobante.EGRESO, TipoDeComprobante.COMPLEMENTO_DE_PAGO]),
            de_facturas=False,
        ),
    )
}
_POR_LIGAR = PESTANAS["por_ligar"].filtro


def _que_esperan() -> Q:
    """Las que esperan que alguien las ligue: una cancelada en el SAT o sustituida por otra sigue
    en la lista de por ligar, pero ya no se liga (`cuadre.ya_no_cuentan`). La sustituida va
    marcada en la lista; la cancelada lo dice en su detalle."""
    return _POR_LIGAR & ~cuadre.ya_no_cuentan()


def _espera(factura: Comprobante) -> bool:
    """`_que_esperan`, de una factura ya leída (con `sustituida`): la misma regla."""
    return factura.situacion == SituacionDeLaFactura.POR_LIGAR and not cuadre.ya_no_cuenta(factura)


def por_ligar() -> int:
    """Las que esperan que alguien las ligue, de todas las empresas: sin las canceladas ni las
    sustituidas."""
    return mostrados().filter(_que_esperan()).count()


def ultima_subida() -> datetime | None:
    """Cuándo llegó el último comprobante, de cualquier empresa y de cualquier emisor; None si
    aún no llega ninguno."""
    return Comprobante.objects.aggregate(ultima=Max("subido_en"))["ultima"]


def empresas() -> list[Empresa]:
    """Cada una con `por_ligar`: las que esperan que alguien las ligue, como `por_ligar()`."""
    registradas = Q(comprobantes__in=mostrados().filter(_que_esperan()).values("pk"))
    return list(Empresa.objects.annotate(por_ligar=Count("comprobantes", filter=registradas)))


def cuentas(empresa: Empresa) -> dict[str, int]:
    return (
        mostrados()
        .filter(empresa=empresa)
        .aggregate(**{clave: Count("pk", filter=p.filtro) for clave, p in PESTANAS.items()})
    )


def de(empresa: Empresa, pestana: Pestana) -> QuerySet[Comprobante]:
    return (
        mostrados()
        .filter(pestana.filtro, empresa=empresa)
        .annotate(
            proveedor=Subquery(
                Proveedor.objects.filter(rfc=OuterRef("rfc_emisor")).values("nombre")[:1]
            )
        )
    )


@dataclass(frozen=True)
class Relacionada:
    """Una factura que relaciona un egreso o un complemento de pago: la guardada con su UUID, si
    ya se subió."""

    uuid: str
    factura: Comprobante | None


@dataclass(frozen=True)
class EgresoOPago:
    comprobante: Comprobante
    relaciona: list[Relacionada]
    importe: Decimal  # el de un egreso, con IVA; el de un complemento de pago, lo que pagó
    # La de `importe`: la del egreso; la del complemento de pago, como en pesos, porque su
    # Moneda («XXX» en todo complemento) dice que no lleva moneda propia (spec #845, N1).
    moneda: str
    # De un egreso que es de un pedido, ese pedido y por qué no resta de él, como lo dice su
    # bloque «Cuadre» (`cuadre.de_su_pedido`). None, el que no es de ninguno y el complemento de
    # pago, que no entra al cuadre.
    de_su_pedido: cuadre.DeSuPedido | None


def egresos_y_pagos(comprobantes: QuerySet[Comprobante]) -> list[EgresoOPago]:
    """Cada egreso o complemento de pago de `comprobantes`, con las facturas que relaciona, en su
    orden y sin repetir, y el pedido de cada egreso con por qué no resta de él. Seis consultas
    más, para todos, dos más por cada eslabón de una cadena de herencias que haga falta leer y una
    más por cada eslabón de los de después que no venga en `comprobantes`
    (`cuadre.de_su_pedido`)."""
    comprobantes = list(comprobantes.prefetch_related("relacionados", "documentos_pagados"))
    uuids = {c.pk: list(dict.fromkeys(_uuids_que_relaciona(c))) for c in comprobantes}
    guardadas = {
        f.uuid: f
        for f in Comprobante.objects.filter(uuid__in={u for us in uuids.values() for u in us})
    }
    de_su_pedido = cuadre.de_su_pedido(
        c for c in comprobantes if c.tipo == TipoDeComprobante.EGRESO
    )
    return [
        EgresoOPago(
            comprobante=c,
            relaciona=[Relacionada(u, guardadas.get(u)) for u in uuids[c.pk]],
            importe=sum((d.importe_pagado for d in c.documentos_pagados.all()), Decimal(0))
            if c.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO
            else c.importe_con_iva,
            moneda=cuadre.PESOS if c.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO else c.moneda,
            de_su_pedido=de_su_pedido.get(c.pk),
        )
        for c in comprobantes
    ]


def _uuids_que_relaciona(comprobante: Comprobante) -> list[str]:
    if comprobante.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO:
        return [d.uuid_factura for d in comprobante.documentos_pagados.all()]
    return [r.uuid for r in comprobante.relacionados.all()]


def siguiente(factura: Comprobante) -> Comprobante | None:
    """La factura que espera (`_que_esperan`) que sigue a `factura` en la lista de su empresa (por
    fecha de emisión), sin pasar por las canceladas ni las sustituidas; después de la última, la
    primera. None si no queda otra que espere: no hay «Saltar»."""
    otras = (
        mostrados()
        .filter(_que_esperan(), empresa=factura.empresa_id)
        .exclude(pk=factura.pk)
        .order_by("fecha_emision", "pk")
    )
    despues = Q(fecha_emision__gt=factura.fecha_emision) | Q(
        fecha_emision=factura.fecha_emision, pk__gt=factura.pk
    )
    return otras.filter(despues).first() or otras.first()


def primera(lista: list[Comprobante]) -> Comprobante | None:
    """De `lista` (con `sustituida`, de `cuadre.con_sustituta`), la que el detalle muestra sin
    factura elegida: la primera que espera que alguien la ligue (`_que_esperan`); si ninguna
    espera, la primera. None si está vacía."""
    return next((f for f in lista if _espera(f)), lista[0] if lista else None)


@dataclass(frozen=True)
class Importe:
    moneda: str
    monto: Decimal


@dataclass(frozen=True)
class EmisorSinRegistrar:
    rfc: str
    nombre: str  # el que trae su factura más reciente
    facturas: int
    importes: list[Importe]  # con IVA, uno por moneda: primero el de pesos


def sin_registrar(rfc: str | None = None) -> list[EmisorSinRegistrar]:
    """Los emisores de las facturas guardadas que no son proveedores registrados (o solo el de
    `rfc`), los de más facturas primero. Los egresos y los complementos de pago no cuentan."""
    guardadas = (
        Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA)
        .exclude(pk__in=mostrados().values("pk"))
        .order_by("-fecha_emision", "-pk")
    )
    if rfc is not None:
        guardadas = guardadas.filter(rfc_emisor=rfc)
    por_rfc: dict[str, list[Comprobante]] = {}
    for factura in guardadas:
        por_rfc.setdefault(factura.rfc_emisor, []).append(factura)
    emisores = [
        EmisorSinRegistrar(rfc_emisor, suyas[0].nombre_emisor, len(suyas), _importes(suyas))
        for rfc_emisor, suyas in por_rfc.items()
    ]
    return sorted(emisores, key=lambda e: (-e.facturas, e.nombre))


def _importes(facturas: list[Comprobante]) -> list[Importe]:
    por_moneda: dict[str, Decimal] = {}
    for factura in facturas:
        por_moneda[factura.moneda] = por_moneda.get(factura.moneda, 0) + factura.importe_con_iva
    monedas = sorted(por_moneda, key=lambda moneda: (moneda != cuadre.PESOS, moneda))
    return [Importe(moneda, por_moneda[moneda]) for moneda in monedas]


def sin_comprobantes(quien, empresa: Empresa) -> list[Proveedor]:
    """Los proveedores a los que `empresa` les emitió pedidos en obras donde `quien` liga
    facturas (`acceso.LIGAN_FACTURAS`; en todas, si es el administrador: `acceso.SUBEN_FACTURAS`)
    y de los que no llegan comprobantes (`proveedores.sin_comprobantes`), por nombre. Su RFC
    vacío dice el motivo: sin él, le falta el RFC; con él, la validación del administrador. Es de
    la empresa, no de lo que `quien` ve de ella: no depende de sus comprobantes."""
    obras = None if acceso.SUBEN_FACTURAS.en_alguna(quien) else acceso.LIGAN_FACTURAS.obras(quien)
    return list(proveedores.sin_comprobantes(empresa, obras))


def mostrados() -> QuerySet[Comprobante]:
    """Los comprobantes que muestra, de cualquier empresa y pestaña: los de proveedores
    registrados (`proveedores.comprobantes`). Las acciones de la bandeja buscan aquí el que se
    pulsó."""
    return proveedores.comprobantes()
