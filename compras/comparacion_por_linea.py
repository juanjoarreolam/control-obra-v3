"""La comparación por línea (spec #129, ADR 0034): cada concepto de las facturas de un pedido
junto a la línea del pedido con que se empareja, y de cada línea lo ya facturado, lo que trae lo
que se suma y lo que queda. Se calcula al consultar, no guarda nada y solo informa: no impide
ligar ni entra al cuadre. Es la única implementación de la regla; las pantallas solo pintan lo que
devuelve.

    de(pedido, se_suman, *, ve_costos=False) -> Comparacion
    de_varios([(pedido, se_suman), ...], *, ve_costos=False) -> [Comparacion]   # en el mismo
                                       # orden, en un número fijo de consultas, sean cuantos sean
                                       # los pedidos, las preguntas, las facturas, sus conceptos o
                                       # las líneas

`pedido` es un pedido; `se_suman`, sus facturas que se suman (las marcadas, o una candidata
sola). Las ligadas las lee esto. `ve_costos`: quien pregunta ve costos en la obra de los pedidos;
sin él, ningún concepto recibe la casilla de precio (abajo).

Qué entra y en qué orden. Las líneas son las de `insumo_del_pedido.lineas_de_varios`, con lo
emitido, lo que sigue pedido y lo recibido neto; «queda» se mide contra lo que sigue pedido (en
cantidad y en importe sin IVA). Las facturas entran en este orden, y cada una toma lo que le dejó
la anterior: primero las ligadas que cuentan, por su hora de ligar; después las que se suman, por
fecha de emisión. Los empates se rompen por fecha de emisión, fecha de subida y pk. No entran las
ligadas canceladas, sustituidas o en otra moneda (`cuadre.ya_no_cuenta`), ni las facturas en otra
moneda, ni una que se suma y ya está ligada al pedido. Los egresos no se leen: restan solo del
total, en el cuadre.

La regla para emparejar. Cada concepto, en el orden de su factura, pasa por cuatro pasos en orden
fijo, y cada paso elige solo entre las líneas que dejó el anterior:

1. por SKU: el SKU de la línea igual a su número de identificación, los dos sin espacios ni
   separadores y sin importar mayúsculas;
2. por precio: su precio neto de descuento, tal como viene (sin convertir de unidad), igual al de
   la línea a `UN_CENTAVO`;
3. por importe: su importe sin IVA, neto de descuento, igual a `UN_PESO` a lo que le queda a la
   línea;
4. por cantidad: su cantidad igual a lo que le queda a la línea, en una unidad segura.

Un paso que no deja ninguna se salta; la pareja se forma en cuanto uno deja una sola línea. Lo que
le queda a una línea es lo que le dejaron los conceptos anteriores, también los de su factura. Si
tras los cuatro quedan varias, desempata la descripción: la línea que comparte más palabras con el
concepto (de 3 letras o cifras o más, sin acentos ni mayúsculas), si es una sola y comparte al
menos una. Si no, el grupo: todas las que quedan, si tienen el mismo SKU (no vacío) o el mismo
precio y la misma unidad; el concepto se compara contra su suma y lo que trae se reparte por el
orden de las líneas, llenando cada una hasta lo que le queda (lo que sobra, en la última). Si
tampoco, empate, sin pareja. Si ningún paso dejó alguna línea, no hay pareja: ni por descarte ni
por la descripción sola.

Fuera de la regla:
- El anticipo del proveedor (clave de producto `ANTICIPO` y clave de unidad `ACT`, las dos): no
  se compara, cuenta $0 y no busca línea.
- El concepto sin desglose: el único de su factura (sin contar los anticipos), sin pareja, cuyo
  importe sin IVA iguala, a `UN_PESO`, lo que le falta al pedido entero (la suma de lo que les
  queda a las líneas, con las rebasadas en negativo). Cubre cada línea a la que le queda algo, hasta
  lo que le queda; una rebasada sigue como estaba.

Unidades seguras (`UNIDADES`): la línea se juzga por su texto; el concepto, por su texto o, con el
texto vacío, por su clave del SAT si es de medida. El mismo texto en los dos lados también es
seguro, salvo «ajuste». Solo tonelada y kilogramo se convierten (1 TNE = 1,000 KGM), con el valor
del almacén (`almacen.unidades`), como toda conversión de compras. El precio
igual también vuelve segura la unidad, tal cual.

Las marcas, de la más grave a la menos (`Marca`): los conceptos de una factura que caen en la misma
línea (o el mismo grupo) se juzgan juntos, su suma contra lo que le quedaba antes de esa factura.
«Rebasa», «precio distinto», «falta» e «igual» se excluyen entre sí; «IVA a otra tasa» (por tasa;
exento y 0 % son lo mismo), «dos cantidades» (sin unidad segura) y «SKU distinto del número de
identificación» (emparejado por otra regla con una línea de otro SKU; no la dan una línea sin SKU
ni un concepto sin número) se les suman.
- Con unidad segura: «rebasa» si la cantidad pasa de lo que quedaba; si no, «precio distinto» si el
  importe se aleja más de `UN_PESO` de esa cantidad al precio de la línea; si no, «falta» si la
  cantidad no llega, o «igual».
- Sin unidad segura, por el importe: «rebasa» o «falta» si se aleja más de `UN_PESO`, o «igual».
- En una línea de un empate de un concepto de una ligada («no se sabe cuánto queda»), «no se puede
  comparar» en lugar de las cuatro, salvo que el precio del concepto difiera del de la línea por más
  de `UN_CENTAVO`: entonces «precio distinto».

De cada línea, su marca sale con la misma regla sobre la suma de lo que le traen las que se suman,
contra lo que le quedaba tras las ligadas. Dice «no viene en esta factura» si ninguna de las que se
suman la toca (tampoco con un empate), le queda más de `UN_PESO` y no es de un empate de una
ligada. Al pie van los conceptos «no está en el pedido» de las que se suman, con su suma sin IVA y
con su propio IVA, y el aviso único: cuántos conceptos de las ligadas no encontraron línea (sin el
empate ni el anticipo).

Las casillas y el veredicto (spec #150, enmienda al ADR 0034). Cada concepto emparejado con una
línea o un grupo lleva tres casillas (`Casillas`): SKU, cantidad y precio, cada una con su estado
(`Estado`: coincide ✓, distinto ✗, parcial o no se juzga ◐, sin dato —), el valor del concepto, el
de la línea (o el del grupo) y lo que dice. Se calculan en la misma pasada que las marcas, y no
cambian la regla para emparejar ni las marcas, que siguen igual.
- SKU: sin dato si a la línea le falta («el pedido no tiene SKU», aunque el concepto tampoco
  traiga número) o si el concepto no trae número («la factura no trae número»); coincide si los
  dos, normalizados como en el paso 1, son iguales; si no, distinto («Y-PVC-04 contra YEE-4»).
- Cantidad: como las marcas, los conceptos de una factura en la misma línea (o el mismo grupo) se
  juzgan juntos, su suma contra lo que le quedaba antes de esa factura, y cada uno lleva ese
  juicio («con los otros 3 conceptos de esta factura: …»). Con unidad segura (convertida de
  tonelada a kilogramo o al revés), coincide si es lo que quedaba («lo que queda (60 tramo)»),
  parcial si no llega («59 de 60 tramo que quedan») y distinta si rebasa («61 y quedan 60 tramo:
  rebasa por 1», «40 y ya no queda nada: rebasa por 40»). Sin unidad segura, no se juzga: «dos
  cantidades (100 m2 contra 5 rollo)». En una línea de un empate de una ligada, tampoco: «no se
  sabe cuánto queda».
- Precio: con unidad segura, la prueba de «precio distinto» de las marcas para él solo, aunque la
  cantidad rebase: su importe contra su cantidad en la unidad de la línea por el precio de la línea
  (en un grupo, repartida como la llena), a `UN_PESO`. Coincide con «el mismo ($18.90)», el precio
  de la línea; si no, distinto con su precio neto de descuento en la unidad de la línea contra el
  de la línea («$19.40 contra $18.90»). Sin unidad segura (el precio igual ya la habría vuelto
  segura), no se juzga: «en otra unidad ($92.50 el m2 contra $1,850.00 el rollo)», cada uno en su
  unidad. Sin `ve_costos` no se calcula.
El veredicto (`Veredicto`) sale de las casillas: verde con las tres en coincide, ámbar con alguna
distinta y azul en los demás casos; sin la de precio, nunca es verde. No llevan casillas ni
veredicto el anticipo, el concepto en empate, el concepto sin desglose ni el que no está en el
pedido: siguen con el texto de su marca. «IVA a otra tasa» sigue como nota y no entra al veredicto.
Lo que dice el veredicto (`Casillas.texto`, ticket #157): verde, «Coinciden SKU, cantidad y
precio»; ámbar, las que coinciden y «: no asegura que sea la misma» («Solo coincide el SKU: …»,
«Coinciden la cantidad y el precio: …»); azul, las que coinciden («Coincide el SKU», «Coinciden el
SKU y el precio») y lo que le falta a cada casilla para asegurar (`Casilla.falta`): «; el pedido
no tiene SKU», «; la factura no trae número», «; la cantidad es parcial», «; las cantidades van en
otra unidad» (lo dicen la cantidad y el precio, una vez), «; no se sabe cuánto queda» o, sin la
casilla de precio, «; el precio no lo ves». Sin ninguna que coincida, ámbar o azul, «No coincide
nada: no asegura que sea la misma».

La cifra de orden de una factura: los pesos sin IVA de sus conceptos con pareja, cada uno con tope
en lo que le dejaron a su línea (o a su grupo) los anteriores, y nunca menos de $0; el concepto sin
desglose cuenta su importe; un empate, el anticipo y uno sin línea, $0. Se parece si tiene alguna
pareja, empate o anticipo.

Las líneas, los conceptos y sus impuestos se leen una sola vez para todas las preguntas; lo demás se
calcula en memoria.
"""

