"""El PDF de la solicitud de cotización por líneas, para las pruebas que lo descargan."""

import io

from pypdf import PdfReader


def lineas_del_pdf(contenido: bytes) -> list[str]:
    """Las líneas del texto de cada página, con sus espacios juntos."""
    lector = PdfReader(io.BytesIO(contenido))
    return [
        " ".join(linea.split())
        for pagina in lector.pages
        for linea in pagina.extract_text().splitlines()
    ]


def cantidad_y_unidad(lineas: list[str], descripcion: str) -> tuple[str, str]:
    """La cantidad y la unidad del renglón de `descripcion`: cada celda sale en su línea, tras la
    descripción."""
    assert lineas.count(descripcion) == 1, lineas
    donde = lineas.index(descripcion)
    return lineas[donde + 1], lineas[donde + 2]
