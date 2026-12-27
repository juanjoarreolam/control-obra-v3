"""Las reglas de la captura de avance, en un solo lugar (ADR 0001, 0011 y 0031): el % que se captura
y qué partida de control se captura hoy en qué lote. Las aplican la captura (`capturas`), la hoja
(`hoja`), el saldo inicial (`saldo_inicial`) y sus pantallas; cada uno dice el porqué con sus
palabras.

    ATAJOS                      -> (0, 25, 50, 75, 100): los que ofrece la captura a un toque
    POR_PORCENTAJE              -> el porqué, cuando el avance no es un % entero de 0 a 100
    es_porcentaje(valor) -> bool
    porcentaje_escrito(texto) -> int       # PorcentajeInvalido si no es uno
    porcentaje_elegido(eleccion, otro) -> int | None
                                -> el de un atajo o, con `OTRA` o sin elegir, el escrito; None
                                   sin ninguno
    cantidad_escrita(texto) -> Decimal      # CantidadInvalida si no es una
    porcentaje_de(cantidad, total) -> int
                                -> el % de la cantidad acumulada hecha contra el total de su
                                   medida: 100 solo si lo completa; si no, truncado
    Cantidad(hecha)             -> un avance escrito en cantidad, que la captura convierte con la
                                   medida que pone el servidor (`vigente.medidas`)
    valor_elegido(eleccion, otro, cantidad) -> int | Cantidad | None
                                -> el de un formulario con atajos, «Otra» y, si la partida tiene
                                   medida, el campo de la cantidad; None sin ninguno
    valor_escrito(porcentaje, cantidad) -> int | Cantidad | None
                                -> el de un renglón de la hoja: lo escrito en «Hoy», en % o en
                                   cantidad; None si va vacío (sin cambio)
    Instantanea(cantidad, total, unidad)
                                -> con qué se capturó en cantidad: la de una captura
    llevaba(paso, medida, instantanea) -> Llevaba
                                -> lo que llevaba una partida, como lo dice la hoja: su % y, con
                                   medida, la cantidad de su última captura o la derivada
    cantidad_al(paso, total) -> Decimal
                                -> la cantidad que lleva al paso contra el total de su medida
    por_que_no(obra, pares, pendientes=None)
                                -> {(partida, pk del lote): NoSeCaptura | None}
    motivo_en_un_lote_ajeno(partida)
                                -> EN_OTRO_LOTE o FUERA_DE_LOS_LOTES: de una vigente, en un
                                   lote que no es el suyo de hoy
    donde_esta_hoy(motivo, partida)
                                -> «ahora en {su lote}», «ahora fuera de los lotes» o None

El avance es un % entero de 0 a 100, no solo un paso: los atajos son los pasos (`Paso`), que la
actividad programada del programa sigue usando. Lo escrito en un campo se lee con la regla común
de la app (`almacen.cifras.sin_coma_de_miles`); las pantallas no lo convierten por su cuenta.

Una partida se captura en un lote (None sin lotes) si es de la obra y está vigente, si el lote
es vigente y es el de hoy de la partida (si una versión la movió, lo nuevo va al de hoy) y si no
está pendiente para control de obra (`vigente.pendientes`). Las demás conservan su avance, que se
ve y no cambia. De la vigente que no es del lote, las reglas distinguen la que hoy es de otro lote
(`partida.lote`) de la que una versión dejó fuera de los lotes: es el único lugar donde se decide.
"""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from enum import Enum

from almacen.cifras import sin_coma_de_miles
from avance.models import Paso
from presupuesto import ficha_del_lote, unidad_de_opus, vigente
from presupuesto.vigente import Cargo, Medida

ATAJOS = tuple(Paso.values)
POR_PORCENTAJE = "El avance es un % entero de 0 a 100."
OTRA = "otra"  # la opción de un formulario que trae el % escrito en su campo, no un atajo
# Los de una cantidad de la versión (`RenglonDeVersion.cantidad`, decimal(24,6)), que son los de
# la instantánea de la medida de una captura.
DECIMALES_DE_LA_CANTIDAD = 6
_CIFRAS_ENTERAS_DE_LA_CANTIDAD = 18


