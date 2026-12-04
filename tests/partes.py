"""El reparto de la suite en partes del CI: la opción `--parte K/N`, un plugin de pytest que
registra `conftest.py`.

Cada job del CI corre una parte de lo que quedó elegido después de `-m` y `-k`. Una parte lleva
archivos completos, para que las fixtures de módulo se armen una vez y `--dist loadfile` mande el
archivo entero a un proceso. Se reparten por número de pruebas: el archivo con más va a la parte
que lleva menos. El orden es fijo (desempate por nombre de archivo y por número de parte), sin
`hash()`, que cambia en cada proceso: cada proceso de xdist colecta y reparte por su cuenta, y
todos deben llegar a la misma parte.

Si lo elegido tiene menos archivos que partes, sobran partes vacías: pytest las termina con «no
tests collected» y código 5, y su job del CI sale en rojo sin una prueba roja. N no debe pasar del
número de archivos de lo que elige su `-m`.
"""

import argparse
import re
from collections import Counter
from collections.abc import Mapping

import pytest

_K_DE_N = re.compile(r"(\d+)/(\d+)")


def leer_parte(texto: str) -> tuple[int, int]:
    """`"2/4"` es `(2, 4)`: la parte 2 de 4. `ValueError` si no es K/N con K entre 1 y N."""
    encontrado = _K_DE_N.fullmatch(texto.strip())
    if not encontrado:
        raise ValueError(f"se espera K/N (la parte K de N, como 2/4), no «{texto}»")
    k, n = int(encontrado[1]), int(encontrado[2])
    if not 1 <= k <= n:
        raise ValueError(f"«{texto}»: K/N lleva K entre 1 y N")
    return k, n


def repartir(conteos: Mapping[str, int], partes: int) -> list[set[str]]:
    """Los archivos de cada parte (la 1 primero), dado cuántas pruebas elegidas lleva cada uno."""
    cargas = [0] * partes
    reparto: list[set[str]] = [set() for _ in range(partes)]
    for archivo in sorted(conteos, key=lambda archivo: (-conteos[archivo], archivo)):
        menor = min(range(partes), key=lambda i: (cargas[i], i))
        cargas[menor] += conteos[archivo]
        reparto[menor].add(archivo)
    return reparto


def pytest_addoption(parser):
    parser.addoption(
        "--parte",
        type=_parte,
        metavar="K/N",
        help="corre solo la parte K de N de lo elegido con -m y -k, por archivos completos "
        "(tests/partes.py): cada job del CI corre una",
    )


def _parte(texto: str) -> tuple[int, int]:
    try:
        return leer_parte(texto)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Con `--parte K/N`, deja la parte K de lo que quedó después de `-m` y `-k` (y de lo que
    quitan los conftest de cada app): por eso va al último. Lo demás sale como deselected."""
    parte = config.getoption("parte")
    if parte is None:
        return
    k, n = parte
    mia = repartir(Counter(_archivo(item) for item in items), n)[k - 1]
    fuera = [item for item in items if _archivo(item) not in mia]
    if fuera:
        config.hook.pytest_deselected(items=fuera)
        items[:] = [item for item in items if _archivo(item) in mia]


def _archivo(item) -> str:
    return item.nodeid.split("::", 1)[0]
