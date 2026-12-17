"""La tabla de la comparación por línea en «Ligar facturas al pedido» (spec #129, ticket #143): lo
que la pantalla y la respuesta parcial de las casillas pintan de `compras.comparacion_por_linea`.
No calcula ninguna cifra ni reimplementa la regla de emparejar: solo arma lo que se pinta y decide
qué líneas se ven.

    comparar(pedido, candidatas, marcadas, desplegadas) -> (Comparacion, {pk: Comparacion})
    de(conjunto, solas, *, todas, ve_costos) -> Tabla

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
"""

from dataclasses import dataclass
from decimal import Decimal

from compras import comparacion_por_linea
from compras.comparacion_por_linea import Cifras, Comparacion, ConceptoComparado, LineaComparada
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