class ValorInvalido(ValueError):
    """Lo escrito o elegido no es un avance: ni un % (`PorcentajeInvalido`) ni una cantidad
    (`CantidadInvalida`). El mensaje dice por qué, para quien lo escribió."""


class PorcentajeInvalido(ValorInvalido):
    """Lo escrito no es un % entero de 0 a 100; el mensaje es `POR_PORCENTAJE`."""

    def __init__(self):
        super().__init__(POR_PORCENTAJE)


class CantidadInvalida(ValorInvalido):
    """Lo escrito no es una cantidad acumulada hecha: no se lee como cifra, es negativa, no cabe o
    trae más decimales de los que se guardan."""


def es_porcentaje(valor) -> bool:
    """¿Es un % de avance? Un entero de 0 a 100 (no un texto ni un número con decimales)."""
    return isinstance(valor, int) and not isinstance(valor, bool) and _de_0_a_100(valor)


def _de_0_a_100(numero) -> bool:
    """El rango de un % de avance: lo preguntan el % ya leído y el escrito, antes de convertirlo."""
    return 0 <= numero <= 100


def porcentaje_escrito(texto) -> int:
    """El % escrito en un campo («40»), leído con la regla común de la app; `PorcentajeInvalido`
    si no es un entero de 0 a 100 (vacío, texto, negativo, más de 100 o con decimales)."""
    try:
        leido = Decimal(sin_coma_de_miles(str(texto)))
    except InvalidOperation:
        raise PorcentajeInvalido() from None
    if not leido.is_finite() or leido != leido.to_integral_value():
        raise PorcentajeInvalido()
    if not _de_0_a_100(leido):  # antes de `int`: «1e1000000» sería un entero de un millón de cifras
        raise PorcentajeInvalido()
    return int(leido)


def porcentaje_elegido(eleccion, otro="") -> int | None:
    """El % de un formulario con atajos y «Otra»: el del atajo elegido o, si se eligió `OTRA`, el
    escrito en su campo (`otro`). Sin elegir nada, lo escrito en «Otra» cuenta (sin JavaScript,
    escribir ahí no la marca). None si no trae ninguno; `PorcentajeInvalido` si no es un % entero
    de 0 a 100."""
    eleccion, otro = (eleccion or "").strip(), (otro or "").strip()
    if not eleccion and not otro:
        return None
    return porcentaje_escrito(otro if eleccion in ("", OTRA) else eleccion)


@dataclass(frozen=True)
class Cantidad:
    """Un avance escrito en la cantidad acumulada hecha (`cantidad_escrita`), no en %: la captura
    la convierte a % (`porcentaje_de`) contra la medida del avance de la partida en el lote, que
    lee el servidor y no manda el formulario."""

    hecha: Decimal


def valor_elegido(eleccion, otro="", cantidad="") -> "int | Cantidad | None":
    """El valor de un formulario de captura: la cantidad escrita en su campo (`Cantidad`) o el %
    de los atajos y «Otra» (`porcentaje_elegido`). None si no trae ninguno. `ValorInvalido` si
    lo escrito no se lee (`CantidadInvalida`, `PorcentajeInvalido`) o si trae una cantidad y
    un % a la vez: no se adivina cuál manda."""
    if not str(cantidad or "").strip():
        return porcentaje_elegido(eleccion, otro)
    if (eleccion or "").strip() or (otro or "").strip():
        raise ValorInvalido("Escribe la cantidad o elige el %, no los dos.")
    return Cantidad(cantidad_escrita(cantidad))


def valor_escrito(porcentaje="", cantidad="") -> "int | Cantidad | None":
    """El valor de un renglón de la hoja de avance: lo escrito en «Hoy», en cantidad (`Cantidad`,
    contra la medida que pone el servidor) o en % (`porcentaje_escrito`). None si los dos van
    vacíos o con solo espacios: sin cambio. `ValorInvalido` si lo escrito no se lee o si trae
    los dos a la vez."""
    porcentaje, cantidad = str(porcentaje or "").strip(), str(cantidad or "").strip()
    if porcentaje and cantidad:
        raise ValorInvalido("Escribe la cantidad o el %, no los dos.")
    if cantidad:
        return Cantidad(cantidad_escrita(cantidad))
    if porcentaje:
        return porcentaje_escrito(porcentaje)
    return None


