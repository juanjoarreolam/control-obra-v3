"""Los pares de la barra de «Pedidos por facturar» (spec #150, ticket #157): lo que la pestaña y
la respuesta parcial de las casillas pintan de `compras.comparacion_por_linea`. No calcula ninguna
cifra ni reimplementa la regla de emparejar: solo arma lo que se pinta.

    pares(comparacion, *, ve_costos) -> Pares    # la barra desplegada y su resumen
    ICONOS                                       # el de cada `Estado` de una casilla: ✓ ✗ ◐ —

Los pares de la barra (`pares`), de la comparación de las marcadas juntas. Un par por cada concepto
de las marcadas que cae en una línea, también en un grupo, en un empate o en el concepto sin
desglose (en cada una de sus líneas), agrupados por línea: solo las líneas que tocan las marcadas,
en su orden, y en cada una sus conceptos en el orden en que entraron (los del empate al final). La
línea dice lo que sigue pedido, su precio (solo con `ve_costos`), lo recibido, lo ya facturado con
los folios de las ligadas que la cubren y cómo quedaría con estas (cuánto queda, o por qué no se
sabe, lo contesta la comparación: aquí no se decide); el par, el veredicto con su texto y sus
casillas (`ConceptoComparado.casillas`), la regla que lo emparejó y la nota «IVA a otra tasa»; sin
casillas (el empate y el concepto sin desglose), el texto de su marca. Aparte van los anticipos,
que no se comparan por línea; los conceptos que no están en el pedido, con su suma sin IVA y con su
IVA (solo con `ve_costos`); y las líneas que no tocan, que dicen si no vienen en esta factura (con
lo que les queda, o por cuánto las rebasaron las ligadas), si no se sabe cuánto les queda o, la que
las ligadas ya cubrieron, que quedó facturada completa y, solo con `ve_costos`, al lado las piezas
que quedan o que sobran, o que no se sabe (ticket #203); sin ningún concepto que se compare (solo
facturas en otra moneda o solo anticipos), no van (decisión 6 de #163). Las cifras en pesos llegan
solo con `ve_costos`; los conceptos de la factura, a todos, como en la bandeja de facturas.

A quien no ve costos, la comparación solo empareja por SKU y por cantidad (enmienda del 2026-12-21
del ADR 0034), así que decir que un concepto no está en el pedido podría ser falso: se le dice lo
que pasó. El concepto sin pareja dice «sin pareja por SKU ni cantidad», y su bloque se titula
«Sin pareja por SKU ni cantidad»; la línea que no tocan dice «sin pareja en esta factura», y su
bloque, «Ver la línea sin pareja en estas facturas» o «Ver las N líneas sin pareja en estas
facturas». Quien ve costos lee los textos de siempre. La regla que formó la pareja se le sigue
diciendo solo si fue el SKU.

El resumen de la barra plegada (`Pares.resumen`, ticket #158) cuenta los conceptos de las marcadas,
no las líneas, cada uno una vez, por su veredicto: «N conceptos: N coinciden en todo · N sin
asegurar · N con diferencias · N no están en el pedido» («N sin pareja», a quien no ve costos). El
empate y el concepto sin desglose, que no llevan veredicto, cuentan como «sin asegurar»; el
anticipo no se compara y no se cuenta. Las cuentas en cero no salen, y sin ningún concepto que
contar (solo un anticipo o una factura en otra moneda) no sale el resumen. Con el veredicto que da
`ve_costos`: sin él, ninguno es verde.
"""

from dataclasses import dataclass
from decimal import Decimal

