"""El libro de Excel de las compras previas: escribir la plantilla y leer lo que se sube.

Solo sabe de celdas. Qué insumos y partidas lleva la plantilla, y qué significa cada fila, lo
decide `compras.previas`. El modelo de la plantilla es
`docs/plantillas/plantilla-compras-previas.xlsx`.
"""

import datetime
import io
import zipfile
import zlib
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from archivos import xlsx, zips
from presupuesto.hoja_de_excel import TEXTO, sin_lo_que_no_admite

HOJA = "Compras previas"
FILAS_DE_CAPTURA = 2000

# Los topes de lo que se sube. Una plantilla con 5000 compras, 3000 insumos y 1900 partidas pesa
# 4 MB descomprimida y trae 450 mil etiquetas y 175 mil atributos; guardada con Excel, que le pone
# más atributos a cada celda, unos 260 mil
# (`test_la_plantilla_llena_cabe_en_los_topes_con_holgura`).
FILAS_MAXIMAS = 5000
DESCOMPRIMIDO_MAXIMO = 30 * 2**20
# De cada etiqueta de XML que se recorre hay que enterarse, aunque no se guarde: el peso solo no
# limita el tiempo de leerlas. Las partes que no son la hoja ni los textos compartidos tienen
# además su propio tope, más bajo (`archivos.xlsx.ETIQUETAS_DE_LO_DEMAS`).
ETIQUETAS_MAXIMAS = 1_000_000
# Lo mismo cada atributo, y una sola etiqueta puede traer los que quiera. Se cuentan los «=», que
# no faltan en ninguno.
ATRIBUTOS_MAXIMOS = 600_000
# Lo más que cabe en una celda de Excel. Un texto compartido puede estar en miles de celdas sin
# pesar más en el archivo.
CARACTERES_POR_CELDA = 32_767
# Por eso también se topan las letras que citan entre todas las celdas de texto de la hoja, con
# las de las filas que después se saltan: cada celda se revisa letra por letra. 5000 compras con
# mil letras cada una, más de lo que la app guarda de una, citan 5 millones
# (`test_la_plantilla_llena_cabe_en_los_topes_con_holgura`).
LETRAS_MAXIMAS = 30_000_000
_ULTIMA_FILA = 1 + FILAS_MAXIMAS  # la primera es la del encabezado
_ULTIMA_FILA_DE_EXCEL = 1_048_576
_COLUMNAS_QUE_SE_MIRAN = 100  # las de la plantilla, y de sobra para las que alguien agregue


@dataclass(frozen=True)
class Columna:
    llave: str
    encabezado: str
    nota: str
    ancho: int
    obligatoria: bool = False
    formato: str = ""


NUMERO = "#,##0.00####"

COLUMNAS = (
    Columna(
        "clave",
        "Clave del insumo",
        "Clave de Opus del insumo (hoja Insumos). Si la clave no existe en los presupuestos "
        "vigentes de la obra, el renglón se rechaza.",
        16,
        obligatoria=True,
    ),
    Columna("descripcion", "Descripción", "Solo para quien llena; la app usa la clave.", 34),
    Columna(
        "cantidad",
        "Cantidad",
        "Cantidad comprada, en la unidad de la columna siguiente.",
        11,
        obligatoria=True,
        formato=NUMERO,
    ),
    Columna(
        "unidad",
        "Unidad",
        "Unidad de Opus del insumo, una unidad de compra (SACO, TON…) u otro nombre del catálogo "
        "de unidades, sin importar mayúsculas, acentos, espacios ni puntos. Un nombre nuevo que "
        "se parece a otro (SACOS y SACO) se rechaza.",
        10,
        obligatoria=True,
    ),
    Columna(
        "factor",
        "Factor a unidad de Opus",
        "Cuántas unidades de Opus hay en 1 de esta unidad (1 SACO = 0.05 TON → 0.05). "
        "Obligatorio si la unidad no es la de Opus ni una unidad de compra que ya tenga la clave "
        "(hoja Insumos); si la tiene, vacío o el mismo factor.",
        14,
        formato=NUMERO,
    ),
    Columna(
        "precio",
        "Precio unitario sin IVA",
        "Precio por unidad de la columna Unidad, en pesos, sin IVA.",
        14,
        obligatoria=True,
        formato=NUMERO,
    ),
    Columna(
        "fecha",
        "Fecha",
        "Fecha de la compra; debe ser anterior a la fecha de corte de la obra.",
        12,
        obligatoria=True,
        formato="yyyy-mm-dd",
    ),
    Columna("proveedor", "Proveedor", "Nombre del proveedor; si no existe, se da de alta.", 24),
    Columna("referencia", "Referencia", "Folio de factura, nota o remisión.", 18),
    Columna(
        "presupuesto",
        "Presupuesto",
        "Solo si se conoce la partida: presupuesto de la hoja Partidas.",
        20,
    ),
    Columna(
        "lote", "Lote", "Solo si se conoce: lote de la hoja Partidas (vacío en urbanización).", 24
    ),
    Columna(
        "partida",
        "Partida de control",
        "Solo si se conoce: partida de la hoja Partidas. Sin partida, la compra queda a nivel "
        "obra.",
        34,
    ),
)

