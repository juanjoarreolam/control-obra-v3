"""Imágenes inventadas y lo que un PDF dibuja de ellas, para las pruebas de cualquier app: las
firmas y fotos de la estimación al cliente (cobro) y el logo de la empresa y la firma de
autorización de la obra (compras).
Viven en la raíz de las pruebas porque compras no puede importar las de cobro (capas).

    png(ancho, alto, color=..., transparente=False) -> bytes
    jpeg(ancho, alto, de_lado=False, segunda=None) -> bytes   # segunda=(ancho, alto): MPO
    tamanos_de_imagenes(pdf) -> [[(ancho, alto)]]   # por página, en píxeles
"""

import io

import pypdf
from PIL import Image, ImageDraw


def png(ancho: int, alto: int, color=(40, 90, 160), *, transparente=False) -> bytes:
    """Un PNG de un color (con un recuadro para que no sea plano); con `transparente`, RGBA con
    fondo transparente, como una imagen de firma."""
    modo, fondo = ("RGBA", (0, 0, 0, 0)) if transparente else ("RGB", (255, 255, 255))
    imagen = Image.new(modo, (ancho, alto), fondo)
    dibujo = ImageDraw.Draw(imagen)
    dibujo.rectangle((ancho // 8, alto // 8, ancho * 7 // 8, alto * 7 // 8), outline=color, width=3)
    dibujo.line((0, 0, ancho, alto), fill=color, width=3)
    salida = io.BytesIO()
    imagen.save(salida, "PNG")
    return salida.getvalue()


def jpeg(ancho: int, alto: int, *, de_lado=False, segunda=None) -> bytes:
    """Un JPEG con un degradado, como un logo escaneado. Con `de_lado`, como lo guarda una cámara
    girada: `ancho` × `alto` con la orientación EXIF 6, así que derecho se ve de `alto` ×
    `ancho`. Con `segunda` (ancho, alto), trae dentro una segunda imagen de ese tamaño, como la
    de profundidad que guardan algunos celulares en modo retrato: Pillow la lee como «MPO»."""
    imagen = Image.linear_gradient("L").resize((ancho, alto)).convert("RGB")
    opciones = {}
    if de_lado:
        opciones["exif"] = Image.Exif()
        opciones["exif"][0x0112] = 6  # Orientation: girarla 90° a la derecha para verla derecha
    if segunda:
        opciones["save_all"] = True
        opciones["append_images"] = [Image.new("RGB", segunda, (90, 90, 90))]
    salida = io.BytesIO()
    imagen.save(salida, "MPO" if segunda else "JPEG", quality=85, **opciones)
    return salida.getvalue()


def tamanos_de_imagenes(pdf: bytes) -> list[list[tuple[int, int]]]:
    """Por página, el tamaño en píxeles de cada imagen que dibuja (una vez cada una)."""
    resultado = []
    for pagina in pypdf.PdfReader(io.BytesIO(pdf)).pages:
        tamanos = []
        recursos = pagina.get("/Resources") or {}
        objetos = recursos.get("/XObject") or {}
        for nombre in objetos:
            objeto = objetos[nombre].get_object()
            if objeto.get("/Subtype") == "/Image":
                tamanos.append((int(objeto["/Width"]), int(objeto["/Height"])))
        resultado.append(tamanos)
    return resultado
