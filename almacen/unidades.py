"""Unidades de compra: «1 SACO = 0.05 TON», un nombre del catálogo de unidades con su factor a
la unidad de Opus de una clave, con historial, y el valor «cantidad en una unidad de compra»,
que es quien convierte a unidad de Opus y de regreso.

Una unidad se da de alta para un insumo, desde su obra o desde otra de su almacén, y **aplica** a
todo insumo de cualquier obra con la misma clave y la misma unidad de Opus normalizada (ADR 0019):
la comparten. Viven en el almacén (abajo de compras) porque las existencias también se consultan en
ellas. Las da de alta quien edita requisiciones, pedidos o almacén en alguna obra del almacén de la
del insumo (`almacen.acceso.da_de_alta_unidades`; cada vista lo pregunta). Cada documento (renglón
de requisición, cotización, pedido, recepción, salida…) guarda el nombre y el factor con que se
capturó, así que cambiar el factor no altera lo ya capturado, también en un borrador.

    definir(quien, insumo, nombre, factor, *, desde=None) -> UnidadDeCompra   # YaExiste si la
                                                           # clave la tiene; `desde`, la obra
                                                           # del alta si no es la del insumo
    definir_varias(quien, [(insumo, nombre, factor)]) -> [UnidadDeCompra]   # las de una carga,
                                                           # juntas: todas o ninguna
    aplica(unidad, insumo) -> bool                         # misma clave y unidad de Opus
    al_reabrir(unidad, insumo, capturado=None) -> Unidad   # una que aplica, o la que ya tenía
    no_es_la_de_hoy(capturada, unidad, insumo) -> bool     # va en ella con otro nombre o factor
    obras_que_comparten(insumo) -> QuerySet[Obra]          # las de un insumo al que aplican
    de(insumo) -> [UnidadDeCompra]                         # las que le aplican, por nombre
    por_insumo(insumos) -> {insumo_pk: [UnidadDeCompra]}   # por nombre; sin los que no tienen
    dejan_de_aplicar({insumo: unidad de Opus nueva}) -> {insumo_pk: [UnidadDeCompra]}
    registrar_al_renombrar(nombre, reaccion)   # otra app sigue a `renombrar` (#91)
    unidad.cambios.all()   # historial (quién y desde qué obra), el más nuevo primero

**La corrección de factor** (`CorreccionDeFactor`): una unidad compartida pesa en todas las obras,
así que su factor no lo cambia quien captura. Compras propone otro, con motivo (quien edita
pedidos en alguna obra que la comparte), y mientras no se autoriza vale el actual; el
administrador la autoriza o la rechaza con motivo, y quien la propuso recibe el aviso en la obra
desde la que la propuso, con `enlace` si abre su pantalla (`abre`, la pregunta de quien la
tiene, como en `obras.avisos`). Un `enlace` sin `abre` es un `ValueError` al entrar, antes de
cambiar nada, también al corregir directo sin propuesta pendiente. Él también corrige directo,
sin propuesta; si había una pendiente, queda reemplazada y quien la propuso recibe el aviso.
Quién puede cada cosa lo preguntan las vistas (`compras.acceso`,
`almacen.acceso.ADMINISTRAN_UNIDADES`). Cada paso queda en el historial con la obra desde la
que se hizo. Los cuatro bloquean primero la unidad y luego la corrección (ADR 0010), y leen el
factor ya con el candado.

    proponer(quien, unidad, factor, motivo, *, obra) -> CorreccionDeFactor   # reemplaza la
                                                                             # pendiente
    pendiente(unidad) -> CorreccionDeFactor | None
    pendientes(unidades) -> {unidad_pk: CorreccionDeFactor}
    autorizar(quien, correccion, *, obra, enlace="", abre=None)          # el factor nuevo
    rechazar(quien, correccion, motivo, *, obra, enlace="", abre=None)   # el factor no cambia
    cambiar_factor(quien, unidad, factor, *, obra, enlace="", abre=None)   # directo, desde
                                                                           # `obra`

**La revisión** es un control posterior del administrador: la unidad se usa desde que se dio de
alta (`revisada` en falso) y le llega a sus pendientes hasta que la marca revisada, y con ella su
nombre del catálogo, si era nuevo. Un nombre agregado a mano, sin unidad de compra, le llega
aparte y lo marca revisado en la página del catálogo.

    revisar(quien, unidad, *, obra)                            # desde `obra`
    revisar_nombre(guardado)                                   # el nombre, sin su unidad

**El catálogo de unidades** (`NombreDeUnidad`): dos nombres son el mismo sin mayúsculas, acentos,
espacios ni puntos («pza.», «PZA» y «Pza»). El que se busca y se muestra suma las unidades de
Opus de los insumos, calculadas; una que solo es de Opus entra a la tabla, ya revisada, la
primera vez que se usa como unidad de compra. La unidad de Opus de un insumo no es unidad de
compra suya.

    normalizado(nombre) -> str      # «PZA»
    mismo_nombre(uno, otro) -> bool
    se_parecen(uno, otro) -> bool   # «PZA» y «PZAS»: distintos, pero casi iguales
    catalogo() -> [str]             # la tabla y las unidades de Opus, cada nombre una vez
    por_normalizado() -> {str: str}   # el mismo catálogo, cada nombre por su normalizado
    parecidos(nombre) -> [str]      # los del catálogo que se le parecen, si es nuevo
    parecidos_entre(normalizado, por_el_suyo) -> [str]   # lo mismo entre nombres que ya vienen
                                    # por su normalizado: quien compara muchos contra los mismos
                                    # (una carga) normaliza cada uno una sola vez
    buscar(texto, insumo) -> [EnElCatalogo]   # los que lo contienen (hasta EN_LA_BUSQUEDA), y
                                              # si el insumo los tiene
    nombres_del_catalogo() -> [NombreDelCatalogo]   # cada uno con las claves en que es unidad
                                                    # de compra y si es de Opus (su página)
    agregar_nombre(quien, nombre, *, obra) -> NombreDeUnidad   # a la tabla, sin unidad de
                                                                # compra, desde `obra`
    renombrar(guardado, nuevo)   # el administrador: lo ya capturado conserva su nombre
    borrar(guardado)             # el administrador: solo uno que nadie usa

Una unidad de Opus no se renombra ni se borra, aunque esté en la tabla.

**La unidad por omisión** (`UnidadPorOmision`): cada captura anota al guardar, por insumo (y con
él, su obra) y tipo de documento, la unidad con que capturó; la siguiente de ese tipo arranca en
ella. Dar de alta una unidad no la cambia, ni capturar en otra obra que comparte la clave. La
propuesta del programa la lee, pero no anota: no la captura nadie.

    anotar(insumo, tipo, unidad | None)                         # None: la de Opus
    anotar_varias(tipo, [(insumo, unidad | None)])              # las que se guardan juntas
    por_omision(insumos, tipo) -> {insumo_pk: UnidadDeCompra}   # sin los que van en la de Opus
    por_omision_del_almacen(insumos) -> {insumo_pk: UnidadDeCompra}   # la última de DEL_ALMACEN
    arranca_en(insumo, *, por_omision, eligio=False, elegida=None) -> UnidadDeCompra | None
                    # la elegida (None: la de Opus) si se eligió y le aplica; si no, la por
                    # omisión; sin ella, la de Opus

**El valor** (sin base de datos):

    Unidad(nombre="", factor=1)          # la de un documento; vacía = la de Opus (= OPUS)
    Unidad.de(unidad_de_compra | None)   # None = la de Opus
    unidad.es_de_opus / unidad.nombre_en(insumo)
    unidad.es_la_misma(otra) -> bool     # el mismo factor y el mismo nombre del catálogo
    en_una_sola(unidades) -> bool        # todas la misma
    unidad.desde_opus(cantidad_en_opus, decimales=10) -> Decimal   # de regreso, a la unidad
    unidad.tope_desde_opus(tope_en_opus, decimales=10) -> Decimal   # hacia abajo: el máx
    unidad.costo_desde_opus(costo) -> Decimal           # el costo por unidad de Opus, por unidad
    unidad.costo_a_opus(costo) -> Decimal               # el costo por unidad, por la de Opus
    unidad.costo_en(costo, otra_unidad) -> Decimal      # el costo por unidad, por una de otra
    Cantidad(cantidad, unidad=OPUS, despues_de=0)       # cantidad en una unidad
    Cantidad.en(cantidad, unidad_de_compra | None)
    cantidad.en_opus -> Decimal                         # cantidad × factor
    cantidad.convertida_a(otra_unidad) -> Decimal       # pasando por la de Opus
    cantidad.lo_mas_corto_en(otra_unidad, magnitud=0) -> Decimal   # convertida, sin el resto
    cantidad.es_residuo_frente_a(otra_unidad, magnitud=0) -> bool   # de ir y venir entre dos
    es_residuo(cantidad, magnitud=0) -> bool   # menos de una milmillonésima por unidad de magnitud
    lo_que_sale(cantidad, existencia) -> Decimal   # la que cubre la existencia salvo el resto de
                                                   # convertir (TOPE_DEL_RESTO) se la lleva
    lo_mas_que_sale(unidad, existencia, *, decimales) -> Decimal   # el tope del aviso
    hacia_abajo(tope, decimales) -> Decimal   # el único redondeo hacia abajo
    repartir(cantidad, {quien: peso}) -> {quien: Decimal}   # en proporción; suman la cantidad
    a_diez_decimales(valor) -> Decimal   # HALF_UP, como el valor: también una cantidad que se
                                         # divide sin convertir de unidad

Para la ventana «Otra unidad…» y las capturas con su selector (el navegador nunca hace cuentas:
se las pide al almacén, `almacen.views_unidades`):

    al_reves(valor) -> Decimal   # «1 TON = 148.8 PZA» es 1 PZA = 1/148.8 TON, HALF_UP a diez
    convertir_lo_escrito(cantidad, de, a, *, decimales, tope_de=None, tope_a=None) -> Decimal
                                 # al cambiar de unidad: a los decimales del campo, sin pasar
                                 # del máx en `a` si no pasaba del de `de`
    sale_de(escrita, origenes, *, pasando_por) -> bool   # ¿la dejó cambiar de unidad, una o más
                                 # veces, alguna de esas cantidades?
    convertir_el_precio(precio, de, a, *, decimales) -> Decimal
                                 # el que vale lo mismo en `a`, a los decimales del campo

**La misma unidad de compra es nombre y factor** (`es_la_misma`): dos cantidades van en la misma
solo si coinciden el factor y el nombre con que se capturaron, comparado como en el catálogo; dos
kilos de distinto factor son dos unidades. Así comparan sus unidades la requisición por insumo,
«Editar cantidades» y el comparativo (spec #847).

La unidad de Opus es una unidad más, con factor 1, y es el pivote: de una unidad de compra a
otra se pasa por ella (la misma cantidad en Opus de ida y de vuelta); entre dos con el mismo
factor no hay nada que convertir. Un precio va al revés que una cantidad (`costo_a_opus`
divide entre el factor) y de una unidad de compra a otra también pasa por la de Opus
(`costo_en`). Un documento que la guarda vacía (el traspaso) la lee con `Unidad("", 1)` y la
nombra con `nombre_en(insumo)`.
Toda conversión redondea HALF_UP a diez decimales (`desde_opus`, a los que se le pidan: así se lee
lo propuesto por el programa, a los de la captura; se escribe con `convertir_lo_escrito`, sin pasar
del saldo por requisitar si cabía: `compras.requisiciones.a_la_unidad_del_renglon`), con la
precisión que haga falta para que el producto o el cociente no se redondeen antes, salvo la de un
**tope** (lo más que acepta una captura: la existencia, lo por requisitar…): `tope_desde_opus` lo
pasa a la unidad hacia abajo, a los decimales del campo en que se captura, para que lo capturado, de
regreso a la de Opus, nunca lo rebase (HALF_UP puede subirlo: 3 bulto son 0.4285714286 caja de 7,
que de regreso son 3.0000000002). **Lo parcial va por acumulados**: la parte de un
total que ya lleva `despues_de` (en la misma unidad) vale `en_opus(despues_de + cantidad) -
en_opus(despues_de)`, así que n partes suman exactamente lo que el total.

**Un solo umbral, relativo a la magnitud** (`es_residuo`): es residuo de redondeo un resto de
menos de una milmillonésima por cada unidad de la magnitud de la que es resto, y nunca menos de
una milmillonésima (sin magnitud, una milmillonésima). La existencia del libro se juzga en la
de Opus y sin magnitud.

Lo que queda de ir y venir entre dos unidades (`es_residuo_frente_a`): el factor va a diez
decimales, así que se desvía hasta 5E-11 de unidad de Opus por cada unidad que se convierte, y
el error crece con la cantidad de unidades convertidas de cada una; de las dos, la más chica es
la que tiene más (60 000 minutos de 0.0166666667 h ya son 1000.000002 h). Entre las dos, a lo
más 1E-10 de unidad de Opus por cada unidad de la chica, más el redondeo a diez decimales de
cada paso. Por eso el resto se mide en la más grande entre la unidad grande y la de Opus, y el
umbral es una milmillonésima de unidad de Opus por cada unidad convertida de la chica, diez
veces el error, expresada en esa unidad de medida: la magnitud son las unidades de la chica,
como si fueran de Opus, llevadas a ella. El mínimo de una milmillonésima de la unidad de medida
cubre su redondeo a diez decimales, y en una más grande que la de Opus el umbral no se afloja:
1 000 000 kg pedidos en toneladas admiten 1E-6 toneladas, un gramo. Con cualquier par de
factores con periodo y en los dos sentidos, el resto del número redondo queda más de doce veces
abajo del umbral. Entre dos con el mismo factor no hay nada que convertir ni error que crezca:
el resto se juzga en su unidad y sin magnitud.

**El número más corto que dice lo mismo** (`lo_mas_corto_en`): la conversión de una cantidad que se
va a guardar y a comparar después, sin el resto de convertir. De los números de cero a cuatro
decimales (los que muestran las pantallas), el de menos decimales que difiere de la conversión solo
en un residuo de ir y venir (`es_residuo_frente_a`); si ninguno, la conversión tal cual: 10 M2 en
PZA de 0.1666666667 M2 son 60, no 59.999999988, y 200 bulto en rollo de 7 siguen siendo
28.5714285714. Así propone el pedido lo por pedir en la unidad de la cotización.

**La salida que cubre la existencia** (`lo_que_sale`, que aplica `almacen.libro`): una cantidad
en una unidad de factor distinto de 1 que difiere de la existencia en menos de `TOPE_DEL_RESTO`
(0.00005, medio cuarto decimal: lo que muestran las pantallas), medida en esa unidad y en la de
Opus, se lleva toda la existencia; con el tope o más no hay residuo: lo que rebasa se rechaza y lo
que queda corto deja su resto. El tope es fijo: no crece con lo chico del factor ni con lo que haya
salido antes, así que la regla no le pregunta nada al libro. Se mide también en la de Opus por la
unidad más grande que ella: 2.1429 caja de 7 bulto difieren de 15 bulto en 0.000043 caja, pero son
15.0003 bulto, y se rechazan. Con factor 1 no se aplica: no hay nada que convertir. El residuo de la
existencia (`es_residuo`, que la lee 0) sigue igual, y sobre él no hay tope: de una existencia que
se lee 0 no hay nada que cubrir, sale la conversión y solo cabe la de justo ese residuo. Lo más que
acepta así en una unidad (`lo_mas_que_sale`) es el tope con que avisa la pantalla, una cuenta sin
ciclo: el mayor número del campo cuya conversión no llega a la existencia más el tope. 60 PZA de
0.1666666667 M2 con 10 M2 no avisan, aunque el máx hacia abajo sea 59.999999988: a diez decimales
acepta hasta 60.000049988; a cuatro, 60.

El mismo tope, en la unidad de Opus, decide otras dos cosas fuera de aquí: cuánto puede pasar lo
cargado a una partida de su explosión sin quedar «fuera de explosión» (`almacen.salidas`) y qué
diferencia de un conteo se lee 0 y no arma ajuste (`almacen.conteos`). Moverlo mueve las tres.

Los movimientos del libro (`almacen.libro`) reciben la `Cantidad` y convierten ellos; quien ya
tiene la cantidad en unidad de Opus manda `Cantidad(en_opus)`.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext
from operator import attrgetter

from django.db import transaction
from django.db.models import Min, QuerySet
from django.utils import timezone

from almacen.cifras import DECIMALES_EN_PANTALLA, exacta
from almacen.models import (
    CambioDeUnidadDeCompra,
    CorreccionDeFactor,
    EstadoDeCorreccion,
    NombreDeUnidad,
    TipoDeDocumento,
    UnidadDeCompra,
    UnidadPorOmision,
)
from obras import avisos
from obras.models import Obra
from presupuesto import unidad_de_opus
from presupuesto.models import Insumo

CERO = Decimal(0)
UNO = Decimal(1)
# «¿Este usuario abre la pantalla del enlace en la obra?», como en `obras.avisos`.
Abre = Callable[[object, Obra], bool]
_DIEZ_DECIMALES = Decimal("1E-10")
# Un resto menor, por cada unidad de la magnitud de la que es resto, es residuo de redondeo
# (las cantidades van a diez decimales).
_UMBRAL = Decimal("1E-9")
# Lo escrito en una unidad de compra que difiere de la existencia en menos, en esa unidad y en la
# de Opus, se lleva toda la existencia (`lo_que_sale`): medio cuarto decimal. Es también, en la de
# Opus, lo más que lo cargado a una partida pasa de su explosión sin quedar «fuera de explosión»
# (`almacen.salidas`) y la mayor diferencia de un conteo que no arma ajuste (`almacen.conteos`).
TOPE_DEL_RESTO = Decimal("0.00005")
# Dígitos para multiplicar o dividir sin redondear antes de tiempo: 24 por cada número.
_PRECISION = 60
# Lo más que trae la búsqueda del catálogo.
EN_LA_BUSQUEDA = 20
# Las capturas que mueven el almacén: la requisición y la compra previa no.
DEL_ALMACEN = frozenset(
    {
        TipoDeDocumento.RECEPCION,
        TipoDeDocumento.DEVOLUCION_A_PROVEEDOR,
        TipoDeDocumento.SALIDA,
        TipoDeDocumento.DEVOLUCION_AL_ALMACEN,
        TipoDeDocumento.ENVIO_DE_TRASPASO,
        TipoDeDocumento.RECEPCION_DE_TRASPASO,
        TipoDeDocumento.AJUSTE,
        TipoDeDocumento.CONTEO,
    }
)


class UnidadRechazada(Exception):
    pass


class NoLeAplica(UnidadRechazada):
    """La unidad no le aplica al insumo ni es la que ya tenía lo capturado (`al_reabrir`). Sin
    mensaje: cada operación lo envuelve en su rechazo."""


class YaExiste(UnidadRechazada):
    """La clave ya tiene esa unidad: `unidad` es la que ya tiene."""

    def __init__(self, unidad: UnidadDeCompra, insumo: Insumo):
        self.unidad = unidad
        super().__init__(
            f"La unidad «{unidad.nombre}» ya existe para la clave {insumo.clave}: {unidad}."
        )


@dataclass(frozen=True)
class Unidad:
    """La unidad en que va una cantidad, con su factor a la unidad de Opus. Vacía es la de
    Opus (factor 1)."""

    nombre: str = ""
    factor: Decimal = UNO

    def __post_init__(self):
        if self.factor is None or self.factor <= 0:
            raise ValueError("El factor de una unidad es mayor que cero.")
        if not self.nombre and self.factor != UNO:
            raise ValueError("Una unidad vacía es la de Opus: factor 1.")

    @classmethod
    def de(cls, unidad: UnidadDeCompra | None) -> "Unidad":
        return OPUS if unidad is None else cls(unidad.nombre, unidad.factor)

    @property
    def es_de_opus(self) -> bool:
        return not self.nombre

    def es_la_misma(self, otra: "Unidad") -> bool:
        """¿Va una cantidad en esta unidad en la misma que otra en `otra`? Si coinciden el factor y
        el nombre, comparado como en el catálogo (`mismo_nombre`): «kilo» y «Kilo» son el mismo
        nombre, y dos kilos de distinto factor, dos unidades."""
        return self.factor == otra.factor and mismo_nombre(self.nombre, otra.nombre)

    def nombre_en(self, insumo) -> str:
        """Cómo se llama en los documentos del insumo: la de Opus, con el nombre de Opus."""
        return self.nombre or insumo.unidad

    def a_opus(self, cantidad: Decimal) -> Decimal:
        with localcontext(prec=_PRECISION):
            return a_diez_decimales(Decimal(cantidad) * self.factor)

    def desde_opus(self, cantidad_en_opus: Decimal, decimales: int = 10) -> Decimal:
        """De regreso, a esta unidad, HALF_UP a `decimales` (a los del campo en que se
        captura, para proponer lo que se capturaría)."""
        with localcontext(prec=_PRECISION):
            cociente = Decimal(cantidad_en_opus) / self.factor
            return cociente.quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)

    def tope_desde_opus(self, tope_en_opus: Decimal, decimales: int = 10) -> Decimal:
        """Un tope en unidad de Opus, en esta unidad, hacia abajo a `decimales` (los del campo
        en que se captura): lo que se capture hasta él, de regreso a la de Opus, no lo rebasa."""
        with localcontext(prec=_PRECISION):
            cociente = Decimal(tope_en_opus) / self.factor
        return hacia_abajo(cociente, decimales)

    def costo_desde_opus(self, costo: Decimal) -> Decimal:
        """El costo por unidad de Opus, por una de esta unidad. Va de Opus a esta unidad, como
        `desde_opus`, pero un precio va al revés que una cantidad: multiplica por el factor."""
        return self.a_opus(costo)

    def costo_a_opus(self, costo: Decimal) -> Decimal:
        """El costo por una de esta unidad, por unidad de Opus (divide entre el factor)."""
        return self.desde_opus(costo)

    def costo_en(self, costo: Decimal, otra: "Unidad") -> Decimal:
        """El costo por una de esta unidad, por una de `otra`: pasando por la de Opus; con el
        mismo factor, el mismo."""
        if otra.factor == self.factor:
            return a_diez_decimales(Decimal(costo))
        return otra.costo_desde_opus(self.costo_a_opus(costo))


OPUS = Unidad()


def en_una_sola(unidades) -> bool:
    """¿Van en la misma todas estas `Unidad` (`Unidad.es_la_misma`)?"""
    unidades = list(unidades)
    return all(unidades[0].es_la_misma(otra) for otra in unidades[1:])


@dataclass(frozen=True)
class Cantidad:
    """Una cantidad en una unidad. `despues_de` es lo que ya se convirtió del mismo total, en
    la misma unidad (lo ya devuelto de una salida…): la parte se convierte por acumulados."""

    cantidad: Decimal
    unidad: Unidad = OPUS
    despues_de: Decimal = CERO

    @classmethod
    def en(cls, cantidad: Decimal, unidad: UnidadDeCompra | None) -> "Cantidad":
        return cls(cantidad, Unidad.de(unidad))

    @property
    def en_opus(self) -> Decimal:
        return self.convertida_a(OPUS)

    def convertida_a(self, otra: Unidad) -> Decimal:
        """En `otra` unidad, pasando por la de Opus: a Opus y de ahí a `otra`, cada paso
        HALF_UP; la parte, por acumulados. Con el mismo factor, la misma cantidad."""

        def total(cantidad: Decimal) -> Decimal:
            if otra.factor == self.unidad.factor:
                return a_diez_decimales(Decimal(cantidad))
            return otra.desde_opus(self.unidad.a_opus(cantidad))

        if not self.despues_de:
            return total(self.cantidad)
        with localcontext(prec=_PRECISION):
            hasta = self.despues_de + self.cantidad
        return total(hasta) - total(self.despues_de)

    def lo_mas_corto_en(self, otra: Unidad, magnitud: Decimal = CERO) -> Decimal:
        """Convertida a `otra`, el número más corto que dice lo mismo: el de menos decimales, hasta
        `cifras.DECIMALES_EN_PANTALLA`, que difiere de la conversión solo en un residuo de convertir
        entre las dos. Si ninguno, es una fracción de verdad y queda la conversión. `magnitud` (en
        su misma unidad): la cantidad de la que es parte, como en `es_residuo_frente_a`. Con el
        mismo factor no hay resto que quitar, y lo que no es cero nunca queda en cero."""
        convertida = self.convertida_a(otra)
        if otra.factor == self.unidad.factor:
            return convertida
        de_que = Cantidad(magnitud, self.unidad).convertida_a(otra)
        for decimales in range(DECIMALES_EN_PANTALLA + 1):
            corto = convertida.quantize(UNO.scaleb(-decimales), ROUND_HALF_UP)
            resto = Cantidad(corto - convertida, otra)
            if corto and resto.es_residuo_frente_a(self.unidad, magnitud=de_que):
                return corto
        return convertida

    def es_residuo_frente_a(self, otra: Unidad, magnitud: Decimal = CERO) -> bool:
        """¿Es residuo de convertir entre su unidad y `otra`? `magnitud` (en su misma unidad)
        es la cantidad de la que es resto: el error de convertir crece con ella. El resto se mide
        en la más grande de las dos y la de Opus; el umbral es una milmillonésima de unidad de
        Opus por cada unidad convertida de la más chica, expresada en la de medida. Con el mismo
        factor no se convierte: el resto, en su unidad y sin magnitud."""
        if otra.factor == self.unidad.factor:
            medida, magnitud = self.unidad, CERO
        else:
            chica, grande = sorted((self.unidad, otra), key=attrgetter("factor"))
            medida = max(grande, OPUS, key=attrgetter("factor"))
            convertidas = Cantidad(magnitud, self.unidad).convertida_a(chica)
            magnitud = medida.desde_opus(convertidas)  # una de Opus por cada una convertida
        return es_residuo(self.convertida_a(medida), magnitud)


def es_residuo(cantidad: Decimal, magnitud: Decimal = CERO) -> bool:
    """¿Es residuo de redondeo? Un solo umbral, relativo a la magnitud: menos de una
    milmillonésima por cada unidad de `magnitud` (la cantidad de la que es resto), y nunca menos
    de una milmillonésima; con cualquier signo."""
    return abs(cantidad) < _UMBRAL * max(UNO, abs(Decimal(magnitud)))


def lo_que_sale(cantidad: Cantidad, existencia: Decimal) -> Decimal:
    """Lo que de verdad sale de `existencia` (en la de Opus) con `cantidad`: su conversión a la
    de Opus o, si va en una unidad de factor distinto de 1 y lo escrito difiere de la existencia
    en menos del tope del resto de convertir (`TOPE_DEL_RESTO`, en su unidad y en la de Opus),
    toda la existencia. Con el tope o más no hay residuo: lo que rebasa, rebasa (si su conversión,
    HALF_UP a diez decimales, diera justo la existencia, que pasa con un factor de menos de una
    millonésima, sale hacia arriba a diez decimales: la primera cifra del libro que la rebasa), y
    lo que queda corto deja su resto. Con factor 1 no hay nada que convertir, y de una existencia
    que se lee 0 (un residuo de redondeo, `es_residuo`) no hay nada que cubrir: sale la
    conversión. No revisa que alcance: puede rebasarla."""
    en_opus = cantidad.en_opus
    if cantidad.unidad.factor == UNO or es_residuo(existencia):
        return en_opus
    with localcontext(prec=_PRECISION):
        escrita = cantidad.cantidad * cantidad.unidad.factor  # sin redondear
        diferencia = escrita - existencia
    if abs(diferencia) < _tope_del_resto(cantidad.unidad):
        return existencia
    if diferencia > 0 and en_opus <= existencia:
        with localcontext(prec=_PRECISION):
            return escrita.quantize(_DIEZ_DECIMALES, ROUND_CEILING)
    return en_opus


def _tope_del_resto(unidad: Unidad) -> Decimal:
    """El tope del resto de convertir en `unidad`, expresado en la de Opus: `TOPE_DEL_RESTO` de
    `unidad` y nunca más que `TOPE_DEL_RESTO` de la de Opus (el de ella, si `unidad` es más
    grande)."""
    with localcontext(prec=_PRECISION):
        return TOPE_DEL_RESTO * min(UNO, unidad.factor)


def hacia_abajo(tope: Decimal, decimales: int) -> Decimal:
    """Un tope a `decimales`, hacia abajo: lo que se capture o se diga hasta él no lo rebasa. El
    único redondeo hacia abajo: el de `Unidad.tope_desde_opus` y el de la cifra que dice el aviso
    contra la existencia (`almacen.topes.en_el_aviso`)."""
    return Decimal(tope).quantize(UNO.scaleb(-decimales), ROUND_FLOOR)


def lo_mas_que_sale(unidad: Unidad, existencia: Decimal, *, decimales: int) -> Decimal:
    """Lo más que una salida captura en `unidad`, a los `decimales` del campo, sin sacar más de
    `existencia` (en la de Opus) con la regla de `lo_que_sale`: el mayor número del campo cuya
    conversión, sin redondear, no llega a la existencia más el tope del resto. 60 PZA de
    0.1666666667 M2 con 10 M2: el tope hacia abajo es 59.999999988, pero hasta 60.000049988 salen
    los 10 M2. Una cuenta, sin ciclo: termina con cualquier factor. Con factor 1 no hay resto que
    pase, y de una existencia que se lee 0 (`es_residuo`) no hay nada que llevarse: el tope
    (`tope_desde_opus`)."""
    tope = unidad.tope_desde_opus(existencia, decimales)
    if unidad.factor == UNO or es_residuo(existencia):
        return tope.normalize()
    with localcontext(prec=_PRECISION):
        # Los pasos del campo que caben en el límite, exactos: si caben justos, el último ya llega.
        limite = (existencia + _tope_del_resto(unidad)).scaleb(decimales)
        pasos, sobra = divmod(limite, unidad.factor)
        if not sobra:
            pasos -= 1
        return pasos.scaleb(-decimales).normalize()


def al_reves(valor: Decimal) -> Decimal:
    """La otra lectura de una equivalencia: «1 TON = 148.8 PZA» es «1 PZA = 0.0067204301 TON».
    Uno entre `valor`, HALF_UP a diez decimales: así se guarda la escrita al revés."""
    with localcontext(prec=_PRECISION):
        return a_diez_decimales(UNO / Decimal(valor))


def convertir_lo_escrito(
    cantidad: Decimal,
    de: Unidad,
    a: Unidad,
    *,
    decimales: int,
    tope_de: Decimal | None = None,
    tope_a: Decimal | None = None,
) -> Decimal:
    """Lo escrito en una captura en `de`, al cambiarla de unidad: la misma cantidad en `a`
    (`Cantidad.convertida_a`), HALF_UP a los `decimales` del campo. Si no pasaba del máx de la
    captura en `de` (`tope_de`), tampoco pasa del de `a` (`tope_a`): un renglón en «Máx» sigue en
    el máx; lo que ya lo rebasaba se convierte tal cual. Sin máx (None o cero), sin tope."""
    convertida = (
        Cantidad(Decimal(cantidad), de)
        .convertida_a(a)
        .quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)
    )
    if _hay_max(tope_de) and _hay_max(tope_a) and Decimal(cantidad) <= Decimal(tope_de):
        return min(convertida, Decimal(tope_a))
    return convertida


def sale_de(
    escrita: Cantidad, origenes: Iterable[Cantidad], *, pasando_por: Iterable[Unidad]
) -> bool:
    """¿`escrita` es alguno de los `origenes` cambiado de unidad en una captura, una o más veces,
    por la de Opus y las de `pasando_por`? Cada cambio convierte la cifra que dejó el anterior
    (`Cantidad.convertida_a`, a los diez decimales del campo), así que el redondeo se acumula: 500
    KG pasados a TARIMA de 1,500 KG son 0.3333333333, y de ahí a BULTO de 50 KG, 9.999999999 y no
    10. Se siguen los mismos pasos en lugar de tolerar un margen: 9.999999998 BULTO no sale de
    ninguno. Hasta tantos cambios como unidades: con más se vuelve a una por la que ya se pasó."""
    medidas = {OPUS, *pasando_por}
    vistas: set[Cantidad] = set()
    ultimas = set(origenes)
    for _ in medidas:
        ultimas = {
            Cantidad(origen.convertida_a(unidad), unidad)
            for origen in ultimas
            for unidad in medidas
        } - vistas
        if escrita in ultimas:
            return True
        vistas |= ultimas
    return False


def convertir_el_precio(precio: Decimal, de: Unidad, a: Unidad, *, decimales: int) -> Decimal:
    """El precio escrito por una de `de`, al cambiar de unidad: el que vale lo mismo por una de
    `a` (`Unidad.costo_en`, pasando por la de Opus), HALF_UP a los `decimales` del campo. Un
    precio no tiene máx."""
    return de.costo_en(Decimal(precio), a).quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)


def _hay_max(tope: Decimal | None) -> bool:
    return tope is not None and Decimal(tope) > 0


def a_diez_decimales(valor: Decimal) -> Decimal:
    """`valor` HALF_UP a diez decimales, la precisión de las cantidades: la de lo que convierte
    este valor y la de una cantidad que se divide sin convertir de unidad."""
    return valor.quantize(_DIEZ_DECIMALES, ROUND_HALF_UP)


def repartir(cantidad: Decimal, pesos: Mapping[int, Decimal]) -> dict[int, Decimal]:
    """`cantidad` (mayor que cero) entre los de `pesos` con peso mayor que cero, en proporción a él
    y a diez decimales. Las partes suman exacto `cantidad`: la última, en el orden de `pesos`, se
    lleva el resto del redondeo. No están los que quedan en cero; sin ningún peso, vacío."""
    pesan = {quien: peso for quien, peso in pesos.items() if peso > 0}
    total, queda, partes = sum(pesan.values(), CERO), cantidad, {}
    for n, (quien, peso) in enumerate(pesan.items(), start=1):
        # Nunca más de lo que queda: a una última de peso ínfimo le tocaría una parte negativa.
        parte = queda if n == len(pesan) else a_diez_decimales(cantidad * peso / total)
        partes[quien] = min(parte, queda)
        queda -= partes[quien]
    return {quien: parte for quien, parte in partes.items() if parte}


def normalizado(nombre: str) -> str:
    """El nombre como lo compara el catálogo: sin mayúsculas, acentos, espacios ni puntos
    («pza.», «PZA» y «Pza» son «PZA»), como se comparan las unidades de Opus
    (`presupuesto.unidad_de_opus`)."""
    return unidad_de_opus.normalizada(nombre)


def mismo_nombre(uno: str, otro: str) -> bool:
    return normalizado(uno) == normalizado(otro)


def se_parecen(uno: str, otro: str) -> bool:
    """¿Se parecen dos nombres distintos (comparados como en el catálogo)? Si son iguales salvo
    una «S» o «ES» al final; si uno empieza con el otro y el más corto tiene 3 caracteres o más;
    o si el más largo tiene 4 o más y difieren en una sola letra (quitada, puesta o cambiada):
    «LTS» y «LTRS» se parecen; «PZA» y «PZE», con 3 los dos, no."""
    return _se_parecen(normalizado(uno), normalizado(otro))


def _se_parecen(uno: str, otro: str) -> bool:
    """`se_parecen`, con los dos nombres ya normalizados."""
    corto, largo = sorted((uno, otro), key=len)
    if corto == largo:
        return False
    if largo in (corto + "S", corto + "ES"):
        return True
    if len(corto) >= 3 and largo.startswith(corto):
        return True
    return len(largo) >= 4 and _una_letra(corto, largo)


def _una_letra(corto: str, largo: str) -> bool:
    """¿`largo` es `corto` con una letra cambiada o puesta? (`corto` no es más largo.)"""
    if len(largo) - len(corto) > 1:
        return False
    i = next((i for i, (a, b) in enumerate(zip(corto, largo, strict=False)) if a != b), len(corto))
    if len(corto) == len(largo):
        return corto[i + 1 :] == largo[i + 1 :]
    return corto[i:] == largo[i + 1 :]


def catalogo() -> list[str]:
    """Los nombres del catálogo de unidades, por nombre: los de su tabla y las unidades de Opus
    de los insumos (calculadas: cada publicación agrega las suyas), cada uno una sola vez. Uno
    que solo es unidad de Opus se nombra como en el primer insumo que la trae."""
    return list(por_normalizado().values())


def por_normalizado() -> dict[str, str]:
    """El catálogo (`catalogo`), en su orden, con cada nombre por su normalizado."""
    nombres = {n.normalizado: n.nombre for n in NombreDeUnidad.objects.all()}
    for nombre in _unidades_de_opus():
        nombres.setdefault(normalizado(nombre), nombre)
    return dict(sorted(nombres.items()))


@dataclass(frozen=True)
class EnElCatalogo:
    """Un nombre del catálogo visto desde un insumo: si es su unidad de Opus, o cuál de las
    unidades de compra que le aplican se llama así."""

    nombre: str
    de_opus: bool = False
    unidad: UnidadDeCompra | None = None


def buscar(texto: str, insumo: Insumo) -> list[EnElCatalogo]:
    """Los nombres del catálogo que contienen `texto` (comparados como en el catálogo), primero
    los que empiezan con él, hasta `EN_LA_BUSQUEDA` (con una letra no trae el catálogo entero), y
    si `insumo` ya tiene cada uno."""
    buscado = normalizado(texto)
    suyas = {normalizado(u.nombre): u for u in de(insumo)}
    de_opus = normalizado(insumo.unidad)
    encontrados = [n for n in catalogo() if buscado in normalizado(n)]
    encontrados.sort(key=lambda n: not normalizado(n).startswith(buscado))
    return [
        EnElCatalogo(n, normalizado(n) == de_opus, suyas.get(normalizado(n)))
        for n in encontrados[:EN_LA_BUSQUEDA]
    ]


def parecidos(nombre: str) -> list[str]:
    """Si `nombre` es nuevo en el catálogo, los nombres del catálogo que se le parecen
    (`se_parecen`), por nombre; si ya está, ninguno: es él."""
    return parecidos_entre(normalizado(nombre), por_normalizado())


def parecidos_entre(buscado: str, por_el_suyo: Mapping[str, str]) -> list[str]:
    """Los nombres de `por_el_suyo` ({normalizado: nombre}) que se parecen a `buscado`, ya
    normalizado, en su orden; ninguno si está entre ellos: es él. La regla de `parecidos`, para
    quien busca en otros nombres que el catálogo de hoy (los de una carga, con lo que ya trajo) o
    compara muchos contra los mismos: no normaliza ninguno."""
    if buscado in por_el_suyo:
        return []
    return [nombre for suyo, nombre in por_el_suyo.items() if _se_parecen(suyo, buscado)]


@dataclass(frozen=True)
class NombreDelCatalogo:
    """Un nombre del catálogo, como lo muestra su página: las claves en que es unidad de compra,
    si es la unidad de Opus de algún insumo y su fila de la tabla (None si solo es de Opus)."""

    nombre: str
    claves: tuple[str, ...] = ()
    de_opus: bool = False
    guardado: NombreDeUnidad | None = None

    @property
    def normalizado(self) -> str:
        return normalizado(self.nombre)

    @property
    def se_renombra(self) -> bool:
        return self.guardado is not None and not self.de_opus

    @property
    def se_borra(self) -> bool:
        return self.se_renombra and not self.claves

    @property
    def por_revisar(self) -> bool:
        """¿Lo revisa el administrador aquí? Uno de la tabla sin revisar ni unidad de compra: el
        de una unidad se revisa con ella."""
        return self.guardado is not None and not self.guardado.revisado and not self.claves


def nombres_del_catalogo() -> list[NombreDelCatalogo]:
    """Cada nombre del catálogo (`catalogo`), por nombre, con las claves en que es unidad de
    compra y si es la unidad de Opus de algún insumo."""
    guardados = {n.normalizado: n for n in NombreDeUnidad.objects.all()}
    de_opus = {normalizado(n) for n in _unidades_de_opus()}
    claves: dict[str, set[str]] = {}
    for llave, clave in UnidadDeCompra.objects.values_list("del_catalogo__normalizado", "clave"):
        claves.setdefault(llave, set()).add(clave)
    return [
        NombreDelCatalogo(
            nombre,
            tuple(sorted(claves.get(llave, ()))),
            llave in de_opus,
            guardados.get(llave),
        )
        for nombre in catalogo()
        for llave in [normalizado(nombre)]
    ]


@transaction.atomic
def agregar_nombre(quien, nombre: str, *, obra) -> NombreDeUnidad:
    """Agrega `nombre` a la tabla del catálogo, sin unidad de compra, con quién, cuándo y desde
    qué obra: tal como se escribió o, si es la unidad de Opus de algún insumo, como la escribe
    Opus y ya revisado. Los parecidos los revisa antes quien lo agrega (`parecidos`)."""
    nombre = _limpio(nombre)
    if NombreDeUnidad.objects.filter(normalizado=normalizado(nombre)).exists():
        raise UnidadRechazada(f"«{nombre}» ya está en el catálogo.")
    guardado = _en_el_catalogo(nombre)
    guardado.agregado_por, guardado.agregado_desde = quien, obra
    guardado.agregado_en = timezone.now()
    guardado.save(update_fields=["agregado_por", "agregado_desde", "agregado_en"])
    return guardado


@transaction.atomic
def renombrar(guardado: NombreDeUnidad, nuevo: str) -> None:
    """Le cambia el nombre a uno de la tabla del catálogo, y con él a sus unidades de compra en
    todas las obras; lo ya capturado conserva el nombre con que se capturó. Lo que otra app guarda
    con su nombre normalizado lo sigue (`registrar_al_renombrar`). No se renombra una unidad de
    Opus, ni se le pone el de otro nombre del catálogo."""
    nuevo = _limpio(nuevo)
    llave = normalizado(nuevo)
    _exigir_que_no_sea_de_opus(guardado, "se renombra")
    if llave != guardado.normalizado and any(normalizado(n) == llave for n in catalogo()):
        raise UnidadRechazada(f"«{nuevo}» ya está en el catálogo.")
    anterior = guardado.normalizado
    guardado.nombre, guardado.normalizado = nuevo, llave
    guardado.save(update_fields=["nombre", "normalizado"])
    if llave != anterior:
        for reaccion in _al_renombrar.values():
            reaccion(anterior, llave)


AlRenombrar = Callable[[str, str], None]

_al_renombrar: dict[str, AlRenombrar] = {}


def registrar_al_renombrar(nombre: str, reaccion: AlRenombrar) -> None:
    """Lo que otra app (de arriba: el almacén no la conoce) guarda con el nombre normalizado de una
    unidad del catálogo, y que `renombrar` lleva al nombre nuevo, dentro de su transacción:
    `reaccion(anterior, nuevo)`, los dos normalizados, solo si el normalizado cambia. Lo llama
    `compras` al arrancar, por el SKU recordado (#91)."""
    _al_renombrar[nombre] = reaccion


@transaction.atomic
def borrar(guardado: NombreDeUnidad) -> None:
    """Borra de la tabla del catálogo un nombre que nadie usa: ni es unidad de compra de alguna
    clave ni unidad de Opus de algún insumo."""
    _exigir_que_no_sea_de_opus(guardado, "se borra")
    claves = sorted(set(guardado.unidades_de_compra.values_list("clave", flat=True)))
    if claves:
        raise UnidadRechazada(f"«{guardado}» se usa en {', '.join(claves)}: no se borra.")
    guardado.delete()


@transaction.atomic
def definir(
    quien, insumo: Insumo, nombre: str, factor: Decimal, *, desde: Obra | None = None
) -> UnidadDeCompra:
    """Da de alta la unidad `nombre` para la clave y la unidad de Opus de `insumo`, desde su obra
    (o `desde` otra de su almacén, la de quien ve ahí la clave con ese insumo): la ven todas las
    obras cuyo insumo tiene esa clave y esa unidad de Opus. Si la clave ya la tiene, `YaExiste`
    (con la unidad)."""
    obra = desde or insumo.obra
    nombre = _para_dar_de_alta(insumo, nombre, factor)
    del_catalogo = _en_el_catalogo(nombre)
    existente = (
        UnidadDeCompra.objects.filter(del_catalogo=del_catalogo, **_de_la_clave(insumo))
        .select_related("del_catalogo")
        .first()
    )
    if existente is not None:
        raise YaExiste(existente, insumo)
    unidad = UnidadDeCompra.objects.create(
        del_catalogo=del_catalogo,
        clave=insumo.clave,
        unidad_de_opus=insumo.unidad,
        unidad_de_opus_normalizada=normalizado(insumo.unidad),
        factor=factor,
        obra=obra,
        dada_de_alta_por=quien,
    )
    _registrar(quien, unidad, obra, f"Dio de alta {unidad}.")
    return unidad


@transaction.atomic
def definir_varias(quien, altas: Iterable[tuple[Insumo, str, Decimal]]) -> list[UnidadDeCompra]:
    """`definir` para las unidades de una carga, cada una (insumo, nombre, factor), en su orden.
    Queda lo que dejaría llamarla con cada una: el nombre que no está en la tabla del catálogo
    entra como lo escribió la primera que lo trae (o como lo escribe Opus, ya revisado), y cada
    unidad, desde la obra de su insumo y con su renglón del historial. Las devuelve en ese orden.
    Todas o ninguna: se lanza el primer rechazo, en su orden (`UnidadRechazada`; `YaExiste` si
    la clave ya tiene la unidad o la carga la trae dos veces).

    A la base se le pide lo mismo sean las que sean, salvo una tanda más de altas por cada
    `_POR_TANDA`: cada nombre del catálogo se resuelve una sola vez, y las unidades y su historial
    se guardan juntos. No toma candados (ADR 0010). Si otra persona agrega al catálogo uno de
    esos nombres al mismo tiempo, el alta lo salta y se usa el suyo."""
    altas = list(altas)
    if not altas:
        return []
    llaves = [normalizado(nombre or "") for _, nombre, _ in altas]
    guardados = {
        n.normalizado: n for n in NombreDeUnidad.objects.filter(normalizado__in=set(llaves))
    }
    de_opus = _de_opus_por_normalizado() if set(llaves) - set(guardados) else {}
    ya_tienen = _de_las_claves({insumo.clave for insumo, _, _ in altas}, guardados.values())
    por_agregar: dict[str, NombreDeUnidad] = {}
    nuevas: dict[tuple[str, str, str], UnidadDeCompra] = {}
    for (insumo, nombre, factor), llave in zip(altas, llaves, strict=True):
        nombre = _para_dar_de_alta(insumo, nombre, factor)
        if llave not in guardados and llave not in por_agregar:
            por_agregar[llave] = NombreDeUnidad(
                nombre=de_opus.get(llave) or nombre, normalizado=llave, revisado=llave in de_opus
            )
        unidad = UnidadDeCompra(
            del_catalogo=guardados.get(llave) or por_agregar[llave],
            factor=factor,
            obra_id=insumo.obra_id,
            dada_de_alta_por=quien,
            unidad_de_opus=insumo.unidad,
            **_de_la_clave(insumo),
        )
        suya = (unidad.clave, unidad.unidad_de_opus_normalizada, llave)
        existente = ya_tienen.get(suya) or nuevas.get(suya)
        if existente is not None:
            raise YaExiste(existente, insumo)
        nuevas[suya] = unidad
    if por_agregar:
        NombreDeUnidad.objects.bulk_create(
            por_agregar.values(), batch_size=_POR_TANDA, ignore_conflicts=True
        )
        # Releídos: el alta que la base saltó es de un nombre que otra persona agregó a la vez.
        agregados = NombreDeUnidad.objects.filter(normalizado__in=list(por_agregar))
        guardados |= {n.normalizado: n for n in agregados}
        for (_, _, llave), unidad in nuevas.items():
            unidad.del_catalogo = guardados[llave]
    dadas = UnidadDeCompra.objects.bulk_create(nuevas.values(), batch_size=_POR_TANDA)
    CambioDeUnidadDeCompra.objects.bulk_create(
        (
            CambioDeUnidadDeCompra(
                unidad=unidad,
                factor=unidad.factor,
                descripcion=f"Dio de alta {unidad}.",
                quien=quien,
                obra_id=unidad.obra_id,
            )
            for unidad in dadas
        ),
        batch_size=_POR_TANDA,
    )
    return dadas


# Las altas que van en cada consulta al guardarlas juntas.
_POR_TANDA = 1000


def _para_dar_de_alta(insumo: Insumo, nombre: str, factor) -> str:
    """El nombre, limpio, de una unidad que se puede dar de alta para `insumo` con ese factor;
    `UnidadRechazada` si no tiene nombre, el factor no es mayor que cero o es su unidad de
    Opus."""
    nombre = _limpio(nombre)
    _validar_factor(factor)
    if mismo_nombre(nombre, insumo.unidad):
        raise UnidadRechazada(f"«{nombre}» es la unidad de Opus de «{insumo}».")
    return nombre


def _de_las_claves(claves, nombres) -> dict[tuple[str, str, str], UnidadDeCompra]:
    """Las unidades de compra de esas claves con alguno de esos nombres del catálogo, por (clave,
    unidad de Opus normalizada, nombre normalizado)."""
    nombres = list(nombres)
    if not nombres:
        return {}
    suyas = UnidadDeCompra.objects.filter(
        clave__in=claves, del_catalogo__in=nombres
    ).select_related("del_catalogo")
    return {(u.clave, u.unidad_de_opus_normalizada, u.del_catalogo.normalizado): u for u in suyas}


@transaction.atomic
def cambiar_factor(
    quien,
    unidad: UnidadDeCompra,
    factor: Decimal,
    *,
    obra,
    enlace: str = "",
    abre: Abre | None = None,
) -> None:
    """Corrige directo, sin propuesta (el administrador), el factor de la unidad en todas las obras
    que la comparten, desde `obra`. La corrección pendiente, si la hay, queda reemplazada: se le
    avisa a quien la propuso, con `enlace` si lo abre (`abre`)."""
    avisos.exigir_la_pregunta(enlace, abre)
    _validar_factor(factor)
    unidad = _bloquear(unidad.pk)
    anterior = unidad.factor
    if factor == anterior:
        return
    unidad.factor = factor
    unidad.save(update_fields=["factor"])
    reemplazada = (
        CorreccionDeFactor.objects.select_for_update(of=("self",))
        .select_related("propuesta_por", "obra")
        .filter(unidad=unidad, estado=EstadoDeCorreccion.PENDIENTE)
        .first()
    )
    cambio = _de_a(unidad, anterior, factor)
    if reemplazada is None:
        _registrar(quien, unidad, obra, f"Cambió {cambio}.")
        return
    _resolver(quien, reemplazada, EstadoDeCorreccion.REEMPLAZADA)
    _registrar(
        quien,
        unidad,
        obra,
        f"Cambió {cambio}, en lugar de la corrección que propuso {reemplazada.propuesta_por}.",
    )
    _avisar(
        quien,
        reemplazada,
        f"reemplazó tu {_la_correccion(unidad, anterior, reemplazada.factor)}. Lo corrigió "
        f"directo a {exacta(factor)} {unidad.unidad_de_opus}.",
        enlace,
        abre,
    )


@transaction.atomic
def proponer(
    quien, unidad: UnidadDeCompra, factor: Decimal, motivo: str, *, obra
) -> CorreccionDeFactor:
    """Propone, desde `obra`, otro factor para la unidad, con su motivo. Mientras no se autorice
    vale el actual; la propuesta reemplaza a la que estaba pendiente."""
    _validar_factor(factor)
    motivo = _motivo(motivo)
    unidad = _bloquear(unidad.pk)
    if factor == unidad.factor:
        raise UnidadRechazada(f"{unidad}: propón un factor distinto del actual.")
    CorreccionDeFactor.objects.filter(unidad=unidad, estado=EstadoDeCorreccion.PENDIENTE).update(
        estado=EstadoDeCorreccion.REEMPLAZADA, resuelta_por=quien, resuelta_en=timezone.now()
    )
    correccion = CorreccionDeFactor.objects.create(
        unidad=unidad, factor=factor, motivo=motivo, propuesta_por=quien, obra=obra
    )
    _registrar(
        quien, unidad, obra, f"Propuso cambiar {_de_a(unidad, unidad.factor, factor)}: {motivo}"
    )
    return correccion


@transaction.atomic
def autorizar(
    quien, correccion: CorreccionDeFactor, *, obra, enlace: str = "", abre: Abre | None = None
) -> None:
    """El administrador, desde `obra`, autoriza la corrección: el factor propuesto vale en todas
    las obras para lo que se capture después. Avisa a quien la propuso, con `enlace` si lo abre
    (`abre`)."""
    avisos.exigir_la_pregunta(enlace, abre)
    correccion = _por_resolver(correccion)
    unidad = correccion.unidad
    anterior = unidad.factor
    unidad.factor = correccion.factor
    unidad.save(update_fields=["factor"])
    _resolver(quien, correccion, EstadoDeCorreccion.AUTORIZADA)
    cambio = _de_a(unidad, anterior, correccion.factor)
    _registrar(
        quien, unidad, obra, f"Autorizó cambiar {cambio}, que propuso {correccion.propuesta_por}."
    )
    _avisar(
        quien,
        correccion,
        f"autorizó tu {_la_correccion(unidad, anterior, correccion.factor)}.",
        enlace,
        abre,
    )


@transaction.atomic
def rechazar(
    quien,
    correccion: CorreccionDeFactor,
    motivo: str,
    *,
    obra,
    enlace: str = "",
    abre: Abre | None = None,
) -> None:
    """El administrador, desde `obra`, rechaza la corrección con su motivo: el factor no cambia.
    Avisa a quien la propuso, con `enlace` si lo abre (`abre`)."""
    avisos.exigir_la_pregunta(enlace, abre)
    motivo = _motivo(motivo)
    correccion = _por_resolver(correccion)
    unidad = correccion.unidad
    _resolver(quien, correccion, EstadoDeCorreccion.RECHAZADA, motivo)
    cambio = _de_a(unidad, unidad.factor, correccion.factor)
    _registrar(
        quien,
        unidad,
        obra,
        f"Rechazó cambiar {cambio}, que propuso {correccion.propuesta_por}: {motivo}",
    )
    _avisar(
        quien,
        correccion,
        f"rechazó tu {_la_correccion(unidad, unidad.factor, correccion.factor)}. {motivo}",
        enlace,
        abre,
    )


@transaction.atomic
def revisar(quien, unidad: UnidadDeCompra, *, obra) -> None:
    """El administrador, desde `obra`, marca revisada la unidad, y con ella su nombre del
    catálogo si era nuevo: sale de sus pendientes. Es un control posterior: la unidad se usa
    desde que se dio de alta."""
    if not UnidadDeCompra.objects.filter(pk=unidad.pk, revisada=False).update(revisada=True):
        return
    unidad = UnidadDeCompra.objects.select_related("del_catalogo").get(pk=unidad.pk)
    NombreDeUnidad.objects.filter(pk=unidad.del_catalogo_id).update(revisado=True)
    _registrar(quien, unidad, obra, f"Revisó {unidad}.")


def revisar_nombre(guardado: NombreDeUnidad) -> None:
    """El administrador marca revisado un nombre del catálogo agregado a mano: sale de sus
    pendientes. El de una unidad de compra se revisa con ella (`revisar`)."""
    NombreDeUnidad.objects.filter(pk=guardado.pk).update(revisado=True)


def pendiente(unidad: UnidadDeCompra) -> CorreccionDeFactor | None:
    """La corrección de factor de la unidad que espera al administrador, si la hay."""
    return pendientes([unidad]).get(unidad.pk)


def pendientes(unidades) -> dict[int, CorreccionDeFactor]:
    """{pk de la unidad: su corrección pendiente}; sin las que no tienen."""
    return {
        c.unidad_id: c
        for c in CorreccionDeFactor.objects.filter(
            unidad__in=unidades, estado=EstadoDeCorreccion.PENDIENTE
        ).select_related("propuesta_por", "obra")
    }


def aplica(unidad: UnidadDeCompra, insumo: Insumo) -> bool:
    """¿Se usa `unidad` con `insumo`? Si coinciden su clave y su unidad de Opus normalizada."""
    de_opus = normalizado(insumo.unidad)
    return unidad.clave == insumo.clave and unidad.unidad_de_opus_normalizada == de_opus


def al_reabrir(unidad: UnidadDeCompra | None, insumo: Insumo, capturado=None) -> Unidad:
    """En qué queda lo capturado al guardarlo en `unidad` (None: la de Opus): la de Opus, una que le
    aplica a `insumo`, con su nombre y su factor de hoy, o, por su pk, la que ya tenía `capturado`
    (un renglón o una compra, con `unidad_de_compra_id` y `su_unidad`; None si es nuevo), aunque
    haya dejado de aplicar, con el nombre y el factor guardados en él (ADR 0019). `NoLeAplica` si
    no es ninguna."""
    if unidad is None:
        return OPUS
    if capturado is not None and unidad.pk == capturado.unidad_de_compra_id:
        return capturado.su_unidad
    if not aplica(unidad, insumo):
        raise NoLeAplica
    return Unidad.de(unidad)


def no_es_la_de_hoy(capturada: Unidad, unidad: UnidadDeCompra | None, insumo: Insumo) -> bool:
    """¿Lo capturado en `capturada` (el nombre y el factor que guarda) con la unidad de compra
    `unidad` va en ella con otro nombre o factor que los de hoy (`Unidad.es_la_misma`): se capturó
    antes de que el catálogo los cambiara? Elegirla de nuevo lo pasa a la de hoy. Nunca en la de
    Opus (None) ni en una que ya no le aplica a `insumo`: conserva los suyos (ADR 0019)."""
    if unidad is None or not aplica(unidad, insumo):
        return False
    return not capturada.es_la_misma(Unidad.de(unidad))


def obras_que_comparten(insumo: Insumo) -> QuerySet[Obra]:
    """Las obras con un insumo de la clave y la unidad de Opus de `insumo` (también la suya):
    las que comparten sus unidades de compra."""
    de_opus = normalizado(insumo.unidad)
    suyas = Insumo.objects.filter(clave=insumo.clave).values_list("obra_id", "unidad")
    return Obra.objects.filter(pk__in=[obra for obra, u in suyas if normalizado(u) == de_opus])


def de(insumo: Insumo) -> list[UnidadDeCompra]:
    """Las que aplican a `insumo`, por nombre."""
    return por_insumo([insumo]).get(insumo.pk, [])


def por_insumo(insumos) -> dict[int, list[UnidadDeCompra]]:
    """{pk del insumo: las que le aplican, por nombre}; sin los que no tienen ninguna."""
    llaves: dict[tuple[str, str], list[int]] = {}
    for insumo in insumos:
        llaves.setdefault((insumo.clave, normalizado(insumo.unidad)), []).append(insumo.pk)
    agrupadas: dict[int, list[UnidadDeCompra]] = {}
    suyas = (
        UnidadDeCompra.objects.filter(clave__in={clave for clave, _ in llaves})
        .select_related("del_catalogo")
        .order_by("del_catalogo__nombre", "pk")
    )
    for unidad in suyas:
        for pk in llaves.get((unidad.clave, unidad.unidad_de_opus_normalizada), []):
            agrupadas.setdefault(pk, []).append(unidad)
    return agrupadas


def anotar(insumo: Insumo, tipo: TipoDeDocumento, unidad: UnidadDeCompra | None) -> None:
    """Anota que una captura de `tipo` usó `unidad` (None: la de Opus) con `insumo`: la
    siguiente de ese tipo, en su obra, arranca en ella. Lo llama cada captura al guardar. La que
    ya no le aplica (lo capturado que la conserva al reabrirlo) no se anota: no se ofrece para
    nada nuevo, y la siguiente sigue arrancando en la última que sí."""
    anotar_varias(tipo, [(insumo, unidad)])


def anotar_varias(
    tipo: TipoDeDocumento, usos: Iterable[tuple[Insumo, UnidadDeCompra | None]]
) -> None:
    """`anotar` para varias capturas de `tipo` que se guardan juntas, en su orden: de cada insumo
    queda la última, y a la base se le piden todas de una vez."""
    ultimas = {
        insumo.pk: UnidadPorOmision(insumo=insumo, tipo=tipo, unidad=unidad)
        for insumo, unidad in usos
        if unidad is None or aplica(unidad, insumo)
    }
    UnidadPorOmision.objects.bulk_create(
        list(ultimas.values()),
        batch_size=1000,
        update_conflicts=True,
        unique_fields=["insumo", "tipo"],
        update_fields=["unidad", "anotada_en"],
    )


def por_omision(insumos, tipo: TipoDeDocumento) -> dict[int, UnidadDeCompra]:
    """{pk del insumo: la última unidad con que se capturó en `tipo`}, sin los que arrancan en
    la de Opus: nunca se capturaron, la última fue en ella o la unidad ya no les aplica."""
    return _ultimas(insumos, [tipo])


def por_omision_del_almacen(insumos) -> dict[int, UnidadDeCompra]:
    """Como `por_omision`, con la última con que se movió cada insumo en el almacén, entre
    todos los tipos del almacén (`DEL_ALMACEN`)."""
    return _ultimas(insumos, DEL_ALMACEN)


def arranca_en(
    insumo: Insumo,
    *,
    por_omision: dict[int, UnidadDeCompra],
    eligio: bool = False,
    elegida: UnidadDeCompra | None = None,
) -> UnidadDeCompra | None:
    """La unidad en que arranca el selector de una captura de `insumo` (None: la de Opus). Si
    ya se eligió una (`eligio`: la que pide la consulta), esa (`elegida`; None: la de Opus)
    mientras le aplique; si no, la por omisión de su tipo (`por_omision`, de `por_omision` o
    `por_omision_del_almacen`); sin ella, la de Opus. Lo que reabre algo ya capturado arranca en
    lo capturado, aunque haya dejado de aplicar: no pasa por aquí."""
    if eligio and (elegida is None or aplica(elegida, insumo)):
        return elegida
    return por_omision.get(insumo.pk)


def _ultimas(insumos, tipos) -> dict[int, UnidadDeCompra]:
    por_pk = {insumo.pk: insumo for insumo in insumos}
    anotadas = (
        UnidadPorOmision.objects.filter(insumo__in=por_pk, tipo__in=tipos)
        .select_related("unidad__del_catalogo")
        .order_by("-anotada_en", "-pk")
    )
    ultimas: dict[int, UnidadDeCompra | None] = {}
    for anotada in anotadas:
        ultimas.setdefault(anotada.insumo_id, anotada.unidad)
    return {
        pk: unidad
        for pk, unidad in ultimas.items()
        if unidad is not None and aplica(unidad, por_pk[pk])
    }


def dejan_de_aplicar(cambios: dict[Insumo, str]) -> dict[int, list[UnidadDeCompra]]:
    """{pk del insumo: las que le aplican y dejarían de aplicarle con la unidad de Opus que le
    da `cambios`, por nombre}; sin los que no pierden ninguna. Lo ya capturado en ellas conserva
    su unidad y su factor."""
    hoy = por_insumo(cambios)
    perdidas: dict[int, list[UnidadDeCompra]] = {}
    for insumo, unidad_nueva in cambios.items():
        con_la_nueva = Insumo(clave=insumo.clave, unidad=unidad_nueva)
        if suyas := [u for u in hoy.get(insumo.pk, []) if not aplica(u, con_la_nueva)]:
            perdidas[insumo.pk] = suyas
    return perdidas


def _de_la_clave(insumo: Insumo) -> dict:
    return {"clave": insumo.clave, "unidad_de_opus_normalizada": normalizado(insumo.unidad)}


def _en_el_catalogo(nombre: str) -> NombreDeUnidad:
    """El nombre del catálogo que es `nombre`; si no está, lo agrega: tal como se escribió, o, si
    es la unidad de Opus de algún insumo, como la escribe Opus y ya revisado."""
    llave = normalizado(nombre)
    existente = NombreDeUnidad.objects.filter(normalizado=llave).first()
    if existente is not None:
        return existente
    de_opus = next((n for n in _unidades_de_opus() if normalizado(n) == llave), None)
    return NombreDeUnidad.objects.create(
        nombre=de_opus or nombre, normalizado=llave, revisado=de_opus is not None
    )


def _de_opus_por_normalizado() -> dict[str, str]:
    """Cómo escribe Opus cada unidad suya, por su normalizado: la del primer insumo que la trae."""
    escritas: dict[str, str] = {}
    for nombre in _unidades_de_opus():
        escritas.setdefault(normalizado(nombre), nombre)
    return escritas


def _unidades_de_opus() -> list[str]:
    """Cómo escriben los insumos su unidad de Opus, cada forma una vez, por el primer insumo que
    la trae."""
    return list(
        Insumo.objects.values("unidad")
        .annotate(primero=Min("pk"))
        .order_by("primero")
        .values_list("unidad", flat=True)
    )


def _exigir_que_no_sea_de_opus(guardado: NombreDeUnidad, accion: str) -> None:
    if any(normalizado(n) == guardado.normalizado for n in _unidades_de_opus()):
        raise UnidadRechazada(f"«{guardado}» es la unidad de Opus de algún insumo: no {accion}.")


def _limpio(nombre: str) -> str:
    """El nombre sin espacios de más; `UnidadRechazada` si no queda nada que comparar."""
    nombre = " ".join((nombre or "").split())
    if not normalizado(nombre):
        raise UnidadRechazada("Escribe el nombre de la unidad.")
    return nombre


def _validar_factor(factor) -> None:
    if factor is None or factor <= 0:
        raise UnidadRechazada("El factor debe ser mayor que cero.")


def _motivo(motivo: str) -> str:
    motivo = (motivo or "").strip()
    if not motivo:
        raise UnidadRechazada("Escribe el motivo.")
    return motivo


def _de_a(unidad: UnidadDeCompra, anterior: Decimal, nuevo: Decimal) -> str:
    """«1 kilo de 0.02 a 0.025 bulto»."""
    return f"1 {unidad.nombre} de {exacta(anterior)} a {exacta(nuevo)} {unidad.unidad_de_opus}"


def _bloquear(pk: int) -> UnidadDeCompra:
    """La unidad, leída de nuevo con candado. Quien cambia su factor o sus correcciones la
    bloquea antes que a cualquier corrección (ADR 0010: siempre la unidad y luego la corrección),
    así que proponer, autorizar, rechazar y corregir directo se esperan sin deadlock."""
    return (
        UnidadDeCompra.objects.select_for_update(of=("self",))
        .select_related("del_catalogo")
        .get(pk=pk)
    )


def _por_resolver(correccion: CorreccionDeFactor) -> CorreccionDeFactor:
    """La corrección, con candado (después del de su unidad, `_bloquear`) y su unidad, si sigue
    pendiente."""
    unidad = _bloquear(correccion.unidad_id)
    correccion = (
        CorreccionDeFactor.objects.select_for_update(of=("self",))
        .select_related("propuesta_por", "obra")
        .get(pk=correccion.pk)
    )
    if correccion.estado != EstadoDeCorreccion.PENDIENTE:
        raise UnidadRechazada(f"Esa corrección ya está {correccion.get_estado_display().lower()}.")
    correccion.unidad = unidad
    return correccion


def _resolver(quien, correccion: CorreccionDeFactor, estado, motivo: str = "") -> None:
    correccion.estado = estado
    correccion.resuelta_por = quien
    correccion.resuelta_en = timezone.now()
    correccion.motivo_de_rechazo = motivo
    correccion.save(update_fields=["estado", "resuelta_por", "resuelta_en", "motivo_de_rechazo"])


def _la_correccion(unidad: UnidadDeCompra, anterior: Decimal, nuevo: Decimal) -> str:
    """«corrección de 1 kilo: de 0.02 a 0.025 bulto», para el aviso."""
    return (
        f"corrección de 1 {unidad.nombre}: de {exacta(anterior)} a {exacta(nuevo)} "
        f"{unidad.unidad_de_opus}"
    )


def _avisar(
    quien, correccion: CorreccionDeFactor, resultado: str, enlace: str, abre: Abre | None
) -> None:
    """El resultado, a quien propuso la corrección, en la obra desde la que la propuso."""
    avisos.avisar(
        correccion.obra,
        f"{quien} {resultado}",
        a=[correccion.propuesta_por],
        de=quien,
        enlace=enlace,
        abre=abre,
    )


def _registrar(quien, unidad: UnidadDeCompra, obra, descripcion: str) -> None:
    CambioDeUnidadDeCompra.objects.create(
        unidad=unidad, factor=unidad.factor, descripcion=descripcion, quien=quien, obra=obra
    )