from compras.comparacion_por_linea import (
    Casilla,
    Casillas,
    Comparacion,
    ConceptoComparado,
    CuantoQueda,
    Estado,
    LineaComparada,
    Marca,
    Pareja,
    PorQue,
    Veredicto,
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


# Los pares de la barra de «Pedidos por facturar» (ticket #157).

ICONOS = {Estado.COINCIDE: "✓", Estado.DISTINTO: "✗", Estado.PARCIAL: "◐", Estado.SIN_DATO: "—"}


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
    `por_que`, la regla que formó la pareja («por SKU»; a quien no ve costos, solo esa);
    `en_grupo_con`, las otras líneas de su grupo. `concepto`, el pk de su concepto; `tomar`, lo que
    la pantalla le agrega: su «Tomar … como SKU» (ticket #159), o None."""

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
    estas (`con_estas`, igual) y lo que queda con ellas, como lo contesta la comparación
    (`LineaComparada.cuanto_queda`: la cantidad, o por qué no se sabe). `pares`: los conceptos de
    las marcadas que caen en ella; vacío en una que no tocan, que dice si es de un empate de una
    ligada (`CuantoQueda.en_empate`) o si no viene en esta factura (`no_viene`); si ninguna, es
    que las ligadas la dejaron facturada completa. `al_lado_de_completa`: solo en esa, lo que se
    dice junto a eso (su `cuanto_queda`); None a quien no ve costos y si es casi nada
    (`CuantoQueda.es_casi_nada`). `clave`, la del insumo del pedido (`InsumoDelPedido.clave`)."""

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
    cuanto_queda: CuantoQueda
    no_viene: bool
    al_lado_de_completa: CuantoQueda | None
    pares: tuple[Par, ...]


@dataclass(frozen=True)
class Pares:
    """Lo que pinta la barra desplegada: los folios de las que se comparan (las marcadas en
    pesos), las líneas que tocan con sus pares, los anticipos (`sin_linea`), los conceptos que no
    están en el pedido con su suma (None a quien no ve costos), las líneas que no tocan (ninguna
    si no se compara ningún concepto: solo facturas en otra moneda o solo anticipos) y el
    resumen por veredicto de la barra plegada ("" sin ningún concepto que contar: no sale). Sus
    textos, según quien mira: el título de los que no están (`titulo_de_los_que_no_estan`), lo
    que dice cada línea que no tocan (`la_que_no_viene`) y lo que abre su bloque
    (`ver_las_que_no_vienen`, "" sin ninguna)."""

    folios: tuple[str, ...]
    lineas: tuple[LineaDeLaBarra, ...]
    sin_linea: tuple[Par, ...]
    no_estan: tuple[Par, ...]
    sin_iva_de_los_que_no_estan: Decimal | None
    con_iva_de_los_que_no_estan: Decimal | None
    no_vienen: tuple[LineaDeLaBarra, ...]
    resumen: str
    titulo_de_los_que_no_estan: str
    la_que_no_viene: str
    ver_las_que_no_vienen: str


def pares(comparacion: Comparacion, *, ve_costos: bool) -> Pares:
    """Los pares de `comparacion` (la de las marcadas juntas, pedida con el mismo `ve_costos`)."""
    textos = _textos(ve_costos)
    empates = _empates(comparacion)
    lineas = [
        _linea_de_la_barra(
            linea,
            (*linea.conceptos_de_esta_factura, *empates.get(linea.numero, ())),
            ve_costos=ve_costos,
        )
        for linea in comparacion.lineas
    ]
    no_vienen = (
        tuple(linea for linea in lineas if not linea.pares)
        if comparacion.conceptos_que_se_comparan
        else ()
    )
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
        no_vienen=no_vienen,
        resumen=_resumen(comparacion, textos),
        titulo_de_los_que_no_estan=textos.titulo_de_los_que_no_estan,
        la_que_no_viene=textos.la_que_no_viene,
        ver_las_que_no_vienen=textos.ver_las_que_no_vienen(len(no_vienen)),
    )


# Lo que dice el resumen de cada cuenta, en su orden: (singular, plural).
_EN_EL_RESUMEN = (
    (Veredicto.VERDE, "coincide en todo", "coinciden en todo"),
    (Veredicto.AZUL, "sin asegurar", "sin asegurar"),
    (Veredicto.AMBAR, "con diferencias", "con diferencias"),
    (Marca.NO_ESTA_EN_EL_PEDIDO, "no está en el pedido", "no están en el pedido"),
)


@dataclass(frozen=True)
class _Textos:
    """Lo que se dice de lo que no encontró pareja, según quien mira (`_textos`, el único lugar
    donde se elige): a quien ve costos, los textos de siempre; a quien no, que solo empareja por
    SKU y por cantidad, lo que pasó, porque decir que no está en el pedido podría ser falso."""

    sin_pareja: str | None  # lo que dice el concepto sin pareja; None: el texto de su marca
    titulo_de_los_que_no_estan: str
    la_que_no_viene: str  # lo que dice cada línea que no tocan
    ver_una_que_no_viene: str  # lo que abre el bloque con una sola línea
    ver_varias_que_no_vienen: str  # con varias: «{}» es cuántas
    en_el_resumen: tuple[tuple[Veredicto | Marca, str, str], ...]

    def ver_las_que_no_vienen(self, cuantas: int) -> str:
        """Lo que abre el bloque de las líneas que no tocan. Sin ninguna, ""."""
        if not cuantas:
            return ""
        return (
            self.ver_una_que_no_viene
            if cuantas == 1
            else self.ver_varias_que_no_vienen.format(cuantas)
        )


_CON_COSTOS = _Textos(
    sin_pareja=None,
    titulo_de_los_que_no_estan="No están en el pedido",
    la_que_no_viene="no viene en esta factura",
    ver_una_que_no_viene="Ver la línea que no viene en estas facturas",
    ver_varias_que_no_vienen="Ver las {} líneas que no vienen en estas facturas",
    en_el_resumen=_EN_EL_RESUMEN,
)
_SIN_COSTOS = _Textos(
    sin_pareja="sin pareja por SKU ni cantidad",
    titulo_de_los_que_no_estan="Sin pareja por SKU ni cantidad",
    la_que_no_viene="sin pareja en esta factura",
    ver_una_que_no_viene="Ver la línea sin pareja en estas facturas",
    ver_varias_que_no_vienen="Ver las {} líneas sin pareja en estas facturas",
    en_el_resumen=(*_EN_EL_RESUMEN[:-1], (Marca.NO_ESTA_EN_EL_PEDIDO, "sin pareja", "sin pareja")),
)


def _textos(ve_costos: bool) -> _Textos:
    return _CON_COSTOS if ve_costos else _SIN_COSTOS


def _resumen(comparacion: Comparacion, textos: _Textos) -> str:
    """«10 conceptos: 2 coinciden en todo · 3 sin asegurar · 4 con diferencias · 1 no está en el
    pedido» (a quien no ve costos, «… · 1 sin pareja»: lo dicen sus `textos`): cada concepto de
    las que se suman una vez, sin los anticipos y sin las cuentas en cero. Sin ninguno que contar,
    "": no sale, ni «0 conceptos»."""
    en_el_resumen = textos.en_el_resumen
    cuentas = {cuenta: 0 for cuenta, _, _ in en_el_resumen}
    for concepto in comparacion.conceptos_que_se_comparan:
        cuentas[_cuenta(concepto)] += 1
    total = sum(cuentas.values())
    if not total:
        return ""
    partes = [
        f"{n} {uno if n == 1 else varios}"
        for cuenta, uno, varios in en_el_resumen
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
    ya, esta, queda = linea.ya_facturado, linea.esta_factura, linea.cuanto_queda
    # Ni la tocan, ni es de un empate, ni es de las que no vienen: las ligadas la dejaron completa.
    completa = not (conceptos or queda.en_empate or linea.no_viene_en_esta_factura)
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
        ya_de=linea.folios_de_las_ligadas,
        con_estas=esta.cantidad,
        con_estas_en_otras=esta.otras,
        cuanto_queda=queda,
        no_viene=linea.no_viene_en_esta_factura,
        al_lado_de_completa=queda if completa and ve_costos and not queda.es_casi_nada else None,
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
        texto=casillas.texto if casillas else _sin_casillas(concepto, ve_costos=ve_costos),
        casillas=_casillas_del_par(casillas) if casillas else (),
        por_que=_por_que(concepto, ve_costos=ve_costos),
        iva_a_otra_tasa=concepto.iva_a_otra_tasa,
        en_grupo_con=tuple(linea.numero for linea in concepto.lineas if linea is not en)
        if concepto.pareja == Pareja.GRUPO
        else (),
    )


def _por_que(concepto: ConceptoComparado, *, ve_costos: bool) -> str | None:
    """La regla que formó la pareja. A quien no ve costos, solo «por SKU»: las demás no se le
    dicen."""
    if concepto.por_que is None or not (ve_costos or concepto.por_que == PorQue.SKU):
        return None
    return concepto.por_que.value


def _sin_casillas(concepto: ConceptoComparado, *, ve_costos: bool) -> str:
    """El texto de su marca. A quien no ve costos, el concepto sin pareja dice «sin pareja por SKU
    ni cantidad»: que no está en el pedido podría ser falso."""
    sin_pareja = _textos(ve_costos).sin_pareja
    if concepto.marca == Marca.NO_ESTA_EN_EL_PEDIDO and sin_pareja is not None:
        return sin_pareja
    return concepto.texto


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
        icono=ICONOS[casilla.estado],
        texto=casilla.texto,
    )
