"""El libro de Excel de las compras previas: escribir la plantilla y leer lo que se sube.

Solo sabe de celdas. Qué insumos y partidas lleva la plantilla, y qué significa cada fila, lo
decide `compras.previas`. El modelo de la plantilla es
`docs/plantillas/plantilla-compras-previas.xlsx`.
"""

import datetime
import io
import zipfile
from dataclasses import dataclass

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.datavalidation import DataValidation

HOJA = "Compras previas"
FILAS_DE_CAPTURA = 2000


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
    un libro de Excel o le falta la hoja o una columna obligatoria.
    """
    try:
        libro = load_workbook(archivo, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ValueError):
        raise LibroIlegible("El archivo no es un libro de Excel (.xlsx).") from None
    try:
        if HOJA not in libro.sheetnames:
            raise LibroIlegible(f"El libro no tiene la hoja «{HOJA}»: usa la plantilla.")
        filas = libro[HOJA].iter_rows(values_only=True)
        encabezados = next(filas, ())
        posiciones = _posiciones(encabezados)
        leidas = []
        for numero, valores in enumerate(filas, start=2):
            fila = {
                llave: valores[i] if i < len(valores) else None for llave, i in posiciones.items()
            }
            if any(_tiene_algo(v) for v in fila.values()):
                leidas.append((numero, fila))
        return leidas
    finally:
        libro.close()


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
        hoja.cell(numero, 1, linea)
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
    for fila in filas:
        hoja.append([valor or None for valor in fila])
    hoja.freeze_panes = "A2"