AZUL = PatternFill("solid", fgColor="1F4E78")
GRIS = PatternFill("solid", fgColor="7F7F7F")
BLANCA = Font(bold=True, color="FFFFFF")


def escribir(
    obra: str,
    fecha_de_corte: datetime.date,
    insumos: list[tuple[str, str, str, str]],
    partidas: list[tuple[str, str, str]],
) -> bytes:
    """La plantilla vacía con las hojas `Insumos` (clave, descripción, unidad de Opus, unidades
    de compra) y `Partidas` (presupuesto, lote, partida de control) llenas."""
    libro = Workbook()
    _leeme(libro.active, obra, fecha_de_corte)
    _captura(libro.create_sheet(HOJA), len(insumos), len(partidas))
    _tabla(
        libro.create_sheet("Insumos"),
        [("Clave", 14), ("Descripción", 40), ("Unidad de Opus", 16), ("Unidades de compra", 40)],
        insumos,
    )
    _tabla(
        libro.create_sheet("Partidas"),
        [("Presupuesto", 20), ("Lote", 26), ("Partida de control", 50)],
        partidas,
    )
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


class LibroIlegible(Exception):
    """El archivo no es la plantilla; el mensaje es para quien lo subió."""


def leer(archivo) -> list[tuple[int, dict]]:
    """Las filas con algo de la hoja «Compras previas»: (número de fila, {llave: valor}).

    Los valores vienen como los da Excel (texto, número, fecha o None). `LibroIlegible` si no es
    un libro de Excel o está dañado (también una celda que no se entiende, o una parte que no
    viene sin comprimir ni con deflate), si está guardado como «Libro Open XML estricto», si le
    falta la hoja o una columna obligatoria, si descomprimido pasa de `DESCOMPRIMIDO_MAXIMO`, de
    `ETIQUETAS_MAXIMAS` o de `ATRIBUTOS_MAXIMOS` (se revisa antes de leerlo), si las partes que
    no son la hoja ni los textos compartidos pasan de sus topes, si una celda de texto pasa de
    `CARACTERES_POR_CELDA` o entre todas de `LETRAS_MAXIMAS`, o si trae datos después de la
    fila `FILAS_MAXIMAS` de compras. Una fila lejana sin datos, que algunos programas escriben
    con puro formato, no cuenta.

    Antes de leerlo, todas las partes del libro se descomprimen una vez para contar sus etiquetas
    y sus atributos, sin guardarlas. Después solo se leen esa hoja y las partes que dicen cómo
    leerla, cada una una vez (`archivos.xlsx`): las demás hojas y lo demás que traiga no se
    leen, sean lo que sean.
    """
    try:
        with zips.abrir(archivo) as zip_:
            _exigir_que_quepa(zip_)
            return _filas(
                xlsx.filas(zip_, HOJA, columnas=_COLUMNAS_QUE_SE_MIRAN, letras=CARACTERES_POR_CELDA)
            )
    except LibroIlegible:
        raise
    except xlsx.FaltaLaHoja:
        raise LibroIlegible(f"El libro no tiene la hoja «{HOJA}»: usa la plantilla.") from None
    except xlsx.LibroEstricto:
        raise LibroIlegible(
            "El libro está guardado como «Libro Open XML estricto», que no se lee: guárdalo como "
            "«Libro de Excel (.xlsx)» y súbelo otra vez."
        ) from None
    except xlsx.DemasiadoContenido:
        raise _con_demasiado_contenido() from None
    except _LIBRO_ILEGIBLE:
        raise LibroIlegible("El archivo no es un libro de Excel (.xlsx).") from None


