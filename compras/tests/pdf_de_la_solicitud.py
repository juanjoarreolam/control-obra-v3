"""El PDF de la solicitud de cotización, para las pruebas que lo descargan."""

from compras.tests.hojas_del_pdf import a_la_derecha_de


def cantidad_y_unidad(pdf: bytes, descripcion: str) -> tuple[str, str]:
    """La cantidad y la unidad del renglón de `descripcion`: las dos celdas a su derecha (el
    precio y el importe van en blanco, para el proveedor)."""
    cantidad, unidad = a_la_derecha_de(pdf, descripcion)
    return cantidad, unidad
