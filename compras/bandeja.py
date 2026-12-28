"""La bandeja de facturas: lo que compras ve de las facturas, egresos y complementos de pago que
llegaron a la app (`compras.facturas`). Cada quien ve los suyos (`visibles`), y todo lo que lista
y cuenta recibe a quien mira.

    visibles(quien) -> QuerySet[Comprobante]       # los que ve, de cualquier empresa y pestaña:
                                                   # donde las acciones buscan el que se pulsó
    por_ligar(quien) -> int                        # las facturas por ligar que ve, de todas las
                                                   # empresas, sin las canceladas, las que el
                                                   # SAT no encuentra ni las sustituidas: la
                                                   # cuenta del menú
    proveedores_de(quien, empresa) -> list[Proveedor]  # el selector del filtro: los proveedores
                                                   # de lo que ve en `empresa`, por nombre, cada
                                                   # uno con `por_ligar`
    empresas(quien, proveedor=None) -> list[Empresa]  # todas, cada una con `por_ligar`, la misma
                                                   # cuenta (de `proveedor`, con el filtro)
    PESTANAS: dict[str, Pestana | PestanaDePedidos]  # pedidos por facturar (la que abre sin
                                                   # pestaña pedida), por ligar, ligadas, no son
                                                   # de pedido, y egresos y complementos de pago
    cuentas(quien, empresa, proveedor=None, *, pedidos_por_facturar=None) -> dict[str, int]
                                                   # cuántos ve en cada pestaña; con los de
                                                   # «Pedidos por facturar», si ya se leyeron,
                                                   # sin volver a leerlos
    pedidos_por_facturar(quien, empresa, proveedor=None) -> list[PedidoPorFacturar]  # los
                                                   # pedidos de la pestaña, cada uno con su falta
                                                   # por facturar, por el número de su folio
    de(quien, empresa, pestana, proveedor=None) -> QuerySet[Comprobante]  # los que ve en la
                                                   # pestaña, con `proveedor` (su nombre)
    con_folio(facturas, buscado) -> QuerySet[Comprobante]  # de las de «Ligadas» o «No son de
                                                   # pedido», las que lo traen en su serie y
                                                   # folio o, sin ninguno de los dos, en su UUID
    en_pagina(facturas, numero, factura=None) -> Page  # de las de «Ligadas» o «No son de pedido»
                                                   # (`Pestana.en_paginas`), 100, la más nueva
                                                   # primero: la página `numero` o, si `factura`
                                                   # está entre ellas, la suya
    egresos_y_pagos(quien, comprobantes) -> list[EgresoOPago]  # con las facturas que relaciona
                                                   # cada uno y, de cada egreso, su pedido y por
                                                   # qué no resta de él
    siguiente(quien, factura, proveedor=None) -> Comprobante | None  # la que espera que le sigue
                                                   # en la lista que ve; tras la última, la primera
    primera(lista) -> Comprobante | None           # la que abre el detalle sin factura elegida:
                                                   # la primera que espera, o la primera
    sin_comprobantes(quien, empresa) -> list[Proveedor]  # el aviso para compras: los de pedidos
                                                   # de `empresa` en obras donde `quien` liga
                                                   # (todas, el administrador) a los que les
                                                   # falta el RFC o la validación

Cada comprobante sale en una sola pestaña: una factura, en la de su situación; un egreso o un
complemento de pago, en la última. La primera pestaña no es de comprobantes sino de pedidos
(«Pedidos por facturar», `pedidos_por_facturar`): para empezar por el pedido y no por la factura.
Su número sale en las cinco pestañas, y para calcularlo la base descarta los pedidos ya facturados
completos sin leer sus renglones (`por_pagar.con_falta_por_facturar`).
«Ligadas» y «No son de pedido» guardan toda la historia de la empresa y van en páginas
(`en_pagina`), de la más nueva a la más antigua; las demás listas van enteras, y las de
comprobantes, de la más antigua a la más nueva. Los números de las pestañas cuentan todas las
páginas. Esas dos también se buscan por folio (`con_folio`), en todas sus páginas y entre lo que
quien mira ve de la empresa y el proveedor elegidos; la búsqueda no cambia ningún número: ni los de
las pestañas, ni los de las empresas, ni el del menú.
Un comprobante lo ve el administrador (`acceso.SUBEN_FACTURAS`), y quien liga
(`acceso.LIGAN_FACTURAS`: edita pedidos y ve costos) en alguna obra donde esa empresa le emitió un
pedido a su proveedor (ADR 0002, enmienda del 2026-12-15): uno con fecha de emisión, que puede
haberse cerrado o cancelado después; no uno por autorizar, rechazado o cancelado mientras estaba
por autorizar, que nunca le llegó. Uno que quien mira no ve no existe para él: no sale ni cuenta
en ninguna pestaña, en ninguna empresa ni en el menú, y las acciones contestan 404. El proveedor es
el que tiene el RFC del emisor (`proveedores.comprobantes`). A la app solo llegan los de un
proveedor validado al que esa empresa le emitió algún pedido (ADR 0033, `compras.facturas`).

El filtro por proveedor: con `proveedor`, la lista, las cuentas de las pestañas y de las empresas y
la siguiente que espera son solo de los comprobantes de ese proveedor; sin él (None), de todos. La
cuenta del menú no lo lleva. Que el proveedor sea uno del selector (`proveedores_de`) lo cuida
quien llama: uno que quien mira no ve en esa empresa se trata como «Todos».
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from django.core.paginator import Page, Paginator
from django.db.models import Count, Exists, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Concat

from compras import acceso, cuadre, por_pagar, proveedores
from compras.models import (
    Comprobante,
    Empresa,
    EstadoDePedido,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)

# Los pedidos a los que se ligan facturas (`compras.facturas`, que la toma de aquí).
PEDIDOS_QUE_SE_LIGAN = (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)
# Las facturas de cada página de «Ligadas» y de «No son de pedido» (`en_pagina`).
FACTURAS_POR_PAGINA = 100
# Quien lee en la bandeja el folio de un pedido, por su obra: quien abre sus pedidos y quien lo
# abre en «Pedidos por facturar» (el administrador, todos).
LEEN_EL_PEDIDO = acceso.PEDIDOS.quien_abre | acceso.LIGAR_AL_PEDIDO.quien_abre


@dataclass(frozen=True)
class Pestana:
    """Una pestaña de comprobantes: los de `filtro`."""

    clave: str
    texto: str
    filtro: Q
    de_facturas: bool = True  # sus comprobantes son facturas: lista y detalle
    en_paginas: bool = False  # su lista crece sin tope: va en páginas (`en_pagina`)
    de_pedidos: ClassVar[bool] = False


@dataclass(frozen=True)
class PestanaDePedidos:
    """La pestaña de pedidos, no de comprobantes: «Pedidos por facturar» (`pedidos_por_facturar`).
    No se filtra con un `Q` sobre los comprobantes."""

    clave: str
    texto: str
    de_facturas: ClassVar[bool] = False
    en_paginas: ClassVar[bool] = False
    de_pedidos: ClassVar[bool] = True


def _facturas(situacion: SituacionDeLaFactura) -> Q:
    return Q(tipo=TipoDeComprobante.FACTURA, situacion=situacion)


PEDIDOS_POR_FACTURAR = PestanaDePedidos("pedidos_por_facturar", "Pedidos por facturar")

PESTANAS: dict[str, Pestana | PestanaDePedidos] = {
    p.clave: p
    for p in (
        PEDIDOS_POR_FACTURAR,
        Pestana("por_ligar", "Por ligar", _facturas(SituacionDeLaFactura.POR_LIGAR)),
        Pestana("ligadas", "Ligadas", _facturas(SituacionDeLaFactura.LIGADA), en_paginas=True),
        Pestana(
            "no_son_de_pedido",
            "No son de pedido",
            _facturas(SituacionDeLaFactura.NO_ES_DE_PEDIDO),
            en_paginas=True,
        ),
        Pestana(
            "egresos_y_pagos",
            "Egresos y complementos de pago",
            Q(tipo__in=[TipoDeComprobante.EGRESO, TipoDeComprobante.COMPLEMENTO_DE_PAGO]),
            de_facturas=False,
        ),
    )
}
_DE_COMPROBANTES = {clave: p for clave, p in PESTANAS.items() if isinstance(p, Pestana)}
_POR_LIGAR = PESTANAS["por_ligar"].filtro


def _que_esperan() -> Q:
    """Las que esperan que alguien las ligue: una cancelada o no encontrada en el SAT, o
    sustituida por otra, sigue en la lista de por ligar, pero ya no se liga
    (`cuadre.ya_no_cuentan`). La sustituida va marcada en la lista; la cancelada y la no
    encontrada lo dicen en su detalle, con su estatus en el SAT."""
    return _POR_LIGAR & ~cuadre.ya_no_cuentan()


def _espera(factura: Comprobante) -> bool:
    """`_que_esperan`, de una factura ya leída (con `sustituida`): la misma regla."""
    return factura.situacion == SituacionDeLaFactura.POR_LIGAR and not cuadre.ya_no_cuenta(factura)


def visibles(quien) -> QuerySet[Comprobante]:
    """Los comprobantes que ve `quien`, de cualquier empresa y pestaña: el administrador, los de
    todo proveedor con RFC (`proveedores.comprobantes`), que con la regla del ADR 0033 son todos
    los que la app guarda; quien liga, los de cada empresa y proveedor con un pedido emitido de
    esa empresa a ese proveedor en una obra donde liga (`_emitidos_donde_liga`). Ninguno para
    quien no hace ninguna de las dos cosas, y nadie ve uno sin proveedor de su RFC (la regla y la
    purga del despliegue no dejan ninguno así). Las acciones de la bandeja buscan aquí el que se
    pulsó."""
    if acceso.SUBEN_FACTURAS.en_alguna(quien):
        return proveedores.comprobantes()
    return Comprobante.objects.filter(Exists(_emitidos_donde_liga(quien)))


def _emitidos_donde_liga(quien) -> QuerySet[Pedido]:
    """Los pedidos de la empresa del comprobante de afuera al proveedor de su emisor (el que tiene
    su RFC) que le llegaron (con fecha de emisión, aunque después se cerraran o se cancelaran), en
    las obras donde `quien` liga facturas: con uno basta para que lo vea. Las obras de un rol en
    todas incluyen las que se dieron de alta después."""
    return proveedores.pedidos_emitidos().filter(
        obra__in=acceso.LIGAN_FACTURAS.obras(quien),
        empresa=OuterRef("empresa"),
        proveedor__rfc=OuterRef("rfc_emisor"),
    )


def _que_ve(quien, proveedor: Proveedor | None) -> QuerySet[Comprobante]:
    """`visibles(quien)`; con `proveedor`, solo los suyos: los del RFC de su emisor."""
    suyos = visibles(quien)
    return suyos if proveedor is None else suyos.filter(rfc_emisor=proveedor.rfc)


def por_ligar(quien) -> int:
    """Las que esperan que alguien las ligue y `quien` ve, de todas las empresas: sin las
    canceladas, las que el SAT no encuentra ni las sustituidas (`_que_esperan`)."""
    return visibles(quien).filter(_que_esperan()).count()


def proveedores_de(quien, empresa: Empresa) -> list[Proveedor]:
    """Los proveedores de los comprobantes de `empresa` que `quien` ve, por nombre: las opciones
    del filtro. Cada uno con `por_ligar`: cuántas de sus facturas esperan que alguien las ligue,
    como `por_ligar` (sin las canceladas, las que el SAT no encuentra ni las sustituidas); uno con
    solo un egreso sale con cero.
    Uno del que no ve ningún comprobante ahí, aunque tenga pedidos, no sale."""
    suyos = visibles(quien).filter(empresa=empresa)
    esperan = Counter(suyos.filter(_que_esperan()).values_list("rfc_emisor", flat=True))
    lista = list(
        Proveedor.objects.exclude(rfc="")
        .filter(rfc__in=suyos.values("rfc_emisor"))
        .order_by("nombre", "pk")
    )
    for proveedor in lista:
        proveedor.por_ligar = esperan[proveedor.rfc]
    return lista


def empresas(quien, proveedor: Proveedor | None = None) -> list[Empresa]:
    """Todas, cada una con `por_ligar`: las que esperan que alguien las ligue y `quien` ve (de
    `proveedor`, si lo hay), como `por_ligar`. Una de la que no ve ninguna sale con cero: la
    cuenta no delata lo que no abre."""
    que_ve = Q(comprobantes__in=_que_ve(quien, proveedor).filter(_que_esperan()).values("pk"))
    return list(Empresa.objects.annotate(por_ligar=Count("comprobantes", filter=que_ve)))


def cuentas(
    quien,
    empresa: Empresa,
    proveedor: Proveedor | None = None,
    *,
    pedidos_por_facturar: "list[PedidoPorFacturar] | None" = None,
) -> dict[str, int]:
    """Cuántos comprobantes de `empresa` (de `proveedor`, si lo hay) ve `quien` en cada
    pestaña de comprobantes, y cuántos pedidos lista la de pedidos (`pedidos_por_facturar`), por
    su clave. Con `pedidos_por_facturar` (los de
    esa pestaña, si ya se leyeron), los cuenta sin volver a leerlos. Un número fijo de consultas,
    sean cuantos sean los pedidos."""
    de_comprobantes = (
        _que_ve(quien, proveedor)
        .filter(empresa=empresa)
        .aggregate(**{clave: Count("pk", filter=p.filtro) for clave, p in _DE_COMPROBANTES.items()})
    )
    pedidos = (
        _por_facturar(quien, empresa, proveedor)
        if pedidos_por_facturar is None
        else pedidos_por_facturar
    )
    return {PEDIDOS_POR_FACTURAR.clave: len(pedidos)} | de_comprobantes


@dataclass(frozen=True)
class PedidoPorFacturar:
    """Un renglón de «Pedidos por facturar»."""

    pedido: Pedido  # con su obra y su proveedor
    # Su falta por facturar (`Cuadre.falta_por_facturar`): un monto del pedido, solo para quien ve
    # costos en su obra (`acceso.VEN_COSTOS`); None para los demás.
    falta_por_facturar: Decimal | None

    @property
    def ya_facturado(self) -> bool:
        """Si a quien ve su falta ya no le falta nada, con el peso de tolerancia del cuadre: por
        eso salió de la lista."""
        falta = self.falta_por_facturar
        return falta is not None and cuadre.como_queda(falta) == cuadre.Queda.IGUAL


def pedidos_por_facturar(
    quien, empresa: Empresa, proveedor: Proveedor | None = None
) -> list[PedidoPorFacturar]:
    """Los pedidos de `empresa` (de `proveedor`, si lo hay) a los que `quien` les ligaría
    facturas: emitidos o cerrados, de las obras donde liga (de todas, el administrador), con una
    falta por facturar de más de `cuadre.UN_PESO` y al menos una candidata: una factura por ligar
    que `quien` ve, del RFC de su proveedor a la empresa, que sigue contando (sin las canceladas,
    las que el SAT no encuentra ni las sustituidas: `_que_esperan`). Es la regla de
    `facturas.candidatas`, escrita aquí otra vez porque `facturas` importa este módulo: las dos
    dicen lo mismo, y lo vigila
    `test_pedidos_por_facturar.py::test_sale_con_la_regla_de_las_candidatas`.
    Van por el número de su folio, de menor a mayor (el folio es de la empresa, como la pestaña):
    el PE-98 antes que el PE-412. No compara sus candidatas con sus líneas: no dice cuáles se le
    parecen. De los ya facturados completos no lee los renglones: los descarta la base
    (`_por_facturar`). Las consultas de `cuadre.faltas_por_facturar`, más dos, sean cuantos sean
    los pedidos y sus candidatas."""
    ve_costos = set(acceso.VEN_COSTOS.obras(quien).values_list("pk", flat=True))
    filas = [
        PedidoPorFacturar(
            pedido=pedido,
            falta_por_facturar=falta if pedido.obra_id in ve_costos else None,
        )
        for pedido, falta in _por_facturar(quien, empresa, proveedor)
    ]
    return sorted(filas, key=lambda f: (f.pedido.numero, f.pedido.pk))


def _por_facturar(
    quien, empresa: Empresa, proveedor: Proveedor | None
) -> list[tuple[Pedido, Decimal]]:
    """Los pedidos de `pedidos_por_facturar`, sin orden, cada uno con su falta por facturar: la
    pestaña y su contador. La base descarta antes los ya facturados completos
    (`por_pagar.con_falta_por_facturar`), de los que no se leen los renglones; a los que algún
    egreso puede restarles no los toca, y de los que quedan decide el cuadre. Las consultas de
    `cuadre.faltas_por_facturar`, más una."""
    pedidos = Pedido.objects.filter(
        Exists(
            _que_esperan_y_ve(quien).filter(
                empresa=OuterRef("empresa"), rfc_emisor=OuterRef("proveedor__rfc")
            )
        ),
        empresa=empresa,
        estado__in=PEDIDOS_QUE_SE_LIGAN,
        obra__in=acceso.FACTURAS.obras_donde_abre(quien),
    )
    if proveedor is not None:
        pedidos = pedidos.filter(proveedor__rfc=proveedor.rfc)
    pedidos = list(
        por_pagar.con_falta_por_facturar(pedidos).select_related("obra", "proveedor", "empresa")
    )
    faltas = cuadre.faltas_por_facturar(pedidos)
    return [
        (p, faltas[p.pk]) for p in pedidos if cuadre.como_queda(faltas[p.pk]) == cuadre.Queda.FALTA
    ]


def _que_esperan_y_ve(quien) -> QuerySet[Comprobante]:
    """Las facturas que esperan que alguien las ligue (`_que_esperan`) y `quien` ve, de
    cualquier empresa y proveedor."""
    return visibles(quien).filter(_que_esperan())


def de(
    quien, empresa: Empresa, pestana: Pestana, proveedor: Proveedor | None = None
) -> QuerySet[Comprobante]:
    """Los comprobantes de `empresa` (de `proveedor`, si lo hay) que `quien` ve en `pestana`,
    cada uno con el nombre de su proveedor (`proveedor`), de la más antigua a la más nueva. Los de
    una pestaña `en_paginas` se leen con `en_pagina`, que los ordena al revés."""
    return (
        _que_ve(quien, proveedor)
        .filter(pestana.filtro, empresa=empresa)
        .annotate(
            proveedor=Subquery(
                Proveedor.objects.filter(rfc=OuterRef("rfc_emisor")).values("nombre")[:1]
            )
        )
    )


def con_folio(facturas: QuerySet[Comprobante], buscado: str) -> QuerySet[Comprobante]:
    """Las de `facturas` que traen `buscado` en su serie y folio juntos, como se ven
    (`Comprobante.folio_mostrado`), y las que no traen ninguno de los dos y lo traen en su UUID,
    que es lo que se ve de ellas. Sin distinguir mayúsculas; vacío, todas. «%» y «_» se buscan tal
    cual."""
    if not buscado:
        return facturas
    return facturas.alias(serie_y_folio=Concat("serie", "folio")).filter(
        Q(serie_y_folio__icontains=buscado) | Q(serie_y_folio="", uuid__icontains=buscado)
    )


def en_pagina(
    facturas: QuerySet[Comprobante], numero: str | int | None, factura: int | None = None
) -> Page:
    """Una página de `facturas` (las de `de`), de la más nueva a la más antigua por su fecha de
    emisión y, en los empates, de la última que se subió a la primera (`Comprobante.antiguedad`,
    al revés). Es la que trae a `factura` (un pk), si está entre ellas; si no, la `numero`: de
    más, la última; si no es un número, la primera (`Paginator.get_page`). La base solo entrega
    las de la página: una consulta las cuenta y, con `factura`, dos más hallan la suya."""
    if factura is not None:
        antiguedad = facturas.filter(pk=factura).values_list("fecha_emision", "subido_en").first()
        if antiguedad is not None:
            fecha, subida = antiguedad
            antes = facturas.filter(
                Q(fecha_emision__gt=fecha)
                | Q(fecha_emision=fecha, subido_en__gt=subida)
                | Q(fecha_emision=fecha, subido_en=subida, pk__gt=factura)
            ).count()
            numero = antes // FACTURAS_POR_PAGINA + 1
    de_la_mas_nueva = facturas.order_by("-fecha_emision", "-subido_en", "-pk")
    return Paginator(de_la_mas_nueva, FACTURAS_POR_PAGINA).get_page(numero)


@dataclass(frozen=True)
class Relacionada:
    """Una factura que relaciona un egreso o un complemento de pago, por su UUID: la guardada, si
    ya se subió y quien mira la ve. De una que se subió y no ve, solo el UUID (`subida`, sin
    `factura`): ni su folio ni su liga."""

    uuid: str
    factura: Comprobante | None
    subida: bool  # se subió, aunque quien mira no la vea


@dataclass(frozen=True)
class EgresoOPago:
    comprobante: Comprobante
    relaciona: list[Relacionada]
    importe: Decimal  # el de un egreso, con IVA; el de un complemento de pago, lo que pagó
    # La de `importe`: la del egreso; la del complemento de pago, como en pesos, porque su
    # Moneda («XXX» en todo complemento) dice que no lleva moneda propia (spec #845, N1).
    moneda: str
    # De un egreso que es de un pedido, ese pedido y por qué no resta de él, como lo dice su
    # bloque «Cuadre» (`cuadre.de_su_pedido`). None, el que no es de ninguno, el complemento de
    # pago, que no entra al cuadre, y el de un pedido que quien mira no lee (`LEEN_EL_PEDIDO`).
    de_su_pedido: cuadre.DeSuPedido | None
    # Si es de un pedido que quien mira no lee: ni su folio ni si resta.
    de_otra_obra: bool


def egresos_y_pagos(quien, comprobantes: QuerySet[Comprobante]) -> list[EgresoOPago]:
    """Cada egreso o complemento de pago de `comprobantes`, con las facturas que relaciona, en su
    orden y sin repetir (de las que `quien` no ve, solo el UUID), y el pedido de cada egreso con
    por qué no resta de él (del que `quien` no lee, `LEEN_EL_PEDIDO`, solo que es de otra
    obra). Siete consultas más, para todos, dos más por cada eslabón de una cadena de herencias
    que haga falta leer y una más por cada eslabón de los de después que no venga en
    `comprobantes` (`cuadre.de_su_pedido`)."""
    comprobantes = list(comprobantes.prefetch_related("relacionados", "documentos_pagados"))
    uuids = {c.pk: list(dict.fromkeys(_uuids_que_relaciona(c))) for c in comprobantes}
    guardadas = {
        f.uuid: f
        for f in Comprobante.objects.filter(
            uuid__in={u for us in uuids.values() for u in us}
        ).annotate(la_ve=Exists(visibles(quien).filter(pk=OuterRef("pk"))))
    }
    de_su_pedido = cuadre.de_su_pedido(
        c for c in comprobantes if c.tipo == TipoDeComprobante.EGRESO
    )
    donde_lo_lee = set(LEEN_EL_PEDIDO.obras(quien).values_list("pk", flat=True))
    que_lee = {pk: d for pk, d in de_su_pedido.items() if d.pedido.obra_id in donde_lo_lee}
    return [
        EgresoOPago(
            comprobante=c,
            relaciona=[_relacionada(u, guardadas.get(u)) for u in uuids[c.pk]],
            importe=sum((d.importe_pagado for d in c.documentos_pagados.all()), Decimal(0))
            if c.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO
            else c.importe_con_iva,
            moneda=cuadre.PESOS if c.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO else c.moneda,
            de_su_pedido=que_lee.get(c.pk),
            de_otra_obra=c.pk in de_su_pedido and c.pk not in que_lee,
        )
        for c in comprobantes
    ]


def _relacionada(uuid: str, guardada: Comprobante | None) -> Relacionada:
    """La de `uuid`: con la guardada si quien mira la ve (`la_ve`); si no, solo el UUID."""
    if guardada is None:
        return Relacionada(uuid, None, subida=False)
    return Relacionada(uuid, guardada if guardada.la_ve else None, subida=True)


def _uuids_que_relaciona(comprobante: Comprobante) -> list[str]:
    if comprobante.tipo == TipoDeComprobante.COMPLEMENTO_DE_PAGO:
        return [d.uuid_factura for d in comprobante.documentos_pagados.all()]
    return [r.uuid for r in comprobante.relacionados.all()]


def siguiente(
    quien, factura: Comprobante, proveedor: Proveedor | None = None
) -> Comprobante | None:
    """La factura que espera (`_que_esperan`) que sigue a `factura` en la lista de su empresa que
    ve `quien` (por fecha de emisión; con `proveedor`, la de ese proveedor), sin pasar por las
    canceladas, las que el SAT no encuentra ni las sustituidas; después de la última, la primera.
    None si no queda otra que espere y `quien` vea: no hay «Saltar»."""
    otras = (
        _que_ve(quien, proveedor)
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
    espera, la primera: en «Ligadas» y «No son de pedido», donde ninguna espera, la más nueva de
    la página. None si está vacía."""
    return next((f for f in lista if _espera(f)), lista[0] if lista else None)


def sin_comprobantes(quien, empresa: Empresa) -> list[Proveedor]:
    """Los proveedores a los que `empresa` les emitió pedidos en obras donde `quien` liga
    facturas (`acceso.LIGAN_FACTURAS`; en todas, si es el administrador: `acceso.SUBEN_FACTURAS`)
    y de los que no llegan comprobantes (`proveedores.sin_comprobantes`), por nombre. Su RFC
    vacío dice el motivo: sin él, le falta el RFC; con él, la validación del administrador. Es de
    la empresa, no de lo que `quien` ve de ella: no depende de sus comprobantes."""
    obras = None if acceso.SUBEN_FACTURAS.en_alguna(quien) else acceso.LIGAN_FACTURAS.obras(quien)
    return list(proveedores.sin_comprobantes(empresa, obras))