import datetime
import enum
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q

from almacen import unidades
from almacen.cifras import cifra
from almacen.unidades import normalizado
from compras import cuadre
from compras.insumo_del_pedido import InsumoDelPedido, lineas_de_varios
from compras.models import Comprobante, Pedido, SituacionDeLaFactura, TipoDeComprobante
from cuentas.listas import en_lista
from cuentas.pesos import pesos

CERO = Decimal(0)
UNO = Decimal(1)

# La tolerancia por línea, sobre el importe sin IVA: la del cuadre.
UN_PESO = cuadre.UN_PESO

# La del precio: una diferencia de un centavo es igual; de dos, no.
UN_CENTAVO = Decimal("0.01")

# El anticipo del proveedor: esta clave de producto con esta clave de unidad, las dos.
ANTICIPO = "84111506"
ACT = "ACT"

# El impuesto del IVA en los traslados del CFDI.
IVA = "002"
EXENTO = "Exento"


class Marca(enum.Enum):
    """Las marcas, de la más grave a la menos (el orden de la definición), y al final las dos que
    van aparte. El texto de `PUEDE_SER_DE_VARIAS` lo da cada concepto, con sus líneas."""

    NO_ESTA_EN_EL_PEDIDO = "no está en el pedido"
    REBASA = "rebasa"
    PRECIO_DISTINTO = "precio distinto"
    IVA_A_OTRA_TASA = "IVA a otra tasa"
    NO_SE_PUEDE_COMPARAR = "no se puede comparar"
    PUEDE_SER_DE_VARIAS = "puede ser de la línea N o de la M"
    DOS_CANTIDADES = "dos cantidades"
    SKU_DISTINTO = "SKU distinto del número de identificación"
    FALTA = "falta"
    IGUAL = "igual"
    EN_EL_CONCEPTO_SIN_DESGLOSE = "en el concepto sin desglose"
    ANTICIPO = "anticipo: no se compara por línea"

    @property
    def gravedad(self) -> int:
        """Menos es más grave."""
        return _GRAVEDAD[self]


_GRAVEDAD = {marca: n for n, marca in enumerate(Marca)}

# «Rebasa», «precio distinto», «falta» e «igual» se excluyen entre sí; estas se les suman.
_QUE_SE_SUMAN = (Marca.IVA_A_OTRA_TASA, Marca.DOS_CANTIDADES, Marca.SKU_DISTINTO)

# Cómo se cuentan en el resumen de una factura, con más de uno.
_EN_PLURAL = {
    Marca.NO_ESTA_EN_EL_PEDIDO: "no están en el pedido",
    Marca.REBASA: "rebasan",
    Marca.PRECIO_DISTINTO: "precios distintos",
    Marca.NO_SE_PUEDE_COMPARAR: "no se pueden comparar",
    Marca.FALTA: "faltan",
    Marca.IGUAL: "iguales",
}


class PorQue(enum.Enum):
    """El paso de la regla que formó la pareja."""

    SKU = "por SKU"
    PRECIO = "por precio"
    IMPORTE = "por importe"
    CANTIDAD = "por cantidad"


class Pareja(enum.Enum):
    """Con qué se emparejó un concepto."""

    LINEA = "una línea"
    GRUPO = "un grupo"
    SIN_DESGLOSE = "todas las líneas del concepto sin desglose"
    NINGUNA = "ninguna"


# Las casillas y el veredicto.


class Estado(enum.Enum):
    """El de una casilla."""

    COINCIDE = "coincide"  # ✓
    DISTINTO = "distinto"  # ✗
    PARCIAL = "parcial o no se juzga"  # ◐
    SIN_DATO = "sin dato"  # —


class Veredicto(enum.Enum):
    """El de un concepto, por sus casillas: verde, ámbar o azul."""

    VERDE = "coinciden en todo"
    AMBAR = "no asegura"
    AZUL = "sin asegurar"


@dataclass(frozen=True)
class Casilla:
    """Un dato de un concepto contra su línea (o su grupo): su estado, el valor del concepto, el de
    la línea y lo que dice. `falta`: lo que le falta para asegurar, que dice el veredicto azul
    («el pedido no tiene SKU», «la cantidad es parcial»…); vacío si coincide o es distinta."""

    estado: Estado
    del_concepto: str
    de_la_linea: str
    texto: str
    falta: str = ""


