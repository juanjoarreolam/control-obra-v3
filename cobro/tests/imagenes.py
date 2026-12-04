"""Imágenes y PDF inventados para las pruebas del PDF de la estimación al cliente: fotos, planos
y firmas que se generan en memoria (nunca los del cliente). `png` y `tamanos_de_imagenes` viven
en `tests.imagenes`, que comparte compras."""

import io

import pypdf
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfgen import canvas

from tests.imagenes import png as png
from tests.imagenes import tamanos_de_imagenes as tamanos_de_imagenes


def plano_png(semilla: int = 0, ancho: int = 3000, alto: int = 2000) -> bytes:
    """Un plano de conjunto a resolución de impresión: fondo blanco, lotes en retícula."""
    imagen = Image.new("RGB", (ancho, alto), "white")
    dibujo = ImageDraw.Draw(imagen)
    paso = 120 + semilla
    for x in range(40, ancho - 40, paso):
        for y in range(40, alto - 40, paso):
            dibujo.rectangle((x, y, x + paso - 20, y + paso - 20), outline="black", width=2)
    dibujo.text((60, 10), f"PLANO {semilla}", fill="black")
    salida = io.BytesIO()
    imagen.save(salida, "PNG")
    return salida.getvalue()


def foto(semilla: int = 0, ancho: int = 800, alto: int = 600, calidad: int = 85) -> bytes:
    """Una foto JPEG con textura (degradado y ruido)."""
    chico = (max(ancho // 16, 1), max(alto // 16, 1))
    ruido = Image.effect_noise(chico, 80).convert("L")
    base = Image.merge(
        "RGB",
        [
            Image.linear_gradient("L").rotate(semilla * 37).resize(chico),
            ruido,
            ruido.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        ],
    ).resize((ancho, alto), Image.Resampling.BICUBIC)
    textura = (
        Image.effect_noise((ancho // 12, alto // 12), 50)
        .convert("RGB")
        .resize((ancho, alto), Image.Resampling.BILINEAR)
    )
    salida = io.BytesIO()
    Image.blend(base, textura, 0.6).save(salida, "JPEG", quality=calidad)
    return salida.getvalue()


def foto_de_celular(semilla: int = 0) -> bytes:
    """Una foto de 12 MP como las de un celular: de 3 MB o más."""
    return foto(semilla, 4000, 3000, calidad=97)


def plano_pdf(texto: str) -> bytes:
    """Un plano de conjunto en PDF (vectorial) con `texto` escrito."""
    salida = io.BytesIO()
    lienzo = canvas.Canvas(salida, pagesize=landscape(letter))
    lienzo.setFont("Helvetica-Bold", 28)
    lienzo.drawString(72, 300, texto)
    lienzo.rect(36, 36, 720, 540)
    lienzo.showPage()
    lienzo.save()
    return salida.getvalue()


def paginas(pdf: bytes) -> list[str]:
    """El texto de cada página, renglón por renglón como se ve (las celdas de un renglón de
    tabla quedan en una línea, separadas por un espacio)."""
    return [
        "\n".join(
            " ".join(linea.split())
            for linea in pagina.extract_text(extraction_mode="layout").splitlines()
            if linea.strip()
        )
        for pagina in pypdf.PdfReader(io.BytesIO(pdf)).pages
    ]
