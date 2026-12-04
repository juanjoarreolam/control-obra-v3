"""El tope de una captura de material visto en cada unidad que ofrece, para su pantalla.

Cada captura con un tope claro (requisición, pedido, recepción, salida, envío de traspaso,
devolución al almacén y devolución a proveedor) lleva en la página, por cada unidad de su
selector (o la única que tiene), su cifra principal (lo por requisitar, la existencia, lo por
recibir…), su tope y el equivalente en unidad de Opus, ya convertidos aquí con el valor
`almacen.unidades`. El script `static/js/capturas.js` solo los muestra según la unidad
elegida: nunca convierte. Cuánto es el tope en la de Opus lo dice el módulo de cada operación.

    EnUnidad(opcion, nombre, cifra, tope, en_opus=None, de_opus="", medida=None, acepta=None)
                                                    # .maximo, .opus, .acepta_en_el_campo,
                                                    # .en_el_aviso
    en_cada_unidad(insumo, de_compra, *, cifra_en_opus, topes, medida_en_opus=None, acepta=None)
        -> [EnUnidad]
    en_el_campo(tope) -> str                        # «0» si no hay máx
    en_el_aviso(tope) -> str                        # hacia abajo a 4 decimales: «2.1428»
    equivale_en_opus(cifra_en_opus, de_opus) -> str  # «= 40 bulto de Opus»
    en_su_unidad(nombre, cifra, *, de_compra=None, de_opus="") -> EnUnidad   # la cifra es el tope
    del_documento(documento, cifra) -> EnUnidad   # en la unidad de un renglón de pedido, salida…
    tope_en_cada_unidad(de_compra, tope_en_opus, *, decimales) -> {UnidadDeCompra | None: Decimal}
    contra_la_existencia(insumo, de_compra, existencia, *, decimales)
        -> ([EnUnidad], Molde)                      # la salida y el envío de traspaso
    maximo_en(unidad, partes_en_opus, *, decimales, de_la_obra_en_opus=None) -> Maximo
    tope_de_la_obra(unidad, de_la_obra_en_opus, *, decimales) -> Decimal
    maximo_en_cada_unidad(de_compra, partes_en_opus, *, decimales, de_la_obra_en_opus=None)
        -> {UnidadDeCompra | None: Maximo}
    molde(insumo, *, cifra_en_opus, partes_en_opus, de_la_obra_en_opus=None, medida_en_opus=None,
          aviso="", de_motivo="", acepta_en_opus=None) -> Molde   # en la que se dé de alta
    del_molde(datos, partes) -> ConsultaDelMolde   # lo que manda su consulta, como texto

**El tope del aviso** (`acepta`): en la salida y en el envío de traspaso (`contra_la_existencia`),
cada unidad lleva además lo más que acepta el libro en ella (`almacen.unidades.lo_mas_que_sale`,
una cuenta con la regla de la salida en otra unidad, sin consultas): lo escrito que difiere de la
existencia en menos de 0.00005 de la unidad (y de la de Opus) se la lleva toda, así que 60 PZA de
0.1666666667 M2 se llevan 10 M2 sin avisar, aunque «Máx» escriba 59.999999988, y lo más que
acepta es 60.000049988. El aviso compara contra él y lo escribe hacia abajo a 4 decimales
(`en_el_aviso`): en caja de 7 bulto, con 15 bulto, «2.1428», no «2.1429», que rebasa. Las demás
capturas no lo traen: su aviso compara contra el tope.

**El máx por partes** (`maximo_en`): lo que se reparte entre varias partes (lo por requisitar de
cada lote) se baja a la unidad parte por parte y se suma, para que al capturar el máx cada parte
reciba a lo más lo suyo. Sale igual para las unidades que la página trae y para la recién dada de
alta: por eso el molde no manda un máx ya bajado a los decimales del campo, sino cada parte en la
de Opus.

La consulta del molde manda cada cifra en la de Opus como `cifra.<clave>` (`CIFRA`), cada parte
como `parte` (`PARTE`, repetida), el saldo que limita el máx como `de_la_obra` (`DE_LA_OBRA`) y,
si rebasar pide motivo, `con_motivo` (`CON_MOTIVO`), y, si el aviso compara contra lo que acepta el
libro, la existencia como `acepta` (`ACEPTA`). `almacen:convertir_unidad` la lee con `del_molde` y
responde cada cifra y cada máx por su clave.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.utils.http import urlencode

from almacen.cifras import cifra
from almacen.models import UnidadDeCompra
from almacen.unidades import Cantidad, Unidad, hacia_abajo, lo_mas_que_sale

CERO = Decimal(0)
# La consulta de un molde.
CIFRA = "cifra."  # el prefijo de una cifra en la de Opus
PARTE = "parte"  # el tope en la de Opus de una parte, una vez por parte
DE_LA_OBRA = "de_la_obra"  # el saldo en la de Opus que limita el máx, si lo hay
CON_MOTIVO = "con_motivo"  # si rebasar la suma de las partes pide motivo
ACEPTA = "acepta"  # la existencia en la de Opus, si el aviso compara contra lo que acepta el libro
_EN_EL_AVISO = 4  # los decimales con que el aviso escribe su tope


@dataclass(frozen=True)
class EnUnidad:
    """Una captura vista en una unidad: `opcion` es su valor en el selector («» la de Opus, o
    el pk de la unidad de compra); `tope`, lo más que se captura en ella sin rechazo ni motivo
    (cero o menos: no hay máx); `en_opus`, la cifra principal en la de Opus si esta es otra;
    `de_opus`, el nombre de esa, y `medida`, el total de la barra en que se ve la cifra (la
    explosión, en la requisición), si la hay. `acepta`, si se da, lo más que acepta el libro en
    ella (la salida y el envío de traspaso): el aviso compara contra él en lugar del tope."""

    opcion: str
    nombre: str
    cifra: Decimal
    tope: Decimal
    en_opus: Decimal | None = None
    de_opus: str = ""
    medida: Decimal | None = None
    acepta: Decimal | None = None

    @property
    def maximo(self) -> str:
        return en_el_campo(self.tope)

    @property
    def acepta_en_el_campo(self) -> str:
        """Contra qué compara el aviso, como se escribe en el campo: lo que acepta el libro, o
        vacío si compara contra el tope."""
        return "" if self.acepta is None else en_el_campo(self.acepta)

    @property
    def en_el_aviso(self) -> str:
        """La cifra que dice el aviso: lo que acepta el libro, hacia abajo a 4 decimales; sin
        él, el tope, como se lee."""
        return cifra(self.maximo) if self.acepta is None else en_el_aviso(self.acepta)

    @property
    def es_de_opus(self) -> bool:
        return self.en_opus is None

    @property
    def opus(self) -> str:
        """La referencia en unidad de Opus («= 40 bulto de Opus»); vacía si ya es la de Opus."""
        return "" if self.es_de_opus else equivale_en_opus(self.en_opus, self.de_opus)


def equivale_en_opus(cifra_en_opus: Decimal, de_opus: str) -> str:
    """Una cifra en unidad de Opus como referencia: «= 40 bulto de Opus»."""
    return f"= {cifra(cifra_en_opus)} {de_opus} de Opus"


def en_el_campo(tope: Decimal) -> str:
    """Un tope como se escribe en el campo («0» si no hay máx), con sus decimales tal cual."""
    return f"{tope:f}" if tope > 0 else "0"


def en_el_aviso(tope: Decimal) -> str:
    """Un tope como lo escribe el aviso: hacia abajo a 4 decimales, para no decir una cifra que
    rebasa (2.142857145 caja: «2.1428», no «2.1429»)."""
    return cifra(hacia_abajo(tope, _EN_EL_AVISO), decimales=_EN_EL_AVISO)


def en_cada_unidad(
    insumo,
    de_compra: list[UnidadDeCompra],
    *,
    cifra_en_opus: Decimal,
    topes: Mapping[UnidadDeCompra | None, Decimal],
    medida_en_opus: Decimal | None = None,
    acepta: Mapping[UnidadDeCompra | None, Decimal] | None = None,
) -> list[EnUnidad]:
    """La captura de un insumo en la de Opus y en cada unidad de compra de `de_compra`: la cifra
    principal (y, si se da, el total de su barra) convertidas y el tope ya convertido de cada
    una (`topes`, None: la de Opus). Con `acepta` (`contra_la_existencia`), también lo que
    acepta el libro en cada una."""
    acepta = acepta or {}
    vistas = [
        EnUnidad(
            "",
            insumo.unidad,
            cifra_en_opus,
            topes[None],
            medida=medida_en_opus,
            acepta=acepta.get(None),
        )
    ]
    for unidad in de_compra:
        en = Unidad.de(unidad)
        vistas.append(
            EnUnidad(
                str(unidad.pk),
                unidad.nombre,
                en.desde_opus(cifra_en_opus),
                topes[unidad],
                en_opus=cifra_en_opus,
                de_opus=insumo.unidad,
                medida=None if medida_en_opus is None else en.desde_opus(medida_en_opus),
                acepta=acepta.get(unidad),
            )
        )
    return vistas


def en_su_unidad(
    nombre: str, cifra: Decimal, *, de_compra: Unidad | None = None, de_opus: str = ""
) -> EnUnidad:
    """Una captura en una sola unidad, la del documento (la del pedido, la de la salida…),
    cuya cifra principal (lo por pedir, lo por recibir…), ya en ella, es también su tope (sin
    ceros de relleno). Si es una unidad de compra (`de_compra`, con el factor del documento),
    con el equivalente de la cifra en la de Opus (`de_opus`, su nombre)."""
    en_opus = None if de_compra is None else Cantidad(cifra, de_compra).en_opus
    return EnUnidad("", nombre, cifra, Decimal(cifra).normalize(), en_opus=en_opus, de_opus=de_opus)


def del_documento(documento, cifra: Decimal) -> EnUnidad:
    """`en_su_unidad` en la unidad en que se capturó un documento guardado (un renglón de
    pedido, una salida): `documento.unidad` y, si es una unidad de compra
    (`documento.unidad_de_compra_id`), su factor (`documento.factor`) y la unidad de Opus de su
    insumo (`documento.insumo`). En la de Opus, o en la del artículo de la bolsa, sin
    equivalente."""
    if documento.unidad_de_compra_id is None:
        return en_su_unidad(documento.unidad, cifra)
    return en_su_unidad(
        documento.unidad,
        cifra,
        de_compra=Unidad(documento.unidad, documento.factor),
        de_opus=documento.insumo.unidad,
    )


@dataclass(frozen=True)
class Molde:
    """Una captura en la unidad que la página aún no trae (la que se da de alta en la ventana
    «Otra unidad…»), por llenar (`almacen/_molde_de_unidad.html`, o el bloque del paso 4 de la
    requisición): `static/js/capturas.js` le pide al almacén (`almacen:convertir_unidad`) su
    cifra principal y su tope desde los de la de Opus (`en_opus`, la consulta: `cifra.cifra`,
    cada `parte` y las demás que traiga) y con ellos arma su data-en-unidad. `opus`: la cifra
    principal en la de Opus, como referencia («= 10 bulto de Opus»). `aviso` y `de_motivo`: los
    de rebasar, con sus «{…}» por llenar, si los arma quien captura (la requisición). `acepta`:
    si su aviso compara contra lo que acepta el libro, que el almacén manda como `acepta`."""

    en_opus: str
    opus: str
    aviso: str = ""
    de_motivo: str = ""
    acepta: bool = False


def molde(
    insumo,
    *,
    cifra_en_opus: Decimal,
    partes_en_opus: list[Decimal],
    de_la_obra_en_opus: Decimal | None = None,
    medida_en_opus: Decimal | None = None,
    aviso: str = "",
    de_motivo: str = "",
    acepta_en_opus: Decimal | None = None,
) -> Molde:
    """El molde de la captura de un insumo cuya cifra principal es `cifra_en_opus` (la
    existencia, lo por requisitar…) y cuyo máx sale de `partes_en_opus` y `de_la_obra_en_opus`
    (`maximo_en`). Con `medida_en_opus`, también el total de su barra (`cifra.medida`); con
    `de_motivo`, también lo más que se captura sin motivo (`sin-motivo`); con `acepta_en_opus`
    (la existencia), también lo que acepta el libro (`almacen.unidades.lo_mas_que_sale`)."""
    cifras = {"cifra": cifra_en_opus, "medida": medida_en_opus}
    consulta = [
        *((CIFRA + k, f"{v:f}") for k, v in cifras.items() if v is not None),
        *((PARTE, en_el_campo(p)) for p in partes_en_opus),
    ]
    if de_la_obra_en_opus is not None:
        consulta.append((DE_LA_OBRA, en_el_campo(de_la_obra_en_opus)))
    if de_motivo:
        consulta.append((CON_MOTIVO, "1"))
    if acepta_en_opus is not None:
        consulta.append((ACEPTA, f"{acepta_en_opus:f}"))
    opus = equivale_en_opus(cifra_en_opus, insumo.unidad)
    return Molde(urlencode(consulta), opus, aviso, de_motivo, acepta_en_opus is not None)


@dataclass(frozen=True)
class ConsultaDelMolde:
    """Lo que manda la consulta de un molde (`molde`), como texto: sus `cifras` en la de Opus, por
    clave; sus `partes` y `de_la_obra`, también en ella; si rebasar pide motivo, y la existencia
    contra la que se mide lo que acepta el libro (`acepta`), si el aviso compara contra él."""

    cifras: dict[str, str]
    partes: list[str]
    de_la_obra: str | None
    con_motivo: bool
    acepta: str | None = None


def del_molde(datos: Mapping[str, str], partes: list[str]) -> ConsultaDelMolde:
    """`datos`, la consulta; `partes`, sus valores de `PARTE`, que se repite."""
    return ConsultaDelMolde(
        {k.removeprefix(CIFRA): v for k, v in datos.items() if k.startswith(CIFRA)},
        partes,
        datos.get(DE_LA_OBRA),
        CON_MOTIVO in datos,
        datos.get(ACEPTA),
    )


def tope_en_cada_unidad(
    de_compra: list[UnidadDeCompra], tope_en_opus: Decimal, *, decimales: int
) -> dict[UnidadDeCompra | None, Decimal]:
    """Un tope en unidad de Opus (la existencia…) en la de Opus (None) y en cada unidad de
    compra, hacia abajo (`Unidad.tope_desde_opus`) a los `decimales` del campo y sin ceros de
    relleno."""
    return {
        unidad: Unidad.de(unidad).tope_desde_opus(tope_en_opus, decimales).normalize()
        for unidad in [None, *de_compra]
    }


def contra_la_existencia(
    insumo,
    de_compra: list[UnidadDeCompra],
    existencia: Decimal,
    *,
    decimales: int,
) -> tuple[list[EnUnidad], Molde]:
    """Una captura que saca el insumo del almacén (la salida, el envío de traspaso), en la de Opus
    y en cada unidad de compra de `de_compra`, y su molde (la que se dé de alta): su cifra y su
    tope son la `existencia` (el libro no deja sacar más), a los `decimales` del campo, y su
    aviso compara contra lo más que acepta el libro en cada una (`lo_mas_que_sale`), que en otra
    unidad pasa del tope por el residuo de convertir."""
    en_cada = tope_en_cada_unidad(de_compra, existencia, decimales=decimales)
    acepta = {
        unidad: lo_mas_que_sale(Unidad.de(unidad), existencia, decimales=decimales)
        for unidad in [None, *de_compra]
    }
    return (
        en_cada_unidad(insumo, de_compra, cifra_en_opus=existencia, topes=en_cada, acepta=acepta),
        molde(
            insumo,
            cifra_en_opus=existencia,
            partes_en_opus=[en_cada[None]],
            acepta_en_opus=existencia,
        ),
    )


@dataclass(frozen=True)
class Maximo:
    """El máx de una captura en una unidad (`tope`) y lo más que acepta sin motivo (`sin_motivo`,
    la suma de sus partes). Son distintos cuando el saldo de la obra, con compras previas sin
    partida, es menor: el máx no lo rebasa, pero rebasarlo no pide motivo."""

    tope: Decimal
    sin_motivo: Decimal

    @property
    def lo_limita_la_obra(self) -> bool:
        return self.tope < self.sin_motivo


def maximo_en(
    unidad: Unidad,
    partes_en_opus: list[Decimal],
    *,
    decimales: int,
    de_la_obra_en_opus: Decimal | None = None,
) -> Maximo:
    """El máx de una captura en `unidad`, hacia abajo a los `decimales` del campo; cero si no
    queda nada.

    Lo más sin motivo es cada parte hacia abajo, sumada; el máx, eso o, si el saldo de la obra
    (`de_la_obra_en_opus`, bajado de una vez) es menor, ese. Van escritos con los decimales con que
    se escriben exactas sus partes (dos lotes de 0.5 caja: «1.0», no «1»), así que capturar el máx
    tal cual ya se reparte a esos decimales (`compras.requisiciones.repartir`). Con «1» también le
    da 0.5 a cada lote: si en enteros alguna parte pasa de lo suyo, baja a décimos (spec #753)."""
    partes = [max(unidad.tope_desde_opus(p, decimales), CERO) for p in partes_en_opus]
    sin_motivo = sum(partes, CERO)
    tope = sin_motivo
    if de_la_obra_en_opus is not None:
        tope = min(tope, tope_de_la_obra(unidad, de_la_obra_en_opus, decimales=decimales))
    return Maximo(_con_los_decimales_de(tope, partes), _con_los_decimales_de(sin_motivo, partes))


def tope_de_la_obra(unidad: Unidad, de_la_obra_en_opus: Decimal, *, decimales: int) -> Decimal:
    """El saldo de la obra (`de_la_obra_en_opus`) como tope en `unidad`: hacia abajo a los
    `decimales` del campo, y cero si no queda nada. Es el que limita el máx (`maximo_en`) y el
    que avisa en «Agregar por insumo», que no tiene máx."""
    return max(unidad.tope_desde_opus(de_la_obra_en_opus, decimales), CERO)


def maximo_en_cada_unidad(
    de_compra: list[UnidadDeCompra],
    partes_en_opus: list[Decimal],
    *,
    decimales: int,
    de_la_obra_en_opus: Decimal | None = None,
) -> dict[UnidadDeCompra | None, Maximo]:
    """`maximo_en` en la de Opus (None) y en cada unidad de compra."""
    return {
        unidad: maximo_en(
            Unidad.de(unidad),
            partes_en_opus,
            decimales=decimales,
            de_la_obra_en_opus=de_la_obra_en_opus,
        )
        for unidad in [None, *de_compra]
    }


def _con_los_decimales_de(tope: Decimal, partes: list[Decimal]) -> Decimal:
    """`tope`, escrito con los menos decimales con que se escriben exactos él y cada parte. No
    redondea: solo le pone o le quita ceros."""
    decimales = max(max(-v.normalize().as_tuple().exponent, 0) for v in [tope, *partes])
    return tope.quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)