@dataclass(frozen=True)
class Casillas:
    """Las tres de un concepto; `precio`, None a quien no ve costos."""

    sku: Casilla
    cantidad: Casilla
    precio: Casilla | None

    @property
    def veredicto(self) -> Veredicto:
        """Verde con las tres en coincide; ámbar con alguna distinta; azul en los demás casos.
        Sin la de precio, nunca verde."""
        casillas = [c for c in (self.sku, self.cantidad, self.precio) if c is not None]
        if self.precio is not None and all(c.estado == Estado.COINCIDE for c in casillas):
            return Veredicto.VERDE
        if any(c.estado == Estado.DISTINTO for c in casillas):
            return Veredicto.AMBAR
        return Veredicto.AZUL

    @property
    def texto(self) -> str:
        """Lo que dice su veredicto: «Coinciden SKU, cantidad y precio», «Solo coincide el SKU: no
        asegura que sea la misma», «Coinciden el SKU y el precio; la cantidad es parcial»."""
        veredicto = self.veredicto
        if veredicto == Veredicto.VERDE:
            return "Coinciden SKU, cantidad y precio"
        casillas = {"el SKU": self.sku, "la cantidad": self.cantidad, "el precio": self.precio}
        coinciden = [
            nombre
            for nombre, casilla in casillas.items()
            if casilla is not None and casilla.estado == Estado.COINCIDE
        ]
        if not coinciden:
            return _NO_COINCIDE_NADA
        if veredicto == Veredicto.AMBAR:
            solo = "Solo coincide " if len(coinciden) == 1 else "Coinciden "
            return f"{solo}{en_lista(coinciden)}: no asegura que sea la misma"
        uno = "Coincide " if len(coinciden) == 1 else "Coinciden "
        falta = [c.falta for c in casillas.values() if c is not None and c.falta]
        if self.precio is None:
            falta.append(_SIN_VER_EL_PRECIO)
        return uno + en_lista(coinciden) + "".join(f"; {f}" for f in dict.fromkeys(falta))


# Las unidades seguras.


@dataclass(frozen=True)
class Unidad:
    """Una unidad de la tabla: sus alias (el nombre va entre ellos), su clave del SAT si es de
    medida y, si se convierte, su magnitud y su factor a la unidad base de esa magnitud."""

    nombre: str
    alias: tuple[str, ...]
    clave: str = ""
    magnitud: str = ""
    factor: Decimal = UNO

    @property
    def en_el_almacen(self) -> unidades.Unidad:
        """Ella en el valor del almacén, con su factor a la unidad base de su magnitud."""
        return unidades.Unidad(self.nombre, self.factor)


UNIDADES = (
    Unidad("pieza", ("pieza", "pz", "pza")),
    Unidad("tonelada", ("tonelada", "ton", "tn", "t", "ton neta"), "TNE", "masa", Decimal(1000)),
    Unidad("kilogramo", ("kilogramo", "kg"), "KGM", "masa"),
    Unidad("bulto", ("bulto", "bt", "bto")),
    Unidad("rollo", ("rollo", "rol", "roll")),
    Unidad("cubeta", ("cubeta", "cub", "cb")),
    Unidad("caja", ("caja",)),
    Unidad("tramo", ("tramo",)),
    Unidad("saco", ("saco", "sac")),
    Unidad("metro", ("metro", "m"), "MTR"),
    Unidad("metro cuadrado", ("metro cuadrado", "m2"), "MTK"),
    Unidad("metro cúbico", ("metro cúbico", "m3"), "MTQ"),
    Unidad("litro", ("litro", "lt"), "LTR"),
)

_POR_ALIAS = {normalizado(alias): u for u in UNIDADES for alias in u.alias}
_POR_CLAVE = {u.clave: u for u in UNIDADES if u.clave}

# Un texto que no es unidad: el mismo en los dos lados no la vuelve segura.
_NO_SON_UNIDAD = frozenset({normalizado("ajuste")})


@dataclass(frozen=True)
class _Conversion:
    """De la unidad de un concepto a la de su línea. La hace el valor del almacén
    (`almacen.unidades`), HALF_UP a diez decimales: la cantidad pasa por la unidad base de su
    magnitud; el precio, al revés que la cantidad."""

    de: unidades.Unidad = unidades.OPUS
    a: unidades.Unidad = unidades.OPUS

    def cantidad(self, cantidad: Decimal) -> Decimal:
        return unidades.Cantidad(cantidad, self.de).convertida_a(self.a)

    def precio(self, precio: Decimal) -> Decimal:
        return self.de.costo_en(precio, self.a)


# La misma unidad en los dos lados: la cantidad se compara tal cual.
_TAL_CUAL = _Conversion()


def _de_la_tabla(de_la_linea: str, clave: str, texto: str) -> _Conversion | None:
    """La conversión de una cantidad del concepto (con su clave de unidad del SAT y su texto) a
    la unidad de la línea (su texto), o None si la unidad no es segura. Solo por la tabla, sin el
    precio."""
    linea, concepto = normalizado(de_la_linea), normalizado(texto)
    if concepto and concepto == linea and linea not in _NO_SON_UNIDAD:
        return _TAL_CUAL
    de_linea = _POR_ALIAS.get(linea)
    de_concepto = _POR_ALIAS.get(concepto) if concepto else _POR_CLAVE.get(clave.upper())
    if de_linea is None or de_concepto is None:
        return None
    if de_linea == de_concepto:
        return _TAL_CUAL
    if de_linea.magnitud and de_linea.magnitud == de_concepto.magnitud:
        return _Conversion(de_concepto.en_el_almacen, de_linea.en_el_almacen)
    return None


# Lo que devuelve.


@dataclass(frozen=True)
class Cifras:
    """Una cantidad en la unidad de la línea y su importe sin IVA. `otras`: lo que llegó en una
    unidad que no es segura contra la de la línea, (cantidad, unidad) por unidad: no se suma a
    `cantidad` («dos cantidades»)."""

    cantidad: Decimal
    importe: Decimal
    otras: tuple[tuple[Decimal, str], ...] = ()


@dataclass(eq=False)
class LineaComparada:
    """Una línea del pedido en la comparación. `numero`: su lugar en la lista, desde 1.

    ya_facturado      # lo que le trajeron las ligadas
    esta_factura      # lo que le traen las que se suman
    queda             # lo que sigue pedido menos las dos; puede salir negativo
    quedaba           # lo que le quedaba antes de las que se suman (contra eso se marca)
    conceptos         # los que caen en ella, de las ligadas y de las que se suman, en orden
    marcas, marca     # sobre la suma de lo que le traen las que se suman; ninguna sin ellas
    no_viene_en_esta_factura   # ninguna de las que se suman la toca y le queda más de `UN_PESO`
    no_se_sabe_cuanto_queda    # es línea de un empate de un concepto de una ligada
    en_el_concepto_sin_desglose  # un concepto sin desglose la cubrió
    facturas          # los pk de las que se suman que la tocan (también por un empate)
    """

    numero: int
    linea: InsumoDelPedido = field(repr=False)
    ya_facturado: Cifras = field(default_factory=lambda: Cifras(CERO, CERO))
    esta_factura: Cifras = field(default_factory=lambda: Cifras(CERO, CERO))
    queda: Cifras = field(default_factory=lambda: Cifras(CERO, CERO))
    quedaba: Cifras = field(default_factory=lambda: Cifras(CERO, CERO))
    conceptos: tuple = field(default=(), repr=False)
    marcas: tuple[Marca, ...] = ()
    no_viene_en_esta_factura: bool = False
    no_se_sabe_cuanto_queda: bool = False
    en_el_concepto_sin_desglose: bool = False
    facturas: frozenset[int] = frozenset()

    @property
    def marca(self) -> Marca | None:
        return self.marcas[0] if self.marcas else None

    @property
    def conceptos_de_esta_factura(self) -> tuple:
        return tuple(c for c in self.conceptos if not c.ligada)

    @property
    def descripcion(self) -> str:
        return self.linea.descripcion

    @property
    def unidad(self) -> str:
        return self.linea.unidad

    @property
    def sku(self) -> str:
        return self.linea.sku

    @property
    def sigue_pedido(self) -> Decimal:
        return self.linea.sigue_pedido


