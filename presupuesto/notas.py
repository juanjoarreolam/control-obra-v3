"""Los textos de la mano de obra sin salario base (spec #566), en un solo lugar: los escriben la
explosión de insumos (pantalla, hoja de impresión y «Nota» del Excel), Pagado contra ganado y la
revisión antes de publicar, por las etiquetas de `templatetags/sin_salario.py` o, el Excel,
directo. Ninguno deduce la causa: la dice `SinSalarioBase.anterior_al_importador`
(`presupuesto.versiones`); aquí va lo que se le dice al usuario de cada una y su remedio.

    categorias(cuales) -> «Albañil» (MO-ALB), «Fierrero» (MO-FIE) y «Peón» (MO-PEON)
    de_la_version(falta, numero) -> el aviso de la explosión de un renglón
    de_la_obra(faltan) -> el de la explosión de la obra: cada presupuesto con su causa
    de_cada_presupuesto(faltan, con_la_version=False) -> esas causas, separadas por «; »

`falta` es un `SinSalarioBase` con alguna categoría; `faltan`, `{Presupuesto: SinSalarioBase}`.

El de la explosión de una versión que no es la vigente, en las mismas tres salidas:

    insumos_de_hoy(numero) -> sus cantidades son las de esa versión, y sus insumos, los de hoy

También los de la mano de obra con más de un salario base para la misma clave (spec #725), que
escriben la revisión antes de publicar (`templatetags/varios_salarios.py`) y el importador
(`importar_opus`), de los `VariosSalariosBase` del archivo (`varias`, cada uno o una lista):

    VARIOS_SALARIOS_BASE -> el encabezado de la sección y el principio de la línea del importador
    varios_salarios_base(cuantas) -> el aviso de la revisión
    VARIOS_SALARIOS_NO_IMPIDE -> su párrafo
    salarios_base(varias) -> «$218.45 y $240.00»
    pesos(cifra) -> «$1,050.00», «$218.455»
    varios_salarios_del_importador(varias) -> la línea del resumen del importador
"""

from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal

from presupuesto.models import Presupuesto
from presupuesto.opus.archivo import VariosSalariosBase
from presupuesto.versiones import SinSalarioBase


def categorias(cuales: Iterable) -> str:
    """Las categorías (insumos de la obra o recursos del archivo: con `descripcion` y `clave`),
    por nombre y clave, como se leen en una frase."""
    return _en_frase([f"«{c.descripcion}» ({c.clave})" for c in cuales])


def de_la_version(falta: SinSalarioBase, numero: int) -> str:
    if falta.anterior_al_importador:
        return (
            f"La versión {numero} se publicó antes de que el importador leyera salarios, así que "
            "la cifra a salario base no está disponible. Para leerla hay que publicar otra "
            "versión del presupuesto, generada con el importador de hoy."
        )
    una = len(falta.categorias) == 1
    return (
        f"A {categorias(falta.categorias)} {'le' if una else 'les'} falta el salario base en "
        "Opus, así que la cifra a salario base no está disponible. Para leerla hay que capturar "
        f"{'su salario' if una else 'sus salarios'} en Opus, generar el archivo otra vez y "
        "publicar otra versión del presupuesto."
    )


def de_la_obra(faltan: Mapping[Presupuesto, SinSalarioBase]) -> str:
    causas = de_cada_presupuesto(faltan, con_la_version=True)
    return f"La cifra de la obra a salario base no está disponible: {causas}."


def de_cada_presupuesto(
    faltan: Mapping[Presupuesto, SinSalarioBase], *, con_la_version: bool = False
) -> str:
    """Con `con_la_version`, cada presupuesto con el número de su versión vigente."""
    return "; ".join(
        _del_presupuesto(presupuesto, falta, con_la_version)
        for presupuesto, falta in faltan.items()
    )


