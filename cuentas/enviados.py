"""Lo que manda el navegador por su cuenta, sin un formulario de Django que lo revise: el entero, el
texto, la fecha y el decimal. Cada vista lo lee con estos lectores y, con lo que no se lee, contesta
lo mismo que hoy (404, ignorarlo o rechazar con su mensaje), nunca un error 500.

**El entero** es todo el que manda, sea un pk o no: el pk en la dirección, en un campo o en el
nombre de un campo (`tenia-<pk>`), y los enteros que no son un pk (el paso del programa, los
decimales de una unidad, los tipos de recurso de la explosión, el número de versión de un
presupuesto, el % que tenía un renglón de la hoja de avance). El lector es uno solo y a todos les
pone el tope de un pk: el rango propio de un entero que no es un pk (de 0 a 10 decimales, los
pasos del programa) lo pregunta quien lo lee, después.

    entero(valor) -> int | None      # «12» → 12, « 007 » → 7; «²», «-1», «+1», «1e3», None → None
    enteros(valores) -> list[int]    # los de una lista que se leen, en su orden
    elegido(consulta, valor)         # el registro de la consulta con ese pk, o None
    texto(valor) -> str              # sin el carácter nulo; None → «»
    fecha(valor) -> date | None      # «2026-10-20», de 2000 a 2100; fuera de ahí, None
    decimal(valor, columna) -> Decimal | None  # una cifra que cabe en la columna; «NaN», None
    en_su_columna(cifra, digitos, decimales) -> Decimal | None  # la regla de esa columna

Es entero solo un texto de dígitos ASCII (0-9) que quepa en un pk (`PK_MAS_GRANDE`, el de un
`BigAutoField`), con o sin espacios alrededor, o un `int` ya leído en ese rango. Lo demás no es:
quien pregunta contesta con eso lo mismo que con un pk que no existe (404, ignorarlo o rechazar con
su mensaje). `str.isdigit` deja pasar «²», que `int` no lee, e `int` no lee más de 4,300 cifras:
las dos recetas daban error 500.

**El texto** (una búsqueda, un motivo, un nombre) va sin el carácter nulo, que Postgres no guarda ni
busca; lo demás se queda como llegó. **La fecha** va de 2000 a 2100: en los extremos del calendario
no hay semana anterior ni mes siguiente que calcular. **El decimal** es un número que cabe en la
`columna` donde se guarda, redondeado a sus decimales; los que trae de más no lo hacen inválido. La
coma de miles la quita antes quien lo lee, con su regla. Qué cabe en una columna lo dice una sola
función, `en_su_columna`, que también usa el archivo del importador (`presupuesto.opus.archivo`).

La guarda `tests/test_un_solo_lector_de_lo_enviado.py` no deja volver las recetas sueltas."""

import datetime
import re
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation

PK_MAS_GRANDE = 2**63 - 1  # el de un BigAutoField (`DEFAULT_AUTO_FIELD`): el tope de todo entero
_CIFRAS = re.compile(r"[0-9]+")
PRIMER_DIA, ULTIMO_DIA = datetime.date(2000, 1, 1), datetime.date(2100, 12, 31)


def entero(valor) -> int | None:
    """El entero que mandó el navegador, o None si no es uno de 0 a `PK_MAS_GRANDE`."""
    if isinstance(valor, int) and not isinstance(valor, bool):
        return valor if 0 <= valor <= PK_MAS_GRANDE else None
    if not isinstance(valor, str) or not _CIFRAS.fullmatch(texto := valor.strip()):
        return None
    cifras = texto.lstrip("0") or "0"
    if len(cifras) > len(str(PK_MAS_GRANDE)):  # antes de leerlo: `int` no lee más de 4,300 cifras
        return None
    leido = int(cifras)
    return leido if leido <= PK_MAS_GRANDE else None


def enteros(valores) -> list[int]:
    """Los enteros de una lista (`request.GET.getlist`), en su orden; lo que no es uno se
    ignora."""
    return [leido for valor in valores if (leido := entero(valor)) is not None]


def elegido(consulta, valor):
    """El registro de `consulta` (un QuerySet) con el pk que mandó el navegador; None si no está
    en ella o si el pk no se lee, y entonces sin consultar."""
    pk = entero(valor)
    return None if pk is None else consulta.filter(pk=pk).first()


def texto(valor: str | None) -> str:
    """El texto que mandó el navegador, sin el carácter nulo; vacío si no vino."""
    return (valor or "").replace("\0", "")


def fecha(valor: str | None) -> datetime.date | None:
    """La fecha AAAA-MM-DD que mandó el navegador, o None si no es una de `PRIMER_DIA` a
    `ULTIMO_DIA`."""
    try:
        leida = datetime.date.fromisoformat(valor or "")
    except ValueError:
        return None
    return leida if PRIMER_DIA <= leida <= ULTIMO_DIA else None


def decimal(valor: str | None, columna) -> Decimal | None:
    """La cifra que mandó el navegador, ya redondeada a los decimales de `columna` (un
    `DecimalField` de un modelo), o None si no es un número o no cabe en ella
    (`en_su_columna`)."""
    try:
        leido = Decimal(valor or "")
    except InvalidOperation:
        return None
    return en_su_columna(leido, columna.max_digits, columna.decimal_places)


def en_su_columna(cifra: Decimal, digitos: int, decimales: int) -> Decimal | None:
    """La cifra como la guarda Postgres en una columna de esos `digitos` y `decimales`: redondeada,
    la mitad hacia arriba. None si no es finita o si ya redondeada no cabe."""
    if not cifra.is_finite():
        return None
    try:
        # Con la precisión de la columna, `quantize` lanza si lo redondeado tiene más dígitos.
        return cifra.quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP, Context(prec=digitos))
    except InvalidOperation:
        return None