@dataclass(eq=False)
class ConceptoComparado:
    """Un concepto de una factura en la comparación.

    pareja            # `Pareja`: una línea, un grupo, las del concepto sin desglose o ninguna
    lineas            # las de su pareja, en orden (vacío sin pareja)
    por_que           # el paso que la formó; None sin pareja y en el concepto sin desglose
    desempato_la_descripcion
    lineas_posibles   # las de su empate; vacío si no empató
    marcas, marca     # de la más grave a la menos; su marca es la primera
    importe           # sin IVA, neto de descuento
    con_iva           # más su propio IVA trasladado
    precio            # neto de descuento, en su unidad
    cantidad, unidad  # las suyas (la unidad: su texto o, vacío, su clave)
    cantidad_en_la_linea   # su cantidad en la unidad de la línea; None sin unidad segura
    cantidad_de_la_linea   # lo que le quedaba a su línea (o grupo) antes de él, en cantidad
    cifra_de_orden    # lo que cuenta para la de su factura
    casillas          # `Casillas`, con una línea o un grupo; None sin ellas
    veredicto         # el de sus casillas; None sin ellas
    """

    concepto: object = field(repr=False)
    factura: Comprobante = field(repr=False)
    ligada: bool
    importe: Decimal
    con_iva: Decimal
    precio: Decimal
    tasa: Decimal | None  # en %, None si es exento
    pareja: Pareja = Pareja.NINGUNA
    lineas: tuple = field(default=(), repr=False)
    por_que: PorQue | None = None
    desempato_la_descripcion: bool = False
    lineas_posibles: tuple = field(default=(), repr=False)
    marcas: tuple[Marca, ...] = ()
    cantidad_en_la_linea: Decimal | None = None
    cantidad_de_la_linea: Decimal | None = None
    cifra_de_orden: Decimal = CERO
    es_anticipo: bool = False
    casillas: Casillas | None = None
    # La conversión de su cantidad a la unidad de su pareja (`_conversion`), o None si no es
    # segura.
    _conversion: "_Conversion | None" = field(default=None, repr=False)
    # Con unidad segura, lo que vale su cantidad en la unidad de su pareja al precio de cada línea,
    # repartida como la llena: contra eso se juzga su importe en la casilla de precio.
    _valor: Decimal | None = field(default=None, repr=False)

    @property
    def marca(self) -> Marca:
        return self.marcas[0]

    @property
    def texto(self) -> str:
        """El de su marca; en un empate, con sus líneas: «puede ser de la línea 3 o de la 4»."""
        if self.marca == Marca.PUEDE_SER_DE_VARIAS:
            return _de_las_lineas([linea.numero for linea in self.lineas_posibles])
        return self.marca.value

    @property
    def descripcion(self) -> str:
        return self.concepto.descripcion

    @property
    def numero(self) -> str:
        """Su número de identificación (vacío si no trae)."""
        return self.concepto.no_identificacion

    @property
    def cantidad(self) -> Decimal:
        return self.concepto.cantidad

    @property
    def unidad(self) -> str:
        return self.concepto.unidad or self.concepto.clave_unidad

    @property
    def tiene_pareja(self) -> bool:
        return self.pareja != Pareja.NINGUNA

    @property
    def en_empate(self) -> bool:
        return bool(self.lineas_posibles)

    @property
    def veredicto(self) -> Veredicto | None:
        return self.casillas.veredicto if self.casillas else None

    @property
    def iva_a_otra_tasa(self) -> bool:
        """La nota: no entra al veredicto."""
        return Marca.IVA_A_OTRA_TASA in self.marcas


@dataclass(frozen=True)
class Resumen:
    """Cada concepto de una factura, contado una vez por su marca: (marca, cuántos, texto), de la
    menos grave a la más grave y al final el concepto sin desglose y el anticipo."""

    conceptos: int
    cuentas: tuple[tuple[Marca, int, str], ...]

    @property
    def texto(self) -> str:
        """«5 conceptos: 1 igual, 1 IVA a otra tasa, 1 precio distinto, 1 rebasa, 1 no está en el
        pedido»."""
        cuantos = f"{self.conceptos} concepto{'' if self.conceptos == 1 else 's'}"
        return f"{cuantos}: " + ", ".join(f"{n} {texto}" for _, n, texto in self.cuentas)


@dataclass(eq=False)
class FacturaComparada:
    """Una factura en la comparación: una ligada que cuenta o una de las que se suman.

    conceptos         # los suyos, en su orden
    resumen           # `Resumen`
    con_pareja        # cuántos de sus conceptos tienen pareja (una línea, un grupo o sin desglose)
    cifra_de_orden    # la suma de la de sus conceptos
    se_parece         # tiene alguna pareja, empate o anticipo
    """

    factura: Comprobante = field(repr=False)
    ligada: bool
    conceptos: tuple[ConceptoComparado, ...] = field(repr=False)
    resumen: Resumen
    con_pareja: int
    cifra_de_orden: Decimal
    se_parece: bool


@dataclass(eq=False)
class Comparacion:
    """La comparación de un pedido con sus ligadas y las que se suman.

    lineas            # `LineaComparada`, en el orden del pedido
    ligadas, se_suman # `FacturaComparada`, en el orden en que entraron
    no_estan_en_el_pedido   # los conceptos «no está en el pedido» de las que se suman
    sin_iva_de_los_que_no_estan, con_iva_de_los_que_no_estan   # su suma
    sin_linea_en_las_ligadas  # el aviso único: cuántos conceptos de las ligadas no encontraron
                              # línea (no cuentan un empate ni el anticipo)
    tuvo_recepciones  # el pedido, por su existencia (`insumo_del_pedido.LineasDelPedido`)
    """

    pedido: int
    lineas: tuple[LineaComparada, ...]
    ligadas: tuple[FacturaComparada, ...]
    se_suman: tuple[FacturaComparada, ...]
    no_estan_en_el_pedido: tuple[ConceptoComparado, ...]
    sin_iva_de_los_que_no_estan: Decimal
    con_iva_de_los_que_no_estan: Decimal
    sin_linea_en_las_ligadas: int
    tuvo_recepciones: bool

    @property
    def facturas(self) -> tuple[FacturaComparada, ...]:
        return self.ligadas + self.se_suman

    def factura(self, pk: int) -> FacturaComparada | None:
        """La de la factura con ese pk, o None si no entró."""
        return next((f for f in self.facturas if f.factura.pk == pk), None)


# Las entradas.


def de(
    pedido: Pedido, se_suman: Iterable[Comprobante] = (), *, ve_costos: bool = False
) -> Comparacion:
    """La comparación de `pedido` con sus ligadas y `se_suman`, para quien ve costos en su obra
    (`ve_costos`) o no."""
    [comparacion] = de_varios([(pedido, se_suman)], ve_costos=ve_costos)
    return comparacion


def de_varios(
    preguntas: Iterable[tuple[Pedido, Iterable[Comprobante]]], *, ve_costos: bool = False
) -> list[Comparacion]:
    """La comparación de cada (pedido, se_suman) de `preguntas`, en su orden: cada una sola,
    sus ligadas más sus facturas. Las líneas de todos los pedidos, sus ligadas y las que se suman,
    con sus conceptos y sus impuestos, se leen juntas una sola vez. `ve_costos` vale para todas:
    quien pregunta ve costos en las obras de todos los pedidos, o en ninguna."""
    preguntas = [(pedido, [f.pk for f in facturas]) for pedido, facturas in preguntas]
    if not preguntas:
        return []
    pedidos = list({pedido.pk: pedido for pedido, _ in preguntas}.values())
    lineas = lineas_de_varios(pedidos)
    leidas = _leer(
        [pedido.pk for pedido in pedidos], {f for _, facturas in preguntas for f in facturas}
    )
    ligadas: dict[int, list[Comprobante]] = defaultdict(list)
    for comprobante in leidas.values():
        if comprobante.situacion == SituacionDeLaFactura.LIGADA:
            ligadas[comprobante.pedido_id].append(comprobante)
    return [
        _comparar(
            pedido.pk,
            lineas[pedido.pk],
            ligadas[pedido.pk],
            [leidas[f] for f in dict.fromkeys(facturas) if f in leidas],
            ve_costos=ve_costos,
        )
        for pedido, facturas in preguntas
    ]