def _del_presupuesto(presupuesto: Presupuesto, falta: SinSalarioBase, con_la_version: bool) -> str:
    cual = f"«{presupuesto.nombre}»"
    if con_la_version:
        cual += f" (versión {presupuesto.vigente.numero})"
    if falta.anterior_al_importador:
        return (
            f"{cual} se publicó antes de que el importador leyera salarios (hay que publicar "
            "otra versión, generada con el importador de hoy)"
        )
    lo = "capturarlo" if len(falta.categorias) == 1 else "capturarlos"
    return (
        f"a {cual} le falta en Opus el salario base de {categorias(falta.categorias)} (hay que "
        f"{lo} en Opus, generar el archivo otra vez y publicar otra versión)"
    )


def insumos_de_hoy(numero: int) -> str:
    """El insumo es uno solo en la obra y publicar lo pone al día (ADR 0019): una versión anterior
    guarda sus cantidades y sus importes, no la unidad, la descripción ni el tipo que traía."""
    return (
        f"Las cantidades son las de la versión {numero}, pero la unidad, la descripción y el tipo "
        "de cada insumo son los de hoy: pudieron cambiar desde entonces."
    )


VARIOS_SALARIOS_BASE = "Mano de obra con más de un salario base para la misma clave"

VARIOS_SALARIOS_NO_IMPIDE = (
    "No impide publicar. En la obra cada clave es un solo insumo, con un solo salario base: con "
    "esta versión vigente, todos sus jornales se leerán al salario con que se publica en la "
    "explosión de insumos a salario base y en Pagado contra ganado; a salario real no cambian. "
    "Para evitarlo, deja en Opus una sola clave por categoría, o el mismo salario base en sus "
    "copias, y genera el archivo otra vez."
)

# Los decimales de una cifra: los dos de los pesos o, si Opus trae más, todos (hasta seis).
_DECIMALES_DE_LOS_PESOS = 2
_MAS_DECIMALES = 6


def pesos(cifra: Decimal) -> str:
    """Con signo de pesos, coma de miles y dos decimales, o los que traiga si son más (hasta
    seis, sin los ceros que deja redondear a seis): «218.450000» se lee «$218.45»; «218.455»,
    «$218.455»; «218.4550001», también «$218.455». Va aparte del de todas las apps
    (`cuentas.pesos`), que escribe dos: los decimales de Opus no se redondean a centavos."""
    a_seis = round(cifra, _MAS_DECIMALES)
    decimales = max(_DECIMALES_DE_LOS_PESOS, -a_seis.normalize().as_tuple().exponent)
    return f"${a_seis:,.{decimales}f}"


def _en_frase(partes: Sequence[str]) -> str:
    return " y ".join(filter(None, [", ".join(partes[:-1]), *partes[-1:]]))


def salarios_base(categoria: VariosSalariosBase) -> str:
    """Los salarios base de las copias de la categoría, como se leen en una frase: «$218.45 y
    $240.00»."""
    return _en_frase([pesos(salario) for salario in categoria.salarios_base])


def varios_salarios_base(cuantas: int) -> str:
    """El aviso de la revisión antes de publicar, con cuántas categorías."""
    palabra = "categoría" if cuantas == 1 else "categorías"
    return (
        f"Este archivo trae {cuantas:,} {palabra} de mano de obra con más de un salario base "
        "en Opus para la misma clave."
    )


def varios_salarios_del_importador(varias: Sequence[VariosSalariosBase]) -> str:
    """La línea del resumen del importador."""
    cuales = "; ".join(
        f"{c.clave} {c.descripcion}, {salarios_base(c)}, se publicará con {pesos(c.se_publica_con)}"
        for c in varias
    )
    return (
        f"{VARIOS_SALARIOS_BASE}: {len(varias):,} ({cuales}). El respaldo no se rechaza: en "
        "la obra cada clave es un solo insumo y todos sus jornales se leerán al salario base con "
        "que se publica. Deja una sola clave por categoría en Opus, o el mismo salario base en sus "
        "copias, y genera el archivo otra vez."
    )
