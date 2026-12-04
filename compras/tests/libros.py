"""Libros de Excel en memoria para las pruebas de compras previas."""

import io

from openpyxl import load_workbook

COLUMNAS = (
    "clave",
    "descripcion",
    "cantidad",
    "unidad",
    "factor",
    "precio",
    "fecha",
    "proveedor",
    "referencia",
    "presupuesto",
    "lote",
    "partida",
)


def llenar(plantilla: bytes, *filas: dict) -> bytes:
    """La plantilla con `filas` en la hoja «Compras previas» desde la fila 2 (llaves de
    `COLUMNAS`; las que falten quedan vacías)."""
    libro = load_workbook(io.BytesIO(plantilla))
    hoja = libro["Compras previas"]
    for numero, fila in enumerate(filas, start=2):
        for columna, llave in enumerate(COLUMNAS, start=1):
            if llave in fila:
                hoja.cell(numero, columna, fila[llave])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def renglones(libro: bytes, hoja: str) -> list[tuple]:
    """Los valores de la hoja, sin el encabezado."""
    return list(load_workbook(io.BytesIO(libro))[hoja].iter_rows(min_row=2, values_only=True))
