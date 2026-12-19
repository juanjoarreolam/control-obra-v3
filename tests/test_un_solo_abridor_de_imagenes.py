"""Una imagen que alguien subió la decodifica una sola función, `compras.imagenes.abrir`, que
revisa su formato y sus píxeles con lo que declara el archivo, antes de decodificarla. Un
`Image.open` suelto en otro módulo se queda sin esos dos topes, que cuidan la memoria del servidor.

La guarda recorre el código de producción con el recorrido común (`tests/recorrido.py`). No ve
`scripts/`, que no corre en el servidor y abre las capturas que él mismo toma, ni lo que
ReportLab decodifica al dibujar un archivo: eso ya pasó por `abrir`."""

import re
from pathlib import Path

from tests.recorrido import archivos

RAIZ = Path(__file__).resolve().parent.parent
EL_ABRIDOR = "compras/imagenes.py"
# Lo oculto (`.claude`, `.venv`, `.git`) y `node_modules` los poda el recorrido común.
_FUERA = {"tests", "migrations", "scripts", "docs", "staticfiles"}

# `Image.open(…)`, también como `PIL.Image.open`, o `open` importado de `PIL.Image`.
_ABRE = re.compile(r"\bImage\s*\.\s*open\b|from\s+PIL\.Image\s+import\b[^\n]*\bopen\b")


def abre_por_su_cuenta(relativo: str, codigo: str) -> list[str]:
    """Cada línea de `codigo` que abre una imagen con Pillow, fuera del abridor común."""
    if relativo == EL_ABRIDOR:
        return []
    return [
        f"{relativo}:{numero}: abre una imagen con Pillow (usa compras.imagenes.abrir)"
        for numero, linea in enumerate(codigo.splitlines(), start=1)
        if _ABRE.search(linea.partition("#")[0])
    ]


def test_ningun_modulo_abre_una_imagen_por_su_cuenta():
    revisados, hallados = set(), []
    for ruta in archivos("*.py", _FUERA):
        relativo = ruta.relative_to(RAIZ).as_posix()
        revisados.add(relativo)
        hallados += abre_por_su_cuenta(relativo, ruta.read_text(encoding="utf-8"))

    assert hallados == [], "\n".join(hallados)
    # Control: sí revisó los módulos que dibujan imágenes, y el abridor sí abre con Pillow.
    assert {EL_ABRIDOR, "cobro/pdf.py", "compras/pdf.py"} <= revisados
    abridor = (RAIZ / EL_ABRIDOR).read_text(encoding="utf-8")
    assert abre_por_su_cuenta("compras/otro.py", abridor) != []


def test_la_guarda_ve_cada_manera_de_abrir_una_imagen_con_pillow():
    codigo = """
from PIL import Image
from PIL.Image import new, open

def foto(datos):
    imagen = Image.open(io.BytesIO(datos))
    otra = PIL.Image.open(ruta)
    return imagen, otra
"""
    por_su_cuenta = "abre una imagen con Pillow (usa compras.imagenes.abrir)"
    assert abre_por_su_cuenta("cobro/ejemplo.py", codigo) == [
        f"cobro/ejemplo.py:{linea}: {por_su_cuenta}" for linea in (3, 6, 7)
    ]

    legitimo = """
from PIL import Image
from compras import imagenes

def foto(datos, ruta):
    imagen = imagenes.abrir(datos, formatos=imagenes.FORMATOS_DE_FOTO)
    imagen.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    with open(ruta, "wb") as salida:  # no es Image.open
        imagen.save(salida, "JPEG")
    return Image.new("RGB", (10, 10))
"""
    assert abre_por_su_cuenta("cobro/ejemplo.py", legitimo) == []
    assert abre_por_su_cuenta(EL_ABRIDOR, codigo) == []
