"""Las imágenes que imprimen los PDF de compras: el logo de la empresa y la firma de autorización
de la obra. Las cajas son las del prototipo (#653): el PDF dibuja cada imagen completa dentro de
la suya, y al guardarla se reduce a lo que su caja necesita a 300 dpi.

    CAJA_DEL_LOGO, CAJA_DE_LA_FIRMA      # (ancho, alto) en puntos de PDF
    guardar_reducida(ficha, prefijo, formato, caja, *, rechazo) -> clave   # si no: rechazo(mensaje)
    reducida(datos, caja) -> (bytes, tipo)  # ImagenIlegible si no es un PNG o JPEG legible
    abrir(datos, *, formatos=…, lado=None, pixeles=…, derecha=False) -> PIL.Image.Image
                                         # leída entera; ImagenIlegible igual
    FORMATOS_DE_FOTO, FORMATOS_DE_PLANO, PIXELES_DE_UN_PLANO   # lo que pide el PDF de la estimación

`abrir` es la única función de la app que decodifica una imagen que alguien subió
(`tests/test_un_solo_abridor_de_imagenes.py`): la usa también el PDF de la estimación
(`cobro.pdf`). Solo abre los formatos que se le piden, de una lista cerrada, y no abre la que
pasa de `PIXELES_MAXIMOS` (`ImagenDemasiadoGrande`, que dice cuánto mide).

La copia no se deforma ni se agranda (una imagen que ya cabe queda de su tamaño), y conserva su
formato: un PNG sigue siendo PNG, con su transparencia; un JPEG sigue siendo JPEG, derecho aunque
la cámara lo haya guardado de lado. La foto JPEG que trae una segunda imagen dentro (la de
profundidad del modo retrato de algunos celulares; Pillow la llama «MPO») es un JPEG: la copia
lleva solo la primera, la que se ve.
"""

import io
import math
from collections.abc import Collection

from PIL import Image, ImageOps
from reportlab.lib.units import cm, inch

import archivos

CAJA_DEL_LOGO = (6.5 * cm, 2.2 * cm)
CAJA_DE_LA_FIRMA = (4.5 * cm, 1.4 * cm)
_DPI = 300
# 25 megapíxeles: unos 100 MB decodificada, de los 512 MB de la instancia.
PIXELES_MAXIMOS = 25_000_000
# El tope de un plano de conjunto, que se escanea grande (uno de 24 × 36 pulgadas a 200 dpi tiene
# 34.5 megapíxeles). Vale solo en los modos que Pillow guarda en un byte por pixel o que no
# llevan más que sus tres colores (`_MODOS_LIGEROS`): uno de color ocupa hasta 160 MB
# decodificado, y unos 240 MB mientras se reduce a la hoja; uno gris, la cuarta parte.
PIXELES_DE_UN_PLANO = 40_000_000
_MODOS_LIGEROS = ("1", "L", "P", "RGB")  # blanco y negro, gris, paleta y color sin transparencia
_TIPOS = {"PNG": "image/png", "JPEG": "image/jpeg"}
# Los formatos que se aceptan, como los llama Pillow, y el de su copia; `_TIPOS`, el MIME de ella.
_FORMATO_DE_LA_COPIA = {"PNG": "PNG", "JPEG": "JPEG", "MPO": "JPEG"}
# Los de una foto (los que se suben y Pillow lee: una HEIC no) y el de un plano que no es PDF.
FORMATOS_DE_FOTO = ("JPEG", "MPO", "PNG", "WEBP")
FORMATOS_DE_PLANO = ("PNG",)
# Todo lo que `abrir` llega a abrir: fuera de aquí, Pillow ni lo intenta.
_FORMATOS = frozenset({*_FORMATO_DE_LA_COPIA, *FORMATOS_DE_FOTO, *FORMATOS_DE_PLANO})
# Pillow no abre un «MPO» por su nombre: lo abre como JPEG y después dice que lo es.
_SE_ABRE_COMO = {"MPO": "JPEG"}


class ImagenIlegible(Exception):
    """No es una imagen que se pueda abrir, o es demasiado grande."""


class ImagenDemasiadoGrande(ImagenIlegible):
    """Mide más píxeles de los que se abren: `ancho` × `alto`, como lo declara el archivo."""

    def __init__(self, ancho: int, alto: int):
        super().__init__(f"{ancho} × {alto}")
        self.ancho, self.alto = ancho, alto