def _leer(pedidos: list[int], se_suman: set[int]) -> dict[int, Comprobante]:
    """Las ligadas de `pedidos` y las facturas `se_suman`, por pk, con `sustituida` y sus conceptos
    con sus impuestos: tres consultas."""
    return {
        c.pk: c
        for c in Comprobante.objects.filter(
            Q(pedido__in=pedidos, situacion=SituacionDeLaFactura.LIGADA) | Q(pk__in=se_suman),
            tipo=TipoDeComprobante.FACTURA,
        )
        .annotate(sustituida=cuadre.sustituida())
        .prefetch_related("conceptos__impuestos")
    }


def _por_hora_de_ligar(factura: Comprobante) -> tuple:
    return (factura.decidida_en or _ANTES_DE_TODO, *factura.antiguedad)


_ANTES_DE_TODO = datetime.datetime.min.replace(tzinfo=datetime.UTC)


def _comparar(
    pedido: int, del_pedido, ligadas: list, se_suman: list, *, ve_costos: bool
) -> Comparacion:
    lineas = [_Linea(n, linea) for n, linea in enumerate(del_pedido.lineas, start=1)]
    que_cuentan = sorted(
        (f for f in ligadas if f.moneda == cuadre.PESOS and not cuadre.ya_no_cuenta(f)),
        key=_por_hora_de_ligar,
    )
    ya_ligadas = {f.pk for f in ligadas}
    sumadas = sorted(
        (f for f in se_suman if f.moneda == cuadre.PESOS and f.pk not in ya_ligadas),
        key=lambda f: f.antiguedad,
    )
    de_las_ligadas = [_factura(f, lineas, ligada=True, ve_costos=ve_costos) for f in que_cuentan]
    de_las_sumadas = [_factura(f, lineas, ligada=False, ve_costos=ve_costos) for f in sumadas]
    comparadas = tuple(linea.comparada() for linea in lineas)
    por_linea = {linea: comparada for linea, comparada in zip(lineas, comparadas, strict=True)}
    conceptos = [c for f in (*de_las_ligadas, *de_las_sumadas) for c in f.conceptos]
    for concepto in conceptos:
        concepto.lineas = tuple(por_linea[linea] for linea in concepto.lineas)
        concepto.lineas_posibles = tuple(por_linea[linea] for linea in concepto.lineas_posibles)
    for comparada in comparadas:
        comparada.conceptos = tuple(c for c in conceptos if comparada in c.lineas)
    no_estan = tuple(
        c for f in de_las_sumadas for c in f.conceptos if c.marca == Marca.NO_ESTA_EN_EL_PEDIDO
    )
    return Comparacion(
        pedido=pedido,
        lineas=comparadas,
        ligadas=tuple(de_las_ligadas),
        se_suman=tuple(de_las_sumadas),
        no_estan_en_el_pedido=no_estan,
        sin_iva_de_los_que_no_estan=sum((c.importe for c in no_estan), CERO),
        con_iva_de_los_que_no_estan=sum((c.con_iva for c in no_estan), CERO),
        sin_linea_en_las_ligadas=sum(
            1 for f in de_las_ligadas for c in f.conceptos if c.marca == Marca.NO_ESTA_EN_EL_PEDIDO
        ),
        tuvo_recepciones=del_pedido.tuvo_recepciones,
    )


# El cálculo, en memoria.


class _Linea:
    """Lo que se lleva de una línea mientras entran las facturas."""

    def __init__(self, numero: int, linea: InsumoDelPedido):
        self.numero = numero
        self.linea = linea
        self.sku = _sin_separadores(linea.sku)
        self.unidad = _unidad_de(linea.unidad)
        self.palabras = _palabras(linea.descripcion)
        self.queda_cantidad = linea.sigue_pedido
        self.queda_importe = linea.importe_que_sigue_pedido
        self.ya = _Suma()
        self.esta = _Suma()
        self.no_se_sabe = False
        self.sin_desglose = False
        self.facturas: set[int] = set()
        self.de_esta_factura: list[ConceptoComparado] = []

    def recibe(self, concepto: ConceptoComparado, importe: Decimal, cantidad, otra) -> None:
        """`cantidad` en su unidad, o None; `otra`: (cantidad, unidad) que no es segura."""
        suma = self.ya if concepto.ligada else self.esta
        suma.agregar(importe, cantidad, otra)
        self.queda_importe -= importe
        if cantidad is not None:
            self.queda_cantidad -= cantidad
        if not concepto.ligada:
            self.facturas.add(concepto.factura.pk)
            if concepto.pareja != Pareja.SIN_DESGLOSE:
                self.de_esta_factura.append(concepto)

    def comparada(self) -> LineaComparada:
        return LineaComparada(
            numero=self.numero,
            linea=self.linea,
            ya_facturado=self.ya.cifras(),
            esta_factura=self.esta.cifras(),
            queda=Cifras(self.queda_cantidad, self.queda_importe),
            quedaba=self.quedaba,
            marcas=self._marcas(),
            no_viene_en_esta_factura=(
                not self.facturas and self.queda_importe > UN_PESO and not self.no_se_sabe
            ),
            no_se_sabe_cuanto_queda=self.no_se_sabe,
            en_el_concepto_sin_desglose=self.sin_desglose,
            facturas=frozenset(self.facturas),
        )

    @property
    def quedaba(self) -> Cifras:
        """Lo que le quedaba antes de las que se suman: lo que sigue pedido menos lo de las
        ligadas."""
        return Cifras(
            self.linea.sigue_pedido - self.ya.cantidad,
            self.linea.importe_que_sigue_pedido - self.ya.importe,
        )

    def _marcas(self) -> tuple[Marca, ...]:
        """Sobre la suma de lo que le traen las que se suman, contra lo que le quedaba antes de
        ellas, con la regla de los conceptos."""
        conceptos = self.de_esta_factura
        if not conceptos:
            return ()
        quedaba = self.quedaba
        base = _juzgar(
            [(c, c._conversion) for c in conceptos],
            [self],
            {self: (quedaba.cantidad, quedaba.importe)},
            cantidad=self.esta.cantidad,
            importe=self.esta.importe,
        )
        marcas = {marca for c in conceptos for marca in c.marcas if marca in _QUE_SE_SUMAN}
        return _en_orden({*base.values(), *marcas})


class _Suma:
    def __init__(self):
        self.cantidad = CERO
        self.importe = CERO
        self.otras: dict[str, tuple[Decimal, str]] = {}

    def agregar(self, importe: Decimal, cantidad, otra) -> None:
        self.importe += importe
        if cantidad is not None:
            self.cantidad += cantidad
        if otra is not None:
            cuanto, unidad = otra
            llave = normalizado(unidad)
            antes = self.otras.get(llave, (CERO, unidad))[0]
            self.otras[llave] = (antes + cuanto, unidad)

    def cifras(self) -> Cifras:
        return Cifras(self.cantidad, self.importe, tuple(self.otras.values()))