def cantidad_escrita(texto) -> Decimal:
    """La cantidad acumulada hecha escrita en un campo («1,234.5»), leída con la regla común de la
    app (`almacen.cifras.sin_coma_de_miles`): «1,5» no es una cifra. `CantidadInvalida`, con su
    porqué, si no se lee como cifra (vacío, texto, «Infinity»), si es negativa, si no cabe o si
    trae más de `DECIMALES_DE_LA_CANTIDAD` decimales. El cero sí es una cantidad."""
    escrito = str(texto or "").strip()
    try:
        leida = Decimal(sin_coma_de_miles(escrito))
    except InvalidOperation:
        leida = None
    if leida is None or not leida.is_finite():
        raise CantidadInvalida(
            f"«{escrito}» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."
        )
    if leida < 0:
        raise CantidadInvalida("La cantidad hecha no puede ser negativa.")
    if leida.adjusted() >= _CIFRAS_ENTERAS_DE_LA_CANTIDAD:
        raise CantidadInvalida(
            f"La cantidad no cabe: lleva a lo más {_CIFRAS_ENTERAS_DE_LA_CANTIDAD} cifras enteras."
        )
    if leida != leida.quantize(Decimal(1).scaleb(-DECIMALES_DE_LA_CANTIDAD)):
        raise CantidadInvalida(f"La cantidad lleva a lo más {DECIMALES_DE_LA_CANTIDAD} decimales.")
    return leida


