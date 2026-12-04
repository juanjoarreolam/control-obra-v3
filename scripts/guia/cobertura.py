"""Qué pantallas de la app no están en la guía.

    uv run --with playwright python scripts/guia/cobertura.py [--todo]

Compara las rutas de la app (por vista, con su espacio de nombres) contra las URL de las tomas de
`capturas.py` y lista las que ninguna toma cubre, por app. Las acciones que solo reciben un POST
(quitar, enviar, autorizar…) se cuentan aparte: no son pantallas. Necesita la base demo
sembrada (`capturas.tomas()` lee sus pk) con `POSTGRES_DB` apuntando a ella.
"""

import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import capturas
from django.urls import URLPattern, URLResolver, get_resolver, resolve

ACCION = re.compile(
    r"(subida|quitar|cancelar|rechazar|autorizar|enviar|descartar|abrir|cerrar|guardar|emitir|"
    r"borrar|eliminar|desligar|reemplazar|leidos|aceptar|ajustar|salir)",
)
SIN_PANTALLA = {"admin", "salud", "inicio"}


def rutas(patrones=None, prefijo="", espacio=""):
    patrones = patrones if patrones is not None else get_resolver().url_patterns
    for patron in patrones:
        texto = prefijo + str(patron.pattern)
        if isinstance(patron, URLResolver):
            nuevo = f"{espacio}{patron.namespace}:" if patron.namespace else espacio
            yield from rutas(patron.url_patterns, texto, nuevo)
        elif isinstance(patron, URLPattern) and patron.name:
            yield f"{espacio}{patron.name}", texto


def main() -> None:
    cubiertas = set()
    for toma in capturas.tomas():
        ruta = toma.url.split("#")[0].split("?")[0]
        try:
            cubiertas.add(resolve(ruta).view_name)
        except Exception:
            print(f"! la toma {toma.flujo}/{toma.clave} apunta a una ruta que no existe: {ruta}")
    sin_cubrir: dict[str, list[tuple[str, str]]] = defaultdict(list)
    acciones: dict[str, int] = defaultdict(int)
    total = 0
    for nombre, ruta in rutas():
        app = nombre.split(":")[0] if ":" in nombre else "(raíz)"
        if app in SIN_PANTALLA or nombre in cubiertas:
            continue
        total += 1
        if ACCION.search(nombre) and "--todo" not in sys.argv:
            acciones[app] += 1
        else:
            sin_cubrir[app].append((nombre, ruta))
    print(f"Pantallas cubiertas: {len(cubiertas)}. Sin cubrir: {total}.\n")
    for app, lista in sorted(sin_cubrir.items()):
        print(
            f"{app} ({len(lista)} sin cubrir"
            + (f", {acciones[app]} acciones" if acciones[app] else "")
            + ")"
        )
        for nombre, ruta in lista:
            print(f"   {nombre:45s} /{ruta}")
    if acciones and "--todo" not in sys.argv:
        print(
            "\nSolo acciones (POST), sin pantalla propia: "
            + ", ".join(f"{app} {n}" for app, n in sorted(acciones.items()))
        )


if __name__ == "__main__":
    main()
