"""El recorrido de las guardas que leen todo el repo. Baja por las carpetas del código y poda al
bajar, sin listar lo que tienen, las ocultas (`.claude` guarda los worktrees de los agentes, copias
del repo en otras ramas; `.git`, `.venv`) y `node_modules`: en la copia principal son cientos de
miles de archivos, que `RAIZ.rglob` enumeraría para descartarlos después. Cada guarda dice además
qué no cuenta para ella (`fuera`); esas listas son distintas a propósito.

`tests/test_recorrido.py` vigila que ninguna guarda vuelva a bajar con `RAIZ.rglob`."""

import fnmatch
import os
from collections.abc import Iterable
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

_SIEMPRE_FUERA = {"node_modules"}


def archivos(patron: str, fuera: Iterable[str] = (), raiz: Path = RAIZ) -> list[Path]:
    """Los archivos de `raiz` cuyo nombre casa con `patron` (`"*.py"`), en orden. Una carpeta
    de `fuera` se poda por su nombre a cualquier profundidad (`"migrations"`) o, con `/` al
    frente, solo la de la raíz (`"/presupuesto"`), como en `.gitignore`."""
    fuera = set(fuera)
    en_la_raiz = {nombre[1:] for nombre in fuera if nombre.startswith("/")}
    en_todas = fuera - {f"/{nombre}" for nombre in en_la_raiz} | _SIEMPRE_FUERA
    hallados = []
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        podadas = en_todas | en_la_raiz if Path(carpeta) == raiz else en_todas
        subcarpetas[:] = [c for c in subcarpetas if not c.startswith(".") and c not in podadas]
        hallados += [Path(carpeta) / n for n in nombres if fnmatch.fnmatch(n, patron)]
    return sorted(hallados)
