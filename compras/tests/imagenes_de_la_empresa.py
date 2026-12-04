"""El logo y la firma de autorización de una empresa, subidos como los subiría el navegador al
bucket en memoria (fixture `archivos_en_memoria`) para las pruebas de compras.

    subir(archivos_en_memoria, prefijo, datos, tipo="image/png", formato=...) -> ficha
    con_logo(archivos_en_memoria, quien, empresa, datos)          # `empresas.poner_logo`
    con_firma(archivos_en_memoria, quien, empresa, datos, *, cargo, nombre="", tipo="image/png")
"""

import archivos
from compras import empresas


def subir(archivos_en_memoria, prefijo, datos: bytes, tipo="image/png", formato=None) -> str:
    """Lo que hace el navegador: pide la subida, la sube al bucket y se queda con la ficha."""
    subida = archivos.subida(prefijo, tipo, len(datos), formato=formato or archivos.FIRMAS)
    archivos_en_memoria.subir(subida.url, datos, subida.cabeceras)
    return subida.ficha


def con_logo(archivos_en_memoria, quien, empresa, datos: bytes, tipo="image/png"):
    ficha = subir(
        archivos_en_memoria, empresas.prefijo_del_logo(empresa), datos, tipo, empresas.LOGOS
    )
    empresas.poner_logo(quien, empresa, ficha)
    empresa.refresh_from_db()
    return empresa


def con_firma(
    archivos_en_memoria, quien, empresa, datos: bytes, *, cargo: str, nombre="", tipo="image/png"
):
    ficha = subir(archivos_en_memoria, empresas.prefijo_de_la_firma(empresa), datos, tipo)
    empresas.guardar_firma(quien, empresa, cargo=cargo, nombre=nombre, ficha=ficha)
    empresa.refresh_from_db()
    return empresa
