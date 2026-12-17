"""La tabla de la comparación por línea en «Ligar facturas al pedido» (spec #129, ticket #143) y
los pares de la barra de «Pedidos por facturar» (spec #150, ticket #157): lo que las pantallas y la
respuesta parcial de las casillas pintan de `compras.comparacion_por_linea`. No calcula ninguna
cifra ni reimplementa la regla de emparejar: solo arma lo que se pinta y decide qué líneas se ven.

    comparar(pedido, candidatas, marcadas, desplegadas) -> (Comparacion, {pk: Comparacion})
    de(conjunto, solas, *, todas, ve_costos) -> Tabla
    pares(comparacion, *, ve_costos) -> Pares    # la barra desplegada y su resumen

`comparar` pide, en una sola llamada a `comparacion_por_linea.de_varios` (consultas fijas), la
comparación de las marcadas juntas (las candidatas marcadas, en pesos) y la de cada desplegada sin
marcar sola contra las ligadas. «Esta factura» de la tabla suma solo las marcadas; la comparación
sola de una desplegada va en su cuerpo y no entra a la tabla.

Qué líneas se ven. La tabla trae todas; cada una lleva los pk de las candidatas que la tocan (las
marcadas, en la comparación de todas juntas, y cada desplegada sin marcar, en la suya sola), y se
ven solo las tocadas, más las de un empate de un concepto de una ligada («no se sabe cuánto queda»),
que se ven siempre. Se ven todas si se pide (`todas`: «Ver las N líneas del pedido») o si ninguna
línea está tocada (nada marcado ni desplegado). Solo cuando se ven todas, dicen «no viene en esta
factura» las que la comparación marca así.

Las cifras en pesos de la comparación (ya facturado, esta factura y queda de cada línea, y la suma
de lo que no está en el pedido) llegan solo con `ve_costos`; los conceptos de la factura, con sus
importes, a todos, como en la bandeja de facturas.

Los pares de la barra (`pares`), de la comparación de las marcadas juntas. Un par por cada concepto
de las marcadas que cae en una línea, también en un grupo, en un empate o en el concepto sin
desglose (en cada una de sus líneas), agrupados por línea: solo las líneas que tocan las marcadas,
en su orden, y en cada una sus conceptos en el orden en que entraron (los del empate al final). La
línea dice lo que sigue pedido, su precio (solo con `ve_costos`), lo recibido, lo ya facturado con
los folios de las ligadas que la cubren y cómo quedaría con estas; el par, el veredicto con su
texto y sus casillas (`ConceptoComparado.casillas`), la regla que lo emparejó y la nota «IVA a otra
tasa»; sin casillas (el empate y el concepto sin desglose), el texto de su marca. Aparte van los
anticipos, que no se comparan por línea; los conceptos que no están en el pedido, con su suma sin
IVA y con su IVA (solo con `ve_costos`); y las líneas que no tocan, que dicen si no vienen en esta
factura o si no se sabe cuánto les queda.

El resumen de la barra plegada (`Pares.resumen`, ticket #158) cuenta los conceptos de las marcadas,
no las líneas, cada uno una vez, por su veredicto: «N conceptos: N coinciden en todo · N sin
asegurar · N con diferencias · N no están en el pedido». El empate y el concepto sin desglose,
que no llevan veredicto, cuentan como «sin asegurar»; el anticipo no se compara y no se cuenta. Las
cuentas en cero no salen. Con el veredicto que da `ve_costos`: sin él, ninguno es verde.
"""

from dataclasses import dataclass
from decimal import Decimal

from compras import comparacion_por_linea
from compras.comparacion_por_linea import (
    Casilla,
    Casillas,
    Cifras,
    Comparacion,
    ConceptoComparado,
    Estado,
    LineaComparada,
    Marca,
    Pareja,
    Veredicto,
)
from compras.models import Comprobante, Pedido


@dataclass(frozen=True)
class Cifra:
    """Una de «ya facturado · esta factura · queda» de una línea: la cantidad en la unidad de la
    línea (None si la línea trae dos cantidades, que no se suman) y los pesos sin IVA (None a quien
    no ve costos)."""

    cantidad: Decimal | None
    unidad: str
    pesos: Decimal | None


@dataclass(frozen=True)
class ConceptoEnLaTabla:
    """Un concepto de la factura: `lineas`, los números de las de su pareja (o, en un empate, los
    de las posibles); `por_que`, el paso que formó la pareja; `marca`, su texto."""

    folio: str
    descripcion: str
    numero: str  # el de identificación
    cantidad: Decimal
    unidad: str
    importe: Decimal  # sin IVA, neto de descuento: un monto de la factura
    lineas: tuple[int, ...]
    por_que: str | None
    marca: str


