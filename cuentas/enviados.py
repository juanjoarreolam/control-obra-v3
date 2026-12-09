"""El entero que manda el navegador: un pk en la dirección, en un campo o en el nombre de un
campo (`tenia-<pk>`), y lo que se lee igual (un paso, los decimales de un campo).

    entero(valor) -> int | None      # «12» → 12, « 007 » → 7; «²», «-1», «1e3», None → None
    enteros(valores) -> list[int]    # los de una lista que se leen, en su orden

Es entero solo un texto de dígitos ASCII (0-9) que quepa en un pk (`MAYOR`, el de un
`BigAutoField`), con o sin espacios alrededor, o un `int` ya leído en ese rango. Lo demás no
es: quien pregunta contesta con eso lo mismo que con un pk que no existe (404, ignorarlo o
rechazar con su mensaje). `str.isdigit` deja pasar «²», que `int` no lee, e `int` no lee
más de 4,300 cifras: las dos recetas daban error 500, y la guarda
`tests/test_un_solo_lector_del_entero_enviado.py` no las deja volver."""

import re

MAYOR = 2**63 - 1  # el pk más grande: el de un BigAutoField (`DEFAULT_AUTO_FIELD`)
_CIFRAS = re.compile(r"[0-9]+")


def entero(valor) -> int | None:
    """El entero que mandó el navegador, o None si no es uno que quepa en un pk."""
    if isinstance(valor, int) and not isinstance(valor, bool):
        return valor if 0 <= valor <= MAYOR else None
    if not isinstance(valor, str) or not _CIFRAS.fullmatch(texto := valor.strip()):
        return None
    cifras = texto.lstrip("0") or "0"
    if len(cifras) > len(str(MAYOR)):  # antes de leerlo: `int` no lee más de 4,300 cifras
        return None
    leido = int(cifras)
    return leido if leido <= MAYOR else None


def enteros(valores) -> list[int]:
    """Los enteros de una lista (`request.GET.getlist`), en su orden; lo que no es uno se
    ignora."""
    return [leido for valor in valores if (leido := entero(valor)) is not None]