def porcentaje_de(cantidad: Decimal, total: Decimal) -> int:
    """El % de avance de la cantidad acumulada hecha contra el total de la medida de la partida
    (ADR 0031): 100 si la cantidad llega al total o lo pasa; si no, cantidad × 100 ÷ total
    truncado, que da a lo más 99 (99.9 de 100 es 99). Con decimales exactos, sin punto flotante:
    0.29 de 1 es 29, no 28. El único lugar de la app que convierte una cantidad a % (lo vigila
    `tests/test_una_sola_conversion_a_porcentaje.py`). El total es mayor que cero."""
    if cantidad >= total:
        return 100
    return int((cantidad * 100) // total)


def cantidad_al(paso: int, total: Decimal) -> Decimal:
    """La cantidad que lleva una partida al `paso` contra el total de su medida: paso × total ÷
    100, con los decimales que se guardan (`DECIMALES_DE_LA_CANTIDAD`), hacia arriba: escrita de
    vuelta da el mismo % (`porcentaje_de`). 33 % de 51.80 es 17.094."""
    exacta = Decimal(paso) * total / 100
    return exacta.quantize(Decimal(1).scaleb(-DECIMALES_DE_LA_CANTIDAD), rounding=ROUND_CEILING)


@dataclass(frozen=True)
class Instantanea:
    """Con qué se capturó en cantidad: la cantidad acumulada hecha, el total y la unidad de la
    medida de entonces (los `medida_*` de `CapturaDeAvance`)."""

    cantidad: Decimal
    total: Decimal
    unidad: str


@dataclass(frozen=True)
class Llevaba:
    """Lo que llevaba una partida, como lo dice la hoja: su % (`paso`) y, si tiene medida, la
    cantidad (None sin medida). `derivada`: la cantidad sale del % por el total de la medida, no
    de su última captura."""

    paso: int
    cantidad: Decimal | None = None
    derivada: bool = False


def llevaba(paso: int, medida: Medida | None, instantanea: Instantanea | None = None) -> Llevaba:
    """Lo que llevaba una partida en su `paso` contra su `medida`: sin medida, solo el %; si su
    última captura se hizo en cantidad contra ese mismo total y unidad (`instantanea`), esa
    cantidad, la que se escribió (130 de 120 M2 al 100 %); si no, la derivada del % por el total
    (`cantidad_al`): la captura fue en %, de antes de la medida, o una versión cambió el total.
    Sin avance es 0, y no se marca derivada."""
    if medida is None:
        return Llevaba(paso)
    if (
        instantanea is not None
        and instantanea.total == medida.total
        and unidad_de_opus.misma(instantanea.unidad, medida.unidad)
    ):
        return Llevaba(paso, instantanea.cantidad)
    return Llevaba(paso, cantidad_al(paso, medida.total), derivada=paso != 0)


class NoSeCaptura(Enum):
    """Por qué una partida no se captura en un lote; el primero que aplique."""

    DE_OTRA_OBRA = "de otra obra"
    LOTE_RETIRADO = "lote retirado"
    PARTIDA_RETIRADA = "retirada"
    EN_OTRO_LOTE = "en otro lote"  # vigente, pero hoy es de otro lote: el suyo, `partida.lote`
    FUERA_DE_LOS_LOTES = ficha_del_lote.FUERA_DE_LOS_LOTES.lower()  # vigente y sin lote
    PENDIENTE = "pendiente para control de obra"


_DEL_CARGO = {
    Cargo.DE_OTRA_OBRA: NoSeCaptura.DE_OTRA_OBRA,
    Cargo.LOTE_RETIRADO: NoSeCaptura.LOTE_RETIRADO,
    Cargo.PARTIDA_RETIRADA: NoSeCaptura.PARTIDA_RETIRADA,
}


def por_que_no(obra, pares, *, pendientes: set[int] | None = None) -> dict:
    """Para cada par `(partida, pk del lote)`, por qué no se captura, o None si se captura.

    Qué partidas están pendientes para control de obra lo pregunta aquí (`vigente.pendientes`:
    lee lo que deciden las de los pares, no todas las del presupuesto).

    `pendientes`: los pk de las pendientes, ya preguntados (al menos de las partidas de los
    pares), solo para quien parte la operación alrededor del candado de la obra: pregunta antes
    de tomarlo y aplica la respuesta bajo él, donde no se lee el presupuesto (el cierre del saldo
    inicial, que pregunta por todas las partidas de la obra)."""
    pares = list(pares)
    admite = vigente.admite_cargos(obra, pares)
    if pendientes is None:
        pendientes = vigente.pendientes(partida for partida, _ in pares)

    def motivo(par) -> NoSeCaptura | None:
        partida, lote = par
        if (cargo := admite[par]) is not Cargo.ADMITE:
            return _DEL_CARGO[cargo]
        if lote != partida.lote_id:
            return motivo_en_un_lote_ajeno(partida)
        if partida.pk in pendientes:
            return NoSeCaptura.PENDIENTE
        return None

    return {par: motivo(par) for par in pares}


def motivo_en_un_lote_ajeno(partida) -> NoSeCaptura:
    """Por qué no se captura una partida vigente en un lote que no es el suyo de hoy: si tiene uno,
    `EN_OTRO_LOTE` (su lote de hoy es `partida.lote`); si una versión la dejó sin lote, arriba
    del nivel de lotificación, `FUERA_DE_LOS_LOTES`. Lo usa `por_que_no`, y la hoja con la que
    tiene avance en un lote que ya no es el suyo, aunque ese lote se haya retirado."""
    if partida.lote_id is None:
        return NoSeCaptura.FUERA_DE_LOS_LOTES
    return NoSeCaptura.EN_OTRO_LOTE


def donde_esta_hoy(motivo: NoSeCaptura | None, partida) -> str | None:
    """Con las palabras de las hojas, dónde está hoy la partida que ya no es del lote que se mira
    (`EN_OTRO_LOTE` o `FUERA_DE_LOS_LOTES`): «ahora en {su lote de hoy}» o «ahora fuera de los
    lotes». Con otro motivo, o sin él, None: no dice dónde está. El lote de hoy lo trae la partida
    (`vigente.para_nombrar`)."""
    if motivo is NoSeCaptura.EN_OTRO_LOTE:
        return f"ahora en {partida.lote.nombre}"
    if motivo is NoSeCaptura.FUERA_DE_LOS_LOTES:
        return f"ahora {motivo.value}"
    return None