@dataclass(frozen=True)
class LineaEnLaTabla:
    """Una línea del pedido en la comparación.

    ya, esta, queda   # `Cifra`: ya facturado (las ligadas), esta factura y lo que queda
    dos_cantidades    # lo llegado en una unidad que no es segura contra la de la línea
    en_conceptos      # cuántos conceptos de esta factura recibe
    de                # lo que le quedaba en cantidad antes de esta factura: «188 de 188»
    conceptos         # los de esta factura que caen en ella, también los de un empate
    tocan             # los pk de las candidatas que la tocan
    """

    numero: int
    clave: str
    descripcion: str
    unidad: str
    sigue_pedido: Decimal
    ya: Cifra
    esta: Cifra
    queda: Cifra
    dos_cantidades: tuple[tuple[Decimal, str], ...]
    en_conceptos: int
    de: Decimal | None
    marca: str | None
    conceptos: tuple[ConceptoEnLaTabla, ...]
    no_viene: bool
    no_se_sabe: bool
    tocan: tuple[int, ...]
    a_la_vista: bool


@dataclass(frozen=True)
class Sola:
    """La comparación sola de una desplegada sin marcar contra las ligadas, para su cuerpo: sus
    conceptos y las líneas que toca."""

    conceptos: tuple[ConceptoEnLaTabla, ...]
    lineas: tuple[LineaEnLaTabla, ...]


@dataclass(frozen=True)
class Tabla:
    """La tabla: sus líneas (todas, cada una con si se ve), si se ven todas, el aviso único, los
    conceptos de las marcadas que no están en el pedido con su suma (None a quien no ve costos) y
    la comparación sola de cada desplegada sin marcar (por pk)."""

    lineas: tuple[LineaEnLaTabla, ...]
    todas: bool
    sin_linea_en_las_ligadas: int
    no_estan: tuple[ConceptoEnLaTabla, ...]
    sin_iva_de_los_que_no_estan: Decimal | None
    con_iva_de_los_que_no_estan: Decimal | None
    solas: dict[int, Sola]

    @property
    def cuantas(self) -> int:
        return len(self.lineas)


def comparar(
    pedido: Pedido, candidatas: list[Comprobante], marcadas: set[int], desplegadas: set[int]
) -> tuple[Comparacion, dict[int, Comparacion]]:
    """La comparación de las candidatas marcadas juntas y la de cada desplegada sin marcar sola,
    por pk, en una sola llamada. Las que no son candidatas no entran."""
    juntas = [f for f in candidatas if f.pk in marcadas]
    solas = [f for f in candidatas if f.pk in desplegadas and f.pk not in marcadas]
    conjunto, *de_cada_una = comparacion_por_linea.de_varios(
        [(pedido, juntas), *((pedido, [f]) for f in solas)]
    )
    return conjunto, {f.pk: c for f, c in zip(solas, de_cada_una, strict=True)}


def de(
    conjunto: Comparacion, solas: dict[int, Comparacion], *, todas: bool, ve_costos: bool
) -> Tabla:
    """La tabla de `conjunto` (las marcadas juntas), con las desplegadas sin marcar de `solas`."""
    tocan = [set(linea.facturas) for linea in conjunto.lineas]
    for pk, sola in solas.items():
        for de_la_linea, linea in zip(tocan, sola.lineas, strict=True):
            if pk in linea.facturas:
                de_la_linea.add(pk)
    todas = todas or not any(tocan)
    empates = _empates(conjunto)
    lineas = tuple(
        _linea(
            linea,
            ve_costos=ve_costos,
            conceptos=(*linea.conceptos_de_esta_factura, *empates.get(linea.numero, ())),
            tocan=tuple(sorted(suyas)),
            todas=todas,
        )
        for linea, suyas in zip(conjunto.lineas, tocan, strict=True)
    )
    return Tabla(
        lineas=lineas,
        todas=todas,
        sin_linea_en_las_ligadas=conjunto.sin_linea_en_las_ligadas,
        no_estan=tuple(_concepto(c) for c in conjunto.no_estan_en_el_pedido),
        sin_iva_de_los_que_no_estan=conjunto.sin_iva_de_los_que_no_estan if ve_costos else None,
        con_iva_de_los_que_no_estan=conjunto.con_iva_de_los_que_no_estan if ve_costos else None,
        solas={
            pk: sola
            for pk, comparacion in solas.items()
            if (sola := _sola(comparacion, pk, ve_costos=ve_costos)) is not None
        },
    )


