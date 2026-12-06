"""El logo de una empresa y la firma de autorización de una obra, subidos como los subiría el
navegador al bucket en memoria (fixture `archivos_en_memoria`) para las pruebas de compras, y la
firma que guardan la obra y el pedido.

    subir(archivos_en_memoria, prefijo, datos, tipo="image/png", formato=...) -> ficha
    con_logo(archivos_en_memoria, quien, empresa, datos)      # `empresas.poner_logo`
    con_firma(archivos_en_memoria, quien, obra, datos, *, cargo, nombre="", tipo="image/png")
                                                              # `firmas_de_autorizacion.guardar`
    firma_de(obra) -> (imagen, cargo, nombre)                 # la guardada; vacía si no tiene
    firma_del(pedido) -> (imagen, cargo, nombre)              # la que tomó al emitirse, releída
"""

import archivos
from compras import empresas, firmas_de_autorizacion
from compras.models import CAMPOS_DE_LA_FIRMA, FirmaDeAutorizacion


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
    archivos_en_memoria, quien, obra, datos: bytes, *, cargo: str, nombre="", tipo="image/png"
) -> tuple[str, str, str]:
    """Le guarda a la obra esa firma; devuelve la que quedó (`firma_de`)."""
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(obra), datos, tipo)
    firmas_de_autorizacion.guardar(quien, obra, cargo=cargo, nombre=nombre, ficha=ficha)
    return firma_de(obra)


def firma_de(obra) -> tuple[str, str, str]:
    """La imagen, el cargo y el nombre de la firma guardada de la obra; vacíos si no tiene fila."""
    fila = FirmaDeAutorizacion.objects.filter(obra=obra).first()
    return _la_firma(fila) if fila else ("", "", "")


def firma_del(pedido) -> tuple[str, str, str]:
    """La imagen, el cargo y el nombre de la firma que el pedido tomó al emitirse."""
    pedido.refresh_from_db()
    return _la_firma(pedido)


def _la_firma(registro) -> tuple[str, str, str]:
    return tuple(getattr(registro, campo) for campo in CAMPOS_DE_LA_FIRMA)
