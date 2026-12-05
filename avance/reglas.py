"""Las reglas de la captura de avance, en un solo lugar (ADR 0001, 0011 y 0031): el % que se captura
y qué partida de control se captura hoy en qué lote. Las aplican la captura (`capturas`), la hoja
(`hoja`), el saldo inicial (`saldo_inicial`) y sus pantallas; cada uno dice el porqué con sus
palabras.

    ATAJOS                      -> (0, 25, 50, 75, 100): los que ofrece la captura a un toque
    POR_PORCENTAJE              -> el porqué, cuando el avance no es un % entero de 0 a 100
    es_porcentaje(valor) -> bool
    porcentaje_escrito(texto) -> int       # PorcentajeInvalido si no es uno
    porcentaje_elegido(eleccion, otro) -> int | None
                                -> el de un atajo o, con `OTRA`, el escrito; None sin elegir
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

from decimal import Decimal, InvalidOperation
from enum import Enum

from almacen.cifras import sin_coma_de_miles
from avance.models import Paso
from presupuesto import ficha_del_lote, vigente
from presupuesto.vigente import Cargo

ATAJOS = tuple(Paso.values)
POR_PORCENTAJE = "El avance es un % entero de 0 a 100."
OTRA = "otra"  # la opción de un formulario que trae el % escrito en su campo, no un atajo


class PorcentajeInvalido(ValueError):
    """Lo escrito no es un % entero de 0 a 100; el mensaje es `POR_PORCENTAJE`."""

    def __init__(self):
        super().__init__(POR_PORCENTAJE)


def es_porcentaje(valor) -> bool:
    """¿Es un % de avance? Un entero de 0 a 100 (no un texto ni un número con decimales)."""
    return isinstance(valor, int) and not isinstance(valor, bool) and 0 <= valor <= 100


def porcentaje_escrito(texto) -> int:
    """El % escrito en un campo («40»), leído con la regla común de la app; `PorcentajeInvalido`
    si no es un entero de 0 a 100 (vacío, texto, negativo, más de 100 o con decimales)."""
    try:
        leido = Decimal(sin_coma_de_miles(str(texto)))
    except InvalidOperation:
        raise PorcentajeInvalido() from None
    if not leido.is_finite() or leido != leido.to_integral_value():
        raise PorcentajeInvalido()
    if not es_porcentaje(valor := int(leido)):
        raise PorcentajeInvalido()
    return valor


def porcentaje_elegido(eleccion, otro="") -> int | None:
    """El % de un formulario con atajos y «Otra»: el del atajo elegido o, si se eligió `OTRA`, el
    escrito en su campo (`otro`). None si no se eligió nada; `PorcentajeInvalido` si lo elegido
    no es un % entero de 0 a 100. Lo escrito en «Otra» sin elegirla no cuenta."""
    eleccion = (eleccion or "").strip()
    if not eleccion:
        return None
    return porcentaje_escrito(otro if eleccion == OTRA else eleccion)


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