def _empates(comparacion: Comparacion) -> dict[int, list[ConceptoComparado]]:
    """Los conceptos de las que se suman que quedaron en empate, por cada una de sus líneas
    posibles: van junto a cada una, con «puede ser de la línea N o de la M», y no suman."""
    por_linea: dict[int, list[ConceptoComparado]] = {}
    for factura in comparacion.se_suman:
        for concepto in factura.conceptos:
            if concepto.en_empate and not concepto.tiene_pareja:
                for linea in concepto.lineas_posibles:
                    por_linea.setdefault(linea.numero, []).append(concepto)
    return por_linea


def _sola(comparacion: Comparacion, pk: int, *, ve_costos: bool) -> Sola | None:
    """None si no entró a la comparación (una en otra moneda)."""
    factura = comparacion.factura(pk)
    if factura is None:
        return None
    return Sola(
        conceptos=tuple(_concepto(c) for c in factura.conceptos),
        lineas=tuple(
            _linea(
                linea,
                ve_costos=ve_costos,
                conceptos=linea.conceptos_de_esta_factura,
                tocan=(pk,),
                todas=False,
            )
            for linea in comparacion.lineas
            if pk in linea.facturas
        ),
    )


def _linea(
    linea: LineaComparada,
    *,
    ve_costos: bool,
    conceptos: tuple[ConceptoComparado, ...],
    tocan: tuple[int, ...],
    todas: bool,
) -> LineaEnLaTabla:
    dos_cantidades = (*linea.ya_facturado.otras, *linea.esta_factura.otras)
    en_conceptos = len(linea.conceptos_de_esta_factura)

    def en_pantalla(cifras: Cifras) -> Cifra:
        return Cifra(
            cantidad=None if dos_cantidades else cifras.cantidad,
            unidad=linea.unidad,
            pesos=cifras.importe if ve_costos else None,
        )

    return LineaEnLaTabla(
        numero=linea.numero,
        clave=linea.linea.clave,
        descripcion=linea.descripcion,
        unidad=linea.unidad,
        sigue_pedido=linea.sigue_pedido,
        ya=en_pantalla(linea.ya_facturado),
        esta=en_pantalla(linea.esta_factura),
        queda=en_pantalla(linea.queda),
        dos_cantidades=dos_cantidades,
        en_conceptos=en_conceptos,
        de=None if dos_cantidades else linea.quedaba.cantidad,
        marca=linea.marca.value if linea.marca else None,
        conceptos=tuple(_concepto(c) for c in conceptos),
        no_viene=todas and linea.no_viene_en_esta_factura,
        no_se_sabe=linea.no_se_sabe_cuanto_queda,
        tocan=tocan,
        a_la_vista=todas or bool(tocan) or linea.no_se_sabe_cuanto_queda,
    )


def _concepto(concepto: ConceptoComparado) -> ConceptoEnLaTabla:
    lineas = concepto.lineas if concepto.tiene_pareja else concepto.lineas_posibles
    return ConceptoEnLaTabla(
        folio=concepto.factura.folio_mostrado,
        descripcion=concepto.descripcion,
        numero=concepto.numero,
        cantidad=concepto.cantidad,
        unidad=concepto.unidad,
        importe=concepto.importe,
        lineas=tuple(linea.numero for linea in lineas),
        por_que=concepto.por_que.value if concepto.por_que else None,
        marca=concepto.texto,
    )


# Los pares de la barra de «Pedidos por facturar» (ticket #157).

_ICONOS = {Estado.COINCIDE: "✓", Estado.DISTINTO: "✗", Estado.PARCIAL: "◐", Estado.SIN_DATO: "—"}


@dataclass(frozen=True)
class CasillaDelPar:
    """Una casilla de un par: su dato (`sku`, `cantidad` o `precio`, su marca), su rótulo, su
    estado (el nombre de su `Estado` en minúsculas: su color), su ícono (✓ ✗ ◐ —) y lo que dice."""

    dato: str
    rotulo: str
    estado: str
    icono: str
    texto: str


@dataclass(frozen=True)
class Par:
    """Un concepto de las marcadas junto a su línea: su folio, su descripción, su número de
    identificación, su cantidad en su unidad y su importe sin IVA, neto de descuento (None a quien
    no ve costos: es una cifra en pesos del par). Con casillas, su veredicto (`verde`, `ambar` o
    `azul`), su texto y sus casillas; sin ellas, `veredicto` None y el texto de su marca de hoy.
    `por_que`, la regla que formó la pareja («por SKU»); `en_grupo_con`, las otras líneas de su
    grupo. `concepto`, el pk de su concepto; `tomar`, lo que la pantalla le agrega: su «Tomar …
    como SKU» (ticket #159), o None."""

    concepto: int
    folio: str
    descripcion: str
    numero: str
    cantidad: Decimal
    unidad: str
    importe: Decimal | None
    veredicto: str | None
    texto: str
    casillas: tuple[CasillaDelPar, ...]
    por_que: str | None
    iva_a_otra_tasa: bool
    en_grupo_con: tuple[int, ...] = ()
    tomar: object | None = None


