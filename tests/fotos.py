"""Fotos subidas como lo haría el navegador, para las pruebas de cualquier app: al bucket en
memoria, el fixture `archivos_en_memoria` del `conftest.py` de la raíz. Cada llamada es una foto
distinta, con su propia ficha.

    foto_subida(archivos_en_memoria, prefijo, contenido) -> ficha     # con `archivos.subida`
    subida_por_la_pantalla(client, url, archivos_en_memoria, contenido) -> ficha
        # pide la subida a la URL de la pantalla (`archivos.pantallas.subida`), como
        # static/js/subir-foto.js
"""

import json

import archivos
from archivos.memoria import ORIGEN


def foto_subida(archivos_en_memoria, prefijo: str, contenido: bytes) -> str:
    """Pide la subida de una foto con `prefijo`, la sube al bucket y se queda con la ficha."""
    subida = archivos.subida(prefijo, "image/jpeg", len(contenido))
    archivos_en_memoria.subir(subida.url, contenido, subida.cabeceras)
    return subida.ficha


def subida_por_la_pantalla(client, url: str, archivos_en_memoria, contenido: bytes) -> str:
    """Lo que hace el navegador con la sesión de `client`: pide la subida a `url` (la
    `data-subida` del formulario), sube la foto al bucket y devuelve la ficha."""
    respuesta = client.post(url, {"tipo": "image/jpeg", "tamano": len(contenido)})
    assert respuesta.status_code == 200
    subida = json.loads(respuesta.content)
    archivos_en_memoria.subir(subida["url"], contenido, subida["cabeceras"])
    assert subida["ver"].startswith(f"{ORIGEN}/")
    return subida["ficha"]
