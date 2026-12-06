"""Las imágenes que imprimen los PDF de compras: el logo de la empresa y la firma de autorización
de la obra. Las cajas son las del prototipo (#653): el PDF dibuja cada imagen completa dentro de
la suya, y al guardarla se reduce a lo que su caja necesita a 300 dpi.

    CAJA_DEL_LOGO, CAJA_DE_LA_FIRMA      # (ancho, alto) en puntos de PDF
    guardar_reducida(ficha, prefijo, formato, caja, *, rechazo) -> clave   # si no: rechazo(mensaje)
    reducida(datos, caja) -> (bytes, tipo)  # ImagenIlegible si no es un PNG o JPEG legible
    abrir(datos) -> PIL.Image.Image         # leída entera; ImagenIlegible igual

La copia no se deforma ni se agranda (una imagen que ya cabe queda de su tamaño), y conserva su
formato: un PNG sigue siendo PNG, con su transparencia; un JPEG sigue siendo JPEG, derecho aunque
la cámara lo haya guardado de lado. La foto JPEG que trae una segunda imagen dentro (la de
profundidad del modo retrato de algunos celulares; Pillow la llama «MPO») es un JPEG: la copia
lleva solo la primera, la que se ve.
"""

import io
import warnings

from PIL import Image, ImageOps
from reportlab.lib.units import cm, inch

import archivos

CAJA_DEL_LOGO = (6.5 * cm, 2.2 * cm)
CAJA_DE_LA_FIRMA = (4.5 * cm, 1.4 * cm)
_DPI = 300
_TIPOS = {"PNG": "image/png", "JPEG": "image/jpeg"}
# Los formatos que se aceptan, como los llama Pillow, y el de su copia; `_TIPOS`, el MIME de ella.
_FORMATO_DE_LA_COPIA = {"PNG": "PNG", "JPEG": "JPEG", "MPO": "JPEG"}


class ImagenIlegible(Exception):
    """No es un PNG ni un JPEG que se pueda abrir."""


def guardar_reducida(
    ficha: str, prefijo: str, formato: archivos.Formato, caja, *, rechazo: type[Exception]
) -> str:
    """Confirma la subida de esa ficha (solo la de `prefijo` sirve), abre la imagen y guarda su
    copia reducida a `caja`; devuelve la clave de la copia. Lo que no sea un PNG o un JPEG
    legible, o una ficha que no sirve, lo rechaza con `rechazo` (la excepción de quien la guarda:
    la de la empresa o la de la firma), con el mensaje de `formato` para quien la subió."""
    try:
        subida = archivos.confirmar(ficha, prefijo, formato=formato)
        copia, tipo = reducida(archivos.leer(subida), caja)
        return archivos.guardar(prefijo, copia, tipo)
    except archivos.ArchivoRechazado as error:
        raise rechazo(str(error)) from error
    except ImagenIlegible:
        raise rechazo(
            f"{formato.sujeto} no se puede leer: {formato.de_nuevo} como imagen PNG o JPEG."
        ) from None


def reducida(datos: bytes, caja: tuple[float, float]) -> tuple[bytes, str]:
    """La copia de la imagen para su caja (en puntos), con su tipo MIME."""
    imagen = abrir(datos)
    formato = _FORMATO_DE_LA_COPIA[imagen.format]
    if formato == "JPEG":
        # También da la primera imagen sola (una copia) del que trae otra dentro.
        imagen = ImageOps.exif_transpose(imagen)
    ancho, alto = (lado / inch * _DPI for lado in caja)
    escala = min(1, ancho / imagen.width, alto / imagen.height)
    if formato == "PNG" and imagen.mode not in ("RGB", "RGBA", "L"):
        # Paleta, un bit, gris con transparencia, 16 bits…: Pillow reduciría la paleta y el
        # bit tomando un pixel sí y otro no, con dientes.
        imagen = imagen.convert("RGBA")
    if escala < 1:
        nuevo = (max(1, round(imagen.width * escala)), max(1, round(imagen.height * escala)))
        imagen = imagen.resize(nuevo, Image.Resampling.LANCZOS)
    salida = io.BytesIO()
    if formato == "PNG":
        imagen.save(salida, "PNG", optimize=True)
    else:
        imagen.save(salida, "JPEG", quality=90)
    return salida.getvalue(), _TIPOS[formato]


def abrir(datos: bytes) -> Image.Image:
    try:
        with warnings.catch_warnings():
            # Una imagen descomunal (una «bomba» de pocos bytes) se rechaza en vez de abrirse.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            imagen = Image.open(io.BytesIO(datos))
            if imagen.format not in _FORMATO_DE_LA_COPIA:
                raise ImagenIlegible(imagen.format)
            imagen.load()
    except ImagenIlegible:
        raise
    except Exception as error:  # PIL lanza de todo con un archivo dañado
        raise ImagenIlegible(str(error)) from error
    return imagen