@dataclass(frozen=True)
class LineaDeLaBarra:
    """Una línea del pedido en la barra: su número (desde 1), lo que sigue pedido en su unidad, su
    precio (None a quien no ve costos), lo recibido neto, lo ya facturado (`ya`, con lo que llegó
    en otras unidades, que no se suma) y los folios de las ligadas que la cubren, lo que le traen
    estas (`con_estas`, igual) y lo que queda (None si no se sabe: un empate de una ligada o dos
    cantidades; negativo si rebasa). `pares`: los conceptos de las marcadas que caen en ella;
    vacío en una que no tocan, que dice si no viene en esta factura (`no_viene`). `clave`, la del
    insumo del pedido (`InsumoDelPedido.clave`)."""

    numero: int
    clave: str
    descripcion: str
    sku: str
    unidad: str
    sigue_pedido: Decimal
    precio: Decimal | None
    recibido: Decimal
    ya: Decimal
    ya_en_otras: tuple[tuple[Decimal, str], ...]
    ya_de: tuple[str, ...]
    con_estas: Decimal
    con_estas_en_otras: tuple[tuple[Decimal, str], ...]
    queda: Decimal | None
    no_se_sabe: bool
    no_viene: bool
    pares: tuple[Par, ...]

    @property
    def rebasa(self) -> Decimal | None:
        """Por cuánto rebasa con estas lo que sigue pedido, o None si no lo rebasa."""
        return -self.queda if self.queda is not None and self.queda < 0 else None


@dataclass(frozen=True)
class Pares:
    """Lo que pinta la barra desplegada: los folios de las que se comparan (las marcadas en
    pesos), las líneas que tocan con sus pares, los anticipos (`sin_linea`), los conceptos que no
    están en el pedido con su suma (None a quien no ve costos), las líneas que no tocan y el
    resumen por veredicto de la barra plegada."""

    folios: tuple[str, ...]
    lineas: tuple[LineaDeLaBarra, ...]
    sin_linea: tuple[Par, ...]
    no_estan: tuple[Par, ...]
    sin_iva_de_los_que_no_estan: Decimal | None
    con_iva_de_los_que_no_estan: Decimal | None
    no_vienen: tuple[LineaDeLaBarra, ...]
    resumen: str


def pares(comparacion: Comparacion, *, ve_costos: bool) -> Pares:
    """Los pares de `comparacion` (la de las marcadas juntas, pedida con el mismo `ve_costos`)."""
    empates = _empates(comparacion)
    lineas = [
        _linea_de_la_barra(
            linea,
            (*linea.conceptos_de_esta_factura, *empates.get(linea.numero, ())),
            ve_costos=ve_costos,
        )
        for linea in comparacion.lineas
    ]
    return Pares(
        folios=tuple(f.factura.folio_mostrado for f in comparacion.se_suman),
        lineas=tuple(linea for linea in lineas if linea.pares),
        sin_linea=tuple(
            _par(c, ve_costos=ve_costos)
            for f in comparacion.se_suman
            for c in f.conceptos
            if c.es_anticipo
        ),
        no_estan=tuple(_par(c, ve_costos=ve_costos) for c in comparacion.no_estan_en_el_pedido),
        sin_iva_de_los_que_no_estan=comparacion.sin_iva_de_los_que_no_estan if ve_costos else None,
        con_iva_de_los_que_no_estan=comparacion.con_iva_de_los_que_no_estan if ve_costos else None,
        no_vienen=tuple(linea for linea in lineas if not linea.pares),
        resumen=_resumen(comparacion),
    )


# Lo que dice el resumen de cada cuenta, en su orden: (singular, plural).
_EN_EL_RESUMEN = (
    (Veredicto.VERDE, "coincide en todo", "coinciden en todo"),
    (Veredicto.AZUL, "sin asegurar", "sin asegurar"),
    (Veredicto.AMBAR, "con diferencias", "con diferencias"),
    (Marca.NO_ESTA_EN_EL_PEDIDO, "no está en el pedido", "no están en el pedido"),
)