def _factura(
    factura: Comprobante, lineas: list[_Linea], *, ligada: bool, ve_costos: bool
) -> FacturaComparada:
    """Empareja los conceptos de `factura` en su orden, con lo que les dejaron los anteriores, y
    los marca juntos por línea contra lo que le quedaba a cada una antes de ella, con sus
    casillas."""
    antes = {linea: (linea.queda_cantidad, linea.queda_importe) for linea in lineas}
    conceptos = [_concepto(c, factura, ligada) for c in factura.conceptos.all()]
    comparables = [c for c in conceptos if not c.es_anticipo]
    empates = {}
    for concepto in comparables:
        posibles = _emparejar(concepto, lineas)
        if posibles:
            empates[concepto] = posibles
    if len(comparables) == 1 and not comparables[0].tiene_pareja:
        _sin_desglose(comparables[0], lineas)
    for concepto, posibles in empates.items():
        if not concepto.tiene_pareja:
            _empate(concepto, posibles)
    _marcar(comparables, antes, ve_costos=ve_costos)
    con_pareja = sum(1 for c in conceptos if c.tiene_pareja)
    return FacturaComparada(
        factura=factura,
        ligada=ligada,
        conceptos=tuple(conceptos),
        resumen=_resumen(conceptos),
        con_pareja=con_pareja,
        cifra_de_orden=sum((c.cifra_de_orden for c in conceptos), CERO),
        se_parece=any(c.tiene_pareja or c.en_empate or c.es_anticipo for c in conceptos),
    )


def _concepto(concepto, factura: Comprobante, ligada: bool) -> ConceptoComparado:
    importe = concepto.importe - concepto.descuento
    traslados = [i for i in concepto.impuestos.all() if not i.es_retencion and i.impuesto == IVA]
    comparado = ConceptoComparado(
        concepto=concepto,
        factura=factura,
        ligada=ligada,
        importe=importe,
        con_iva=importe + sum((i.importe or CERO for i in traslados), CERO),
        precio=_precio(concepto),
        tasa=_tasa(traslados),
    )
    if concepto.clave_prod_serv == ANTICIPO and concepto.clave_unidad.upper() == ACT:
        comparado.es_anticipo, comparado.marcas = True, (Marca.ANTICIPO,)
    return comparado


def _precio(concepto) -> Decimal:
    """Neto de descuento, en su unidad."""
    if not concepto.descuento or not concepto.cantidad:
        return concepto.valor_unitario
    return concepto.valor_unitario - concepto.descuento / concepto.cantidad


def _tasa(traslados: list) -> Decimal | None:
    """La tasa del IVA trasladado, en %; None si es exento. Sin traslado de IVA, 0 %."""
    if not traslados:
        return CERO
    [primero, *_] = traslados
    if primero.tipo_factor == EXENTO or primero.tasa_o_cuota is None:
        return None
    return primero.tasa_o_cuota * 100


# Emparejar.


def _emparejar(concepto: ConceptoComparado, lineas: list[_Linea]) -> list[_Linea] | None:
    """Los cuatro pasos, la descripción y el grupo: si forma pareja, le pasa a sus líneas lo que
    trae. Si empata, devuelve las líneas del empate, sin tocarlas."""
    numero = _sin_separadores(concepto.numero)
    pasos = (
        (PorQue.SKU, lambda linea: bool(linea.sku) and linea.sku == numero),
        (PorQue.PRECIO, lambda linea: _mismo_precio(concepto, linea)),
        (PorQue.IMPORTE, lambda linea: abs(concepto.importe - linea.queda_importe) <= UN_PESO),
        (PorQue.CANTIDAD, lambda linea: _en_la_linea(concepto, linea) == linea.queda_cantidad),
    )
    quedan, por_que = lineas, None
    for paso, coincide in pasos:
        elegidas = [linea for linea in quedan if coincide(linea)]
        if not elegidas:
            continue
        quedan, por_que = elegidas, paso
        if len(elegidas) == 1:
            break
    if por_que is None:
        return None
    concepto.por_que = por_que
    if len(quedan) > 1:
        ganadora = _por_la_descripcion(concepto, quedan)
        if ganadora is not None:
            quedan, concepto.desempato_la_descripcion = [ganadora], True
    if len(quedan) == 1:
        _llenar(concepto, quedan, Pareja.LINEA)
    elif _hacen_grupo(quedan):
        _llenar(concepto, quedan, Pareja.GRUPO)
    else:
        concepto.por_que = None
        return quedan
    return None


def _empate(concepto: ConceptoComparado, posibles: list[_Linea]) -> None:
    """Sin pareja, con sus líneas posibles. Las de una ligada ya no saben cuánto les queda; las de
    una que se suma solo quedan tocadas por su factura."""
    concepto.lineas_posibles = tuple(posibles)
    for linea in posibles:
        if concepto.ligada:
            linea.no_se_sabe = True
        else:
            linea.facturas.add(concepto.factura.pk)


def _mismo_precio(concepto: ConceptoComparado, linea: _Linea) -> bool:
    return abs(concepto.precio - linea.linea.precio) <= UN_CENTAVO


def _conversion(concepto: ConceptoComparado, linea: _Linea) -> _Conversion | None:
    """La de la tabla o, si la unidad no es segura pero el precio es el mismo, tal cual."""
    de_la_tabla = _de_la_tabla(
        linea.linea.unidad, concepto.concepto.clave_unidad, concepto.concepto.unidad
    )
    if de_la_tabla is None and _mismo_precio(concepto, linea):
        return _TAL_CUAL
    return de_la_tabla


def _en_la_linea(concepto: ConceptoComparado, linea: _Linea) -> Decimal | None:
    """Su cantidad en la unidad de `linea`, o None si no es segura."""
    conversion = _conversion(concepto, linea)
    return None if conversion is None else conversion.cantidad(concepto.cantidad)


def _por_la_descripcion(concepto: ConceptoComparado, lineas: list[_Linea]) -> _Linea | None:
    """La que comparte más palabras con el concepto, si es una sola y comparte al menos una."""
    palabras = _palabras(concepto.descripcion)
    comparten = [(len(palabras & linea.palabras), linea) for linea in lineas]
    mas = max(n for n, _ in comparten)
    ganadoras = [linea for n, linea in comparten if n == mas]
    return ganadoras[0] if mas and len(ganadoras) == 1 else None


def _hacen_grupo(lineas: list[_Linea]) -> bool:
    """El mismo SKU (no vacío), o el mismo precio y la misma unidad, en todas."""
    skus = {linea.sku for linea in lineas}
    if len(skus) == 1 and "" not in skus:
        return True
    return len({(linea.linea.precio, linea.unidad) for linea in lineas}) == 1


def _llenar(concepto: ConceptoComparado, lineas: list[_Linea], pareja: Pareja) -> None:
    """Le pasa a `lineas` lo que trae `concepto`, por su orden, cada una hasta lo que le queda (lo
    que sobra, en la última), y anota su cifra de orden."""
    concepto.pareja, concepto.lineas = pareja, tuple(lineas)
    queda = sum((linea.queda_importe for linea in lineas), CERO)
    concepto.cifra_de_orden = max(min(concepto.importe, queda), CERO)
    concepto.cantidad_de_la_linea = sum((linea.queda_cantidad for linea in lineas), CERO)
    conversiones = {_conversion(concepto, linea) for linea in lineas}
    conversion = conversiones.pop() if len(conversiones) == 1 else None
    concepto._conversion = conversion
    importes = _repartir(concepto.importe, [linea.queda_importe for linea in lineas])
    if conversion is None:
        concepto.cantidad_en_la_linea = None
        cantidades = [None] * len(lineas)
        otras = [(concepto.cantidad, concepto.unidad)] + [None] * (len(lineas) - 1)
    else:
        concepto.cantidad_en_la_linea = conversion.cantidad(concepto.cantidad)
        cantidades = _repartir(
            concepto.cantidad_en_la_linea, [linea.queda_cantidad for linea in lineas]
        )
        concepto._valor = sum(
            (parte * linea.linea.precio for parte, linea in zip(cantidades, lineas, strict=True)),
            CERO,
        )
        otras = [None] * len(lineas)
    for linea, importe, cantidad, otra in zip(lineas, importes, cantidades, otras, strict=True):
        linea.recibe(concepto, importe, cantidad, otra)