def guardar_reducida(
    ficha: str, prefijo: str, formato: archivos.Formato, caja, *, rechazo: type[Exception]
) -> str:
    """Confirma la subida de esa ficha (solo la de `prefijo` sirve), abre la imagen y guarda su
    copia reducida a `caja`; devuelve la clave de la copia. Lo que no sea un PNG o un JPEG
    legible, o una ficha que no sirve, lo rechaza con `rechazo` (la excepción de quien la guarda:
    la de la empresa o la de la firma), con el mensaje de `formato` para quien la subió; el de la
    que mide de más dice cuánto mide y cuánto se admite."""
    try:
        subida = archivos.confirmar(ficha, prefijo, formato=formato)
        copia, tipo = reducida(archivos.leer(subida), caja)
        return archivos.guardar(prefijo, copia, tipo)
    except archivos.ArchivoRechazado as error:
        raise rechazo(str(error)) from error
    except ImagenDemasiadoGrande as grande:
        raise rechazo(
            f"{formato.sujeto} mide {grande.ancho} × {grande.alto} píxeles y se admiten hasta "
            f"{PIXELES_MAXIMOS // 10**6} megapíxeles: {formato.de_nuevo} con menos píxeles."
        ) from None
    except ImagenIlegible:
        raise rechazo(
            f"{formato.sujeto} no se puede leer: {formato.de_nuevo} como imagen PNG o JPEG."
        ) from None


def reducida(datos: bytes, caja: tuple[float, float]) -> tuple[bytes, str]:
    """La copia de la imagen para su caja (en puntos), con su tipo MIME. Una foto JPEG se
    decodifica ya reducida, sin bajar de lo que su caja necesita: así cabe la de un celular."""
    ancho, alto = (lado / inch * _DPI for lado in caja)
    imagen = abrir(datos, lado=math.ceil(max(ancho, alto)))
    formato = _FORMATO_DE_LA_COPIA[imagen.format]
    if formato == "JPEG":
        # También da la primera imagen sola (una copia) del que trae otra dentro.
        imagen = ImageOps.exif_transpose(imagen)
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


def abrir(
    datos: bytes,
    *,
    formatos: Collection[str] = tuple(_FORMATO_DE_LA_COPIA),
    lado: int | None = None,
    pixeles: int = PIXELES_MAXIMOS,
    derecha: bool = False,
) -> Image.Image:
    """La imagen, decodificada, si es de uno de `formatos` (como los llama Pillow; solo de los de
    `_FORMATOS`: no hay manera de pedir cualquiera) y no pasa del tope de píxeles, que se revisan
    con lo que declara el archivo, antes de decodificarla. Pillow solo intenta abrirla en esos
    formatos.

    `lado`: el máximo al que la va a reducir quien la pide. Una foto JPEG se decodifica entonces ya
    reducida (a la mitad, a la cuarta parte…, sin bajar de ese lado), más rápido y con menos
    memoria, y el tope cuenta lo que se decodifica: así cabe la de 48 megapíxeles de un celular. La
    progresiva mayor que el tope no: ocupa en memoria la foto entera aunque se reduzca.

    `pixeles`: otro tope, mayor que `PIXELES_MAXIMOS`, para quien lo pide (el plano); vale solo
    si la imagen viene en uno de `_MODOS_LIGEROS`, y las demás siguen con `PIXELES_MAXIMOS`.

    `derecha`: la deja derecha, como dice su EXIF, sin otra copia si ya lo está; con un EXIF que
    no se entiende es ilegible."""
    try:
        if formatos is None or not set(formatos) <= _FORMATOS:
            raise ImagenIlegible(f"Formatos que no se abren: {formatos}")
        como = sorted({_SE_ABRE_COMO.get(formato, formato) for formato in formatos})
        imagen = Image.open(io.BytesIO(datos), formats=como)
        if imagen.format not in formatos:  # un JPEG puede resultar ser «MPO»
            raise ImagenIlegible(imagen.format)
        declarado = imagen.size
        if _pasa_del_tope(imagen, pixeles) and (lado is None or imagen.info.get("progressive")):
            raise ImagenDemasiadoGrande(*declarado)
        if lado is not None and max(imagen.size) > lado:
            escala = lado / max(imagen.size)
            # No hace nada con lo que no es un JPEG.
            imagen.draft("RGB", tuple(max(1, int(medida * escala)) for medida in imagen.size))
            if _pasa_del_tope(imagen, pixeles):
                raise ImagenDemasiadoGrande(*declarado)
        imagen.load()
        if derecha:
            ImageOps.exif_transpose(imagen, in_place=True)
    except ImagenIlegible:
        raise
    except Exception as error:  # PIL lanza de todo con un archivo dañado
        raise ImagenIlegible(str(error)) from error
    return imagen


def _pasa_del_tope(imagen: Image.Image, pixeles: int) -> bool:
    """¿Mide más de `pixeles`? En un modo que no es de los ligeros, más de `PIXELES_MAXIMOS`."""
    tope = pixeles if imagen.mode in _MODOS_LIGEROS else min(pixeles, PIXELES_MAXIMOS)
    return imagen.width * imagen.height > tope