def _resumen(comparacion: Comparacion) -> str:
    """«10 conceptos: 2 coinciden en todo · 3 sin asegurar · 4 con diferencias · 1 no está en el
    pedido»: cada concepto de las que se suman una vez, sin los anticipos y sin las cuentas en
    cero."""
    cuentas = {cuenta: 0 for cuenta, _, _ in _EN_EL_RESUMEN}
    for factura in comparacion.se_suman:
        for concepto in factura.conceptos:
            if not concepto.es_anticipo:
                cuentas[_cuenta(concepto)] += 1
    total = sum(cuentas.values())
    partes = [
        f"{n} {uno if n == 1 else varios}"
        for cuenta, uno, varios in _EN_EL_RESUMEN
        if (n := cuentas[cuenta])
    ]
    return f"{total} concepto{'' if total == 1 else 's'}: " + " · ".join(partes)


def _cuenta(concepto: ConceptoComparado) -> Veredicto | Marca:
    """Dónde cuenta: su veredicto; sin él, «no está en el pedido» o, el empate y el concepto sin
    desglose, «sin asegurar»."""
    if concepto.veredicto is not None:
        return concepto.veredicto
    if concepto.marca == Marca.NO_ESTA_EN_EL_PEDIDO:
        return Marca.NO_ESTA_EN_EL_PEDIDO
    return Veredicto.AZUL


def _linea_de_la_barra(
    linea: LineaComparada, conceptos: tuple[ConceptoComparado, ...], *, ve_costos: bool
) -> LineaDeLaBarra:
    del_pedido = linea.linea
    ya, esta = linea.ya_facturado, linea.esta_factura
    return LineaDeLaBarra(
        numero=linea.numero,
        clave=del_pedido.clave,
        descripcion=linea.descripcion,
        sku=linea.sku,
        unidad=linea.unidad,
        sigue_pedido=linea.sigue_pedido,
        precio=del_pedido.precio if ve_costos else None,
        recibido=del_pedido.recibido_neto,
        ya=ya.cantidad,
        ya_en_otras=ya.otras,
        # Las ligadas cuyos conceptos cayeron en ella, en el orden en que entraron.
        ya_de=tuple(dict.fromkeys(c.factura.folio_mostrado for c in linea.conceptos if c.ligada)),
        con_estas=esta.cantidad,
        con_estas_en_otras=esta.otras,
        queda=None
        if linea.no_se_sabe_cuanto_queda or ya.otras or esta.otras
        else linea.queda.cantidad,
        no_se_sabe=linea.no_se_sabe_cuanto_queda,
        no_viene=linea.no_viene_en_esta_factura,
        pares=tuple(_par(c, en=linea, ve_costos=ve_costos) for c in conceptos),
    )


def _par(concepto: ConceptoComparado, en: LineaComparada | None = None, *, ve_costos: bool) -> Par:
    """`concepto` en el par de la línea `en` (en el de un anticipo o de uno que no está en el
    pedido, sin línea)."""
    casillas = concepto.casillas
    return Par(
        concepto=concepto.concepto.pk,
        folio=concepto.factura.folio_mostrado,
        descripcion=concepto.descripcion,
        numero=concepto.numero,
        cantidad=concepto.cantidad,
        unidad=concepto.unidad,
        importe=concepto.importe if ve_costos else None,
        veredicto=casillas.veredicto.name.lower() if casillas else None,
        texto=casillas.texto if casillas else concepto.texto,
        casillas=_casillas_del_par(casillas) if casillas else (),
        por_que=concepto.por_que.value if concepto.por_que else None,
        iva_a_otra_tasa=concepto.iva_a_otra_tasa,
        en_grupo_con=tuple(linea.numero for linea in concepto.lineas if linea is not en)
        if concepto.pareja == Pareja.GRUPO
        else (),
    )


def _casillas_del_par(casillas: Casillas) -> tuple[CasillaDelPar, ...]:
    """Las tres, en su orden; la de precio, solo si se calculó (a quien ve costos)."""
    return tuple(
        _casilla_del_par(dato, rotulo, casilla)
        for dato, rotulo, casilla in (
            ("sku", "SKU", casillas.sku),
            ("cantidad", "Cantidad", casillas.cantidad),
            ("precio", "Precio", casillas.precio),
        )
        if casilla is not None
    )


def _casilla_del_par(dato: str, rotulo: str, casilla: Casilla) -> CasillaDelPar:
    return CasillaDelPar(
        dato=dato,
        rotulo=rotulo,
        estado=casilla.estado.name.lower(),
        icono=_ICONOS[casilla.estado],
        texto=casilla.texto,
    )