def _repartir(total: Decimal, caben: list[Decimal]) -> list[Decimal]:
    """`total` en el orden de `caben`, cada uno hasta lo que cabe (nada si es negativo); lo que
    sobra, en el último."""
    partes = []
    for cabe in caben[:-1]:
        parte = min(total, max(cabe, CERO))
        partes.append(parte)
        total -= parte
    return [*partes, total]


def _sin_desglose(concepto: ConceptoComparado, lineas: list[_Linea]) -> None:
    """Si su importe iguala lo que le falta al pedido entero, cubre cada línea a la que le queda
    algo, hasta lo que le queda."""
    falta = sum((linea.queda_importe for linea in lineas), CERO)
    if abs(concepto.importe - falta) > UN_PESO:
        return
    concepto.pareja, concepto.por_que = Pareja.SIN_DESGLOSE, None
    concepto.marcas = (Marca.EN_EL_CONCEPTO_SIN_DESGLOSE,)
    concepto.cifra_de_orden = concepto.importe
    cubiertas = []
    for linea in lineas:
        importe = max(linea.queda_importe, CERO)
        cantidad = max(linea.queda_cantidad, CERO)
        if not importe and not cantidad:
            continue
        linea.sin_desglose = True
        linea.recibe(concepto, importe, cantidad, None)
        cubiertas.append(linea)
    concepto.lineas = tuple(cubiertas)


# Marcar.


def _marcar(conceptos: list[ConceptoComparado], antes: dict, *, ve_costos: bool) -> None:
    """Las marcas y las casillas de los conceptos de una factura: los que caen en las mismas
    líneas, juntos."""
    juntos: dict[tuple, list[ConceptoComparado]] = defaultdict(list)
    for concepto in conceptos:
        if concepto.pareja in (Pareja.LINEA, Pareja.GRUPO):
            juntos[concepto.lineas].append(concepto)
        elif concepto.pareja == Pareja.NINGUNA:
            concepto.marcas = (
                Marca.PUEDE_SER_DE_VARIAS
                if concepto.lineas_posibles
                else Marca.NO_ESTA_EN_EL_PEDIDO,
            )
    for lineas, suyos in juntos.items():
        base = _juzgar(
            [(c, c._conversion) for c in suyos],
            list(lineas),
            antes,
            cantidad=sum((c.cantidad_en_la_linea or CERO for c in suyos), CERO),
            importe=sum((c.importe for c in suyos), CERO),
        )
        for concepto in suyos:
            concepto.marcas = _en_orden({base[concepto], *_que_se_le_suman(concepto)})
        _casillas(suyos, list(lineas), antes, ve_costos=ve_costos)


def _juzgar(
    conceptos: list[tuple[ConceptoComparado, _Conversion | None]],
    lineas: list[_Linea],
    antes: dict,
    *,
    cantidad: Decimal,
    importe: Decimal,
) -> dict[ConceptoComparado, Marca]:
    """«Rebasa», «precio distinto», «falta», «igual» o «no se puede comparar» de cada uno de
    `conceptos` (con su conversión a la unidad de las líneas, o None), juzgados juntos contra lo que
    les quedaba a `lineas` en `antes`: `cantidad` (en la unidad de las líneas) e `importe`, su
    suma."""
    if any(linea.no_se_sabe for linea in lineas):
        return {c: _sin_saber_cuanto_queda(c, conversion, lineas) for c, conversion in conceptos}
    quedaba_cantidad = sum((antes[linea][0] for linea in lineas), CERO)
    quedaba_importe = sum((antes[linea][1] for linea in lineas), CERO)
    if all(conversion is not None for _, conversion in conceptos):
        valor = sum(
            (
                parte * linea.linea.precio
                for parte, linea in zip(
                    _repartir(cantidad, [antes[linea][0] for linea in lineas]), lineas, strict=True
                )
            ),
            CERO,
        )
        if cantidad > quedaba_cantidad:
            marca = Marca.REBASA
        elif abs(importe - valor) > UN_PESO:
            marca = Marca.PRECIO_DISTINTO
        elif cantidad < quedaba_cantidad:
            marca = Marca.FALTA
        else:
            marca = Marca.IGUAL
    elif importe - quedaba_importe > UN_PESO:
        marca = Marca.REBASA
    elif quedaba_importe - importe > UN_PESO:
        marca = Marca.FALTA
    else:
        marca = Marca.IGUAL
    return {c: marca for c, _ in conceptos}


def _sin_saber_cuanto_queda(
    concepto: ConceptoComparado, conversion: _Conversion | None, lineas: list[_Linea]
) -> Marca:
    """En una línea de un empate de una ligada: «precio distinto» si su precio, en la unidad de la
    línea, difiere del de cada una por más de un centavo; si no, «no se puede comparar»."""
    if conversion is not None and all(
        abs(conversion.precio(concepto.precio) - linea.linea.precio) > UN_CENTAVO
        for linea in lineas
    ):
        return Marca.PRECIO_DISTINTO
    return Marca.NO_SE_PUEDE_COMPARAR


def _que_se_le_suman(concepto: ConceptoComparado) -> set[Marca]:
    marcas = set()
    lineas = concepto.lineas
    tasa = CERO if concepto.tasa is None else concepto.tasa  # exento y 0 % son lo mismo
    if any(tasa != linea.linea.tasa_de_iva for linea in lineas):
        marcas.add(Marca.IVA_A_OTRA_TASA)
    if concepto._conversion is None:
        marcas.add(Marca.DOS_CANTIDADES)
    numero = _sin_separadores(concepto.numero)
    if (
        concepto.por_que != PorQue.SKU
        and numero
        and any(linea.sku and linea.sku != numero for linea in lineas)
    ):
        marcas.add(Marca.SKU_DISTINTO)
    return marcas


def _en_orden(marcas: Iterable[Marca]) -> tuple[Marca, ...]:
    return tuple(sorted(set(marcas), key=lambda marca: marca.gravedad))


# Las casillas.

_SIN_SKU = "el pedido no tiene SKU"
_SIN_NUMERO = "la factura no trae número"
_NO_SE_SABE = "no se sabe cuánto queda"
# Lo que le falta a una casilla para asegurar, en el veredicto azul.
_PARCIAL = "la cantidad es parcial"
_EN_OTRA_UNIDAD = "las cantidades van en otra unidad"
_SIN_VER_EL_PRECIO = "el precio no lo ves"
# El veredicto sin ninguna casilla que coincida, ámbar o azul.
_NO_COINCIDE_NADA = "No coincide nada: no asegura que sea la misma"


def _casillas(
    suyos: list[ConceptoComparado], lineas: list[_Linea], antes: dict, *, ve_costos: bool
) -> None:
    """Las de los conceptos de una factura que caen en `lineas` (una o un grupo), juzgados
    juntos en la cantidad contra lo que les quedaba en `antes`."""
    cantidades = _casillas_de_cantidad(suyos, lineas, antes)
    for concepto in suyos:
        concepto.casillas = Casillas(
            sku=_casilla_de_sku(concepto, lineas),
            cantidad=cantidades[concepto],
            precio=_casilla_de_precio(concepto, lineas) if ve_costos else None,
        )


