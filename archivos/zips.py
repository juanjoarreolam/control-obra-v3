"""Abrir un ZIP que alguien subió, con un tope a las entradas que trae.

    abrir(archivo, *, entradas=ENTRADAS_MAXIMAS) -> ZipFile   # DemasiadasEntradas, BadZipFile

Abrir un ZIP ya carga su directorio entero, unos cientos de bytes de memoria por entrada: un
archivo de pocos MB puede traer cientos de miles. Por eso lo que declara el final del ZIP (cuántas
entradas, y cuánto pesa su directorio) se revisa antes de abrirlo. La cuenta declarada puede no ser
la verdadera, así que ya abierto se cuentan otra vez. Lo que pesa descomprimido lo revisa quien lo
abre, con su propio tope.

Solo se abre el ZIP cuyas entradas vienen sin comprimir o con deflate, que es como los escriben
Excel y los programas que arman un ZIP. Las otras compresiones que conoce `zipfile` (bzip2 y
LZMA) piden más memoria al abrirse, y nada de lo que se sube a la app las usa.
"""

import zipfile

ENTRADAS_MAXIMAS = 1000
# Lo que pesa en el directorio una entrada son 46 bytes más su nombre y sus datos extra: esto
# deja lugar de sobra a los nombres largos.
_BYTES_POR_ENTRADA = 1024
_COMPRESIONES = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


class DemasiadasEntradas(zipfile.BadZipFile):
    """El ZIP trae más entradas de las que se admiten. Es un `BadZipFile`: a quien no le importa
    la razón le basta con atrapar ese."""


def abrir(archivo, *, entradas: int = ENTRADAS_MAXIMAS) -> zipfile.ZipFile:
    """El ZIP de `archivo` (abierto en binario), si trae a lo más `entradas`, contando carpetas,
    y todas vienen sin comprimir o con deflate; si no, `BadZipFile`."""
    # Es la misma función con que `ZipFile` lee el final del archivo (también el de ZIP64): lo que
    # se revisa aquí es lo que después se abre. No es pública; `archivos/tests/test_zips.py` avisa
    # si una versión de Python la cambia.
    final = zipfile._EndRecData(archivo)
    if final is not None:
        declaradas, peso = final[zipfile._ECD_ENTRIES_TOTAL], final[zipfile._ECD_SIZE]
        if declaradas > entradas or peso > entradas * _BYTES_POR_ENTRADA:
            raise DemasiadasEntradas(f"El ZIP declara {declaradas} entradas.")
    zip_ = zipfile.ZipFile(archivo)
    if len(zip_.infolist()) > entradas:
        zip_.close()
        raise DemasiadasEntradas(f"El ZIP trae {len(zip_.infolist())} entradas.")
    for entrada in zip_.infolist():
        if entrada.compress_type not in _COMPRESIONES:
            zip_.close()
            raise zipfile.BadZipFile(
                f"La entrada {entrada.filename} no viene sin comprimir ni con deflate."
            )
    return zip_
