"""Todo entero que manda el navegador, sea un pk o no: el pk en la dirección, en un campo o en el
nombre de un campo (`tenia-<pk>`), y los enteros que no son un pk (el paso del programa, los
decimales de una unidad, los tipos de recurso de la explosión, el número de versión de un
presupuesto, el % que tenía un renglón de la hoja de avance). El lector es uno solo y a todos les
pone el tope de un pk: el rango propio de un entero que no es un pk (de 0 a 10 decimales, los
pasos del programa) lo pregunta quien lo lee, después.

    entero(valor) -> int | None      # «12» → 12, « 007 » → 7; «²», «-1», «+1», «1e3», None → None
    enteros(valores) -> list[int]    # los de una lista que se leen, en su orden
    elegido(consulta, valor)         # el registro de la consulta con ese pk, o None

Es entero solo un texto de dígitos ASCII (0-9) que quepa en un pk (`PK_MAS_GRANDE`, el de un
`BigAutoField`), con o sin espacios alrededor, o un `int` ya leído en ese rango. Lo demás no es:
quien pregunta contesta con eso lo mismo que con un pk que no existe (404, ignorarlo o rechazar con
su mensaje). `str.isdigit` deja pasar «²», que `int` no lee, e `int` no lee más de 4,300 cifras:
las dos recetas daban error 500, y la guarda `tests/test_un_solo_lector_del_entero_enviado.py` no
las deja volver."""

import re

PK_MAS_GRANDE = 2**63 - 1  # el de un BigAutoField (`DEFAULT_AUTO_FIELD`): el tope de todo entero
_CIFRAS = re.compile(r"[0-9]+")


def entero(valor) -> int | None:
    """El entero que mandó el navegador, o None si no es uno de 0 a `PK_MAS_GRANDE`."""
    if isinstance(valor, int) and not isinstance(valor, bool):
        return valor if 0 <= valor <= PK_MAS_GRANDE else None
    if not isinstance(valor, str) or not _CIFRAS.fullmatch(texto := valor.strip()):
        return None
    cifras = texto.lstrip("0") or "0"
    if len(cifras) > len(str(PK_MAS_GRANDE)):  # antes de leerlo: `int` no lee más de 4,300 cifras
        return None
    leido = int(cifras)
    return leido if leido <= PK_MAS_GRANDE else None


def enteros(valores) -> list[int]:
    """Los enteros de una lista (`request.GET.getlist`), en su orden; lo que no es uno se
    ignora."""
    return [leido for valor in valores if (leido := entero(valor)) is not None]


def elegido(consulta, valor):
    """El registro de `consulta` (un QuerySet) con el pk que mandó el navegador; None si no está
    en ella o si el pk no se lee, y entonces sin consultar."""
    pk = entero(valor)
    return None if pk is None else consulta.filter(pk=pk).first()