def _casilla_de_sku(concepto: ConceptoComparado, lineas: list[_Linea]) -> Casilla:
    numero = _sin_separadores(concepto.numero)
    de_la_linea = ", ".join({linea.sku: linea.linea.sku for linea in lineas if linea.sku}.values())
    if numero and any(linea.sku and linea.sku != numero for linea in lineas):
        estado, texto = Estado.DISTINTO, f"{concepto.numero} contra {de_la_linea}"
    elif not all(linea.sku for linea in lineas):
        estado, texto = Estado.SIN_DATO, _SIN_SKU
    elif not numero:
        estado, texto = Estado.SIN_DATO, _SIN_NUMERO
    else:
        estado, texto = Estado.COINCIDE, f"el mismo ({de_la_linea})"
    falta = texto if estado == Estado.SIN_DATO else ""
    return Casilla(estado, concepto.numero, de_la_linea, texto, falta)


def _casillas_de_cantidad(
    suyos: list[ConceptoComparado], lineas: list[_Linea], antes: dict
) -> dict[ConceptoComparado, Casilla]:
    """La suma de los que tienen unidad segura contra lo que les quedaba a `lineas`; los demás
    no se juzgan."""
    unidad = lineas[0].linea.unidad
    quedaba = sum((antes[linea][0] for linea in lineas), CERO)
    de_la_linea = _cuanto(quedaba, unidad)
    if any(linea.no_se_sabe for linea in lineas):
        return {
            c: Casilla(Estado.PARCIAL, _cuanto(c.cantidad, c.unidad), "", _NO_SE_SABE, _NO_SE_SABE)
            for c in suyos
        }
    seguros = [c for c in suyos if c._conversion is not None]
    suma = sum((c.cantidad_en_la_linea for c in seguros), CERO)
    estado, juicio = _juicio_de_la_cantidad(suma, quedaba, unidad)
    juicio = _con_los_otros(max(len(seguros) - 1, 0)) + juicio
    casillas = {}
    for concepto in suyos:
        del_concepto = _cuanto(concepto.cantidad, concepto.unidad)
        if concepto._conversion is None:
            casillas[concepto] = Casilla(
                Estado.PARCIAL,
                del_concepto,
                de_la_linea,
                f"dos cantidades ({del_concepto} contra {de_la_linea})",
                _EN_OTRA_UNIDAD,
            )
        else:
            falta = _PARCIAL if estado == Estado.PARCIAL else ""
            casillas[concepto] = Casilla(estado, del_concepto, de_la_linea, juicio, falta)
    return casillas


def _juicio_de_la_cantidad(suma: Decimal, quedaba: Decimal, unidad: str) -> tuple[Estado, str]:
    if suma == quedaba:
        return Estado.COINCIDE, f"lo que queda ({_cuanto(quedaba, unidad)})"
    if suma < quedaba:
        return Estado.PARCIAL, f"{cifra(suma)} de {_cuanto(quedaba, unidad)} que quedan"
    if quedaba > 0:
        quedan = f"quedan {_cuanto(quedaba, unidad)}"
        return Estado.DISTINTO, f"{cifra(suma)} y {quedan}: rebasa por {cifra(suma - quedaba)}"
    return Estado.DISTINTO, f"{cifra(suma)} y ya no queda nada: rebasa por {cifra(suma)}"


def _con_los_otros(cuantos: int) -> str:
    if not cuantos:
        return ""
    if cuantos == 1:
        return "con el otro concepto de esta factura: "
    return f"con los otros {cuantos} conceptos de esta factura: "


def _casilla_de_precio(concepto: ConceptoComparado, lineas: list[_Linea]) -> Casilla:
    if concepto._conversion is None:
        [primera, *_] = lineas
        del_concepto = f"{pesos(concepto.precio)} el {concepto.unidad}"
        de_la_linea = f"{pesos(primera.linea.precio)} el {primera.linea.unidad}"
        return Casilla(
            Estado.PARCIAL,
            del_concepto,
            de_la_linea,
            f"en otra unidad ({del_concepto} contra {de_la_linea})",
            _EN_OTRA_UNIDAD,
        )
    del_concepto = pesos(concepto._conversion.precio(concepto.precio))
    de_la_linea = pesos(_precio_de_la_linea(concepto, lineas))
    if abs(concepto.importe - concepto._valor) <= UN_PESO:
        return Casilla(Estado.COINCIDE, del_concepto, de_la_linea, f"el mismo ({de_la_linea})")
    return Casilla(
        Estado.DISTINTO, del_concepto, de_la_linea, f"{del_concepto} contra {de_la_linea}"
    )


def _precio_de_la_linea(concepto: ConceptoComparado, lineas: list[_Linea]) -> Decimal:
    """El de la línea; en un grupo de precios distintos, el de su valor por unidad."""
    precios = {linea.linea.precio for linea in lineas}
    if len(precios) == 1 or not concepto.cantidad_en_la_linea:
        return lineas[0].linea.precio
    return concepto._valor / concepto.cantidad_en_la_linea


def _cuanto(cantidad: Decimal, unidad: str) -> str:
    """«60 tramo», «2,000 kg»."""
    return f"{cifra(cantidad)} {unidad}".strip()


# El resumen.


def _resumen(conceptos: Sequence[ConceptoComparado]) -> Resumen:
    """De la marca menos grave a la más grave; al final, el concepto sin desglose y el anticipo."""
    aparte = (Marca.EN_EL_CONCEPTO_SIN_DESGLOSE, Marca.ANTICIPO)
    de_la_lista = sorted(
        {c.marca for c in conceptos if c.marca not in aparte}, key=lambda m: -m.gravedad
    )
    cuentas = []
    for marca in [*de_la_lista, *aparte]:
        suyos = [c for c in conceptos if c.marca == marca]
        if suyos:
            cuentas.append((marca, len(suyos), _en_el_resumen(marca, suyos)))
    return Resumen(len(conceptos), tuple(cuentas))


def _en_el_resumen(marca: Marca, suyos: list[ConceptoComparado]) -> str:
    if marca == Marca.PUEDE_SER_DE_VARIAS:
        textos = {c.texto for c in suyos}
        if len(suyos) == 1:
            return textos.pop()
        if len(textos) == 1:
            return textos.pop().replace("puede ser", "pueden ser", 1)
        return "pueden ser de más de una línea"
    if len(suyos) > 1:
        return _EN_PLURAL.get(marca, marca.value)
    return marca.value


def _de_las_lineas(numeros: list[int]) -> str:
    """«puede ser de la línea 3 o de la 4», «puede ser de la línea 2, de la 3 o de la 4»."""
    [primera, *otras] = numeros
    if not otras:
        return f"puede ser de la línea {primera}"
    *medio, ultima = otras
    return (
        f"puede ser de la línea {primera}"
        + "".join(f", de la {n}" for n in medio)
        + f" o de la {ultima}"
    )


# La normalización.


def _sin_acentos(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _sin_separadores(numero: str) -> str:
    """Un SKU o un número de identificación sin espacios ni separadores, en mayúsculas:
    «TUB-PVC-4», «tub pvc 4» y «TUB.PVC 4» son «TUBPVC4»."""
    return "".join(c for c in _sin_acentos(numero).upper() if c.isalnum())


def _palabras(descripcion: str) -> set[str]:
    """Las de 3 letras o cifras o más, sin acentos ni mayúsculas."""
    return {p for p in re.findall(r"[^\W_]+", _sin_acentos(descripcion).lower()) if len(p) >= 3}


def _unidad_de(texto: str):
    """La de la tabla, o su texto normalizado si no está en ella: para el grupo."""
    normal = normalizado(texto)
    return _POR_ALIAS.get(normal, normal)