# Lo que levantan `zipfile` y `archivos.xlsx` con lo que no es un libro o está dañado, al abrirlo
# o al recorrer sus filas. El XML mal formado es un `ValueError`; la parte o el texto compartido
# que no está y la codificación que no existe, un `LookupError`; la fecha que no cabe, un
# `ArithmeticError`.
_LIBRO_ILEGIBLE = (
    zipfile.BadZipFile,
    zlib.error,
    ArithmeticError,
    EOFError,
    LookupError,
    OSError,
    RuntimeError,
    ValueError,
)

_QUIZA_TRAE_FORMATO = (
    "Quizá trae formato en miles de filas vacías: descarga la plantilla otra vez, copia ahí tus "
    "compras y súbela."
)


def _exigir_que_quepa(zip_: zipfile.ZipFile) -> None:
    """`LibroIlegible` si el libro descomprimido pasa de los topes, sin guardarlo en memoria: lo
    que pesa lo dice el directorio del ZIP (`zipfile` no descomprime más que eso) y las etiquetas
    y los atributos se cuentan por partes, en el mismo recorrido."""
    if sum(parte.file_size for parte in zip_.infolist()) > DESCOMPRIMIDO_MAXIMO:
        raise LibroIlegible(
            f"El archivo descomprimido pesa más de {DESCOMPRIMIDO_MAXIMO // 2**20} MB: "
            f"¿es la plantilla? {_QUIZA_TRAE_FORMATO}"
        )
    etiquetas = atributos = 0
    for parte in zip_.infolist():
        with zip_.open(parte) as abierta:
            while trozo := abierta.read(2**20):
                etiquetas += trozo.count(b"<")
                atributos += trozo.count(b"=")
    if etiquetas > ETIQUETAS_MAXIMAS or atributos > ATRIBUTOS_MAXIMOS:
        raise _con_demasiado_contenido()


def _con_demasiado_contenido() -> LibroIlegible:
    return LibroIlegible(
        f"El archivo trae demasiado contenido: ¿es la plantilla? {_QUIZA_TRAE_FORMATO}"
    )


def _filas(filas) -> list[tuple[int, dict]]:
    """Las filas con algo de las que trae la hoja, que se lee al recorrerlas: (número, valores),
    con () por valores en la que no trae ninguno. Los encabezados van en la fila 1. Las letras de
    sus textos se cuentan en todas las filas, también en las que después se saltan."""
    posiciones = None
    leidas = []
    citadas = 0
    for numero, valores in filas:
        if posiciones is None:
            encabezados = valores if numero == 1 else ()
            citadas = _letras_de(1, encabezados)
            posiciones = _posiciones(encabezados)
            if numero == 1:
                continue
        # Pasada la última de Excel no hay fila, diga lo que diga y traiga o no datos.
        if numero > _ULTIMA_FILA_DE_EXCEL:
            raise _con_filas_de_mas()
        if not valores:  # puede haber un millón
            continue
        citadas += _letras_de(numero, valores)
        if citadas > LETRAS_MAXIMAS:
            raise _con_demasiado_contenido()
        fila = {llave: valores[i] for llave, i in posiciones.items()}
        if not any(_tiene_algo(v) for v in fila.values()):
            continue
        if numero > _ULTIMA_FILA:
            raise _con_filas_de_mas()
        leidas.append((numero, fila))
    if posiciones is None:
        _posiciones(())  # la hoja no trae ninguna fila: dice qué columna falta
    return leidas


def _letras_de(numero: int, valores) -> int:
    """Las letras que suman los textos de la fila `numero`; `LibroIlegible` si uno no cabe en
    una celda."""
    letras = 0
    for columna, valor in enumerate(valores, start=1):
        if isinstance(valor, str):
            if len(valor) > CARACTERES_POR_CELDA:
                raise LibroIlegible(
                    f"La celda {get_column_letter(columna)}{numero} de la hoja «{HOJA}» trae un "
                    f"texto de más de {CARACTERES_POR_CELDA:,} caracteres, lo más que cabe en una "
                    "celda de Excel."
                )
            letras += len(valor)
    return letras


def _con_filas_de_mas() -> LibroIlegible:
    return LibroIlegible(
        f"La hoja «{HOJA}» trae datos después de la fila {_ULTIMA_FILA}: se leen a lo más "
        f"{FILAS_MAXIMAS} compras. Carga aquí las primeras {FILAS_MAXIMAS} y captura las demás "
        "en pantalla."
    )


def _posiciones(encabezados) -> dict[str, int]:
    por_nombre = {_normal(e): i for i, e in enumerate(encabezados) if _tiene_algo(e)}
    posiciones = {}
    for columna in COLUMNAS:
        i = por_nombre.get(_normal(columna.encabezado))
        if i is not None:
            posiciones[columna.llave] = i
        elif columna.obligatoria:
            raise LibroIlegible(
                f"Falta la columna «{columna.encabezado}» en la hoja «{HOJA}»: usa la plantilla."
            )
    return posiciones


def _normal(texto) -> str:
    return " ".join(str(texto).split()).lower()


def _tiene_algo(valor) -> bool:
    return valor is not None and not (isinstance(valor, str) and not valor.strip())


def _leeme(hoja, obra: str, fecha_de_corte: datetime.date) -> None:
    hoja.title = "LEEME"
    hoja.column_dimensions["A"].width = 130
    lineas = [
        f"Compras previas de {obra}: una fila por compra de un insumo.",
        "Qué es: lo que se compró para la obra ANTES de su fecha de corte "
        f"({fecha_de_corte:%Y-%m-%d}). Descuenta del saldo por requisitar y cuenta en el "
        "costo real, menos lo que de ellas siga en el almacén al hacer el inventario inicial;",
        "su precio valúa ese sobrante, que cuenta en el costo real cuando sale. No crea pedidos "
        "ni pagos.",
        "Encabezado azul = obligatorio; gris = opcional. Cada encabezado tiene una nota con su "
        "regla.",
        "Las hojas 'Insumos' y 'Partidas' traen los de la obra: copia de ahí la clave y la "
        "partida.",
        "Partida y lote: llénalos solo si se sabe a qué edificio y partida fue la compra. Sin "
        "ellos la compra queda a nivel obra:",
        "no descuenta del saldo de ninguna partida y lote, pero sí del saldo de la obra por "
        "insumo, que la requisición muestra.",
        "Se sube una sola vez, antes de que el residente empiece a requisitar; si algo está mal, "
        "la app señala la fila y no carga nada.",
        "Después se corrige en pantalla.",
    ]
    for numero, linea in enumerate(lineas, start=1):
        hoja.cell(numero, 1, sin_lo_que_no_admite(linea))
    hoja["A1"].font = Font(bold=True, size=13)


def _captura(hoja, insumos: int, partidas: int) -> None:
    for numero, columna in enumerate(COLUMNAS, start=1):
        celda = hoja.cell(1, numero, columna.encabezado)
        celda.fill = AZUL if columna.obligatoria else GRIS
        celda.font = BLANCA
        celda.comment = Comment(columna.nota, "Control de Obra")
        letra = get_column_letter(numero)
        hoja.column_dimensions[letra].width = columna.ancho
        if columna.formato:
            hoja.column_dimensions[letra].number_format = columna.formato
    hoja.freeze_panes = "A2"
    # Listas desplegables (sin bloquear lo que se pegue) con la clave y la partida de las hojas
    # Insumos y Partidas.
    for llave, otra, de_otra, filas in (
        ("clave", "Insumos", "A", insumos),
        ("partida", "Partidas", "C", partidas),
    ):
        letra = get_column_letter(1 + [c.llave for c in COLUMNAS].index(llave))
        lista = DataValidation(
            type="list",
            formula1=f"'{otra}'!${de_otra}$2:${de_otra}${max(filas, 1) + 1}",
            allow_blank=True,
            showErrorMessage=False,
        )
        lista.add(f"{letra}2:{letra}{FILAS_DE_CAPTURA}")
        hoja.add_data_validation(lista)


def _tabla(hoja, columnas: list[tuple[str, int]], filas: list[tuple]) -> None:
    for numero, (encabezado, ancho) in enumerate(columnas, start=1):
        celda = hoja.cell(1, numero, encabezado)
        celda.fill = AZUL
        celda.font = BLANCA
        hoja.column_dimensions[get_column_letter(numero)].width = ancho
    for numero, fila in enumerate(filas, start=2):
        for columna, valor in enumerate(fila, start=1):
            if valor:
                hoja.cell(numero, columna, sin_lo_que_no_admite(valor)).data_type = TEXTO
    hoja.freeze_panes = "A2"
