"""Exporta los diagramas de `docs/diagramas/fuentes/**/*.mmd` a `.svg`, `.png` y `.pdf` con
mermaid-cli.

    uv run python scripts/exportar_diagramas.py            # solo los que cambiaron
    uv run python scripts/exportar_diagramas.py --todo     # todos
    uv run python scripts/exportar_diagramas.py --solo general/flujo-general.mmd

Los exportados van a `docs/diagramas/exportados/` con la misma ruta que su fuente. Usa
`docs/diagramas/mermaid.json` y, si existe, `docs/diagramas/puppeteer.json`. Termina con código
distinto de 0 si algún diagrama no se exportó, y avisa cuando las fuentes y `catalogo.md` no
coinciden.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DIAGRAMAS = RAIZ / "docs" / "diagramas"
FUENTES = DIAGRAMAS / "fuentes"
EXPORTADOS = DIAGRAMAS / "exportados"
CATALOGO = DIAGRAMAS / "catalogo.md"
CONFIGURACION = DIAGRAMAS / "mermaid.json"
PUPPETEER = DIAGRAMAS / "puppeteer.json"
FORMATOS = (".svg", ".png", ".pdf")
# Del PNG y del PDF, en px; con `-s 2` el PNG mide hasta el doble.
LADO_MAYOR = "4000"

# La celda «Archivo» de cada fila del catálogo: `| 1 | `general/flujo-general.mmd` | ...`.
FILA_DEL_CATALOGO = re.compile(r"^\|\s*\d+\s*\|\s*`([^`]+\.mmd)`\s*\|")
# Renglones de la pila de JavaScript que mmdc agrega al error de sintaxis.
PILA_DE_MMDC = re.compile(r"^\s+at |\((https?|file):///?")


def main() -> int:
    # Windows escribe con la página de códigos local cuando la salida va a un tubo.
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(encoding="utf-8", line_buffering=True)
    argumentos = _argumentos()
    mmdc = shutil.which("mmdc")
    if mmdc is None:
        print(
            "No encontré mmdc (mermaid-cli) en el PATH. Instálalo con "
            "`npm install -g @mermaid-js/mermaid-cli` y verifica con `mmdc -V`.",
            file=sys.stderr,
        )
        return 2

    fuentes = sorted(FUENTES.rglob("*.mmd"))
    if argumentos.solo:
        elegida = _fuente(argumentos.solo)
        if elegida is None:
            print(
                f"No existe la fuente {argumentos.solo} dentro de {_relativa(FUENTES)}.",
                file=sys.stderr,
            )
            return 2
        por_exportar = [elegida]
    elif argumentos.todo:
        por_exportar = fuentes
    else:
        por_exportar = [f for f in fuentes if _desactualizada(f)]

    fallos = []
    for fuente in por_exportar:
        error = _exportar(mmdc, fuente)
        if error:
            fallos.append((fuente, error))

    exportados = len(por_exportar) - len(fallos)
    print(f"Exportados: {exportados} de {len(por_exportar)} ({len(fuentes)} fuentes en total).")
    for fuente, error in fallos:
        print(f"\nFALLÓ {_relativa(fuente)}:\n{error}", file=sys.stderr)

    _avisar_desajustes(fuentes)
    return 1 if fallos else 0


def _argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--todo", action="store_true", help="exporta todas las fuentes")
    grupo.add_argument(
        "--solo", metavar="ARCHIVO", help="exporta una sola fuente (ruta relativa a fuentes/)"
    )
    return parser.parse_args()


def _fuente(nombre: str) -> Path | None:
    """La fuente que nombra `--solo`: relativa a `fuentes/`, al repo o absoluta, siempre dentro
    de `fuentes/`."""
    for candidata in (FUENTES / nombre, RAIZ / nombre, Path(nombre)):
        ruta = candidata.resolve()
        if ruta.is_file() and ruta.suffix == ".mmd" and ruta.is_relative_to(FUENTES):
            return ruta
    return None


def _destino(fuente: Path, extension: str) -> Path:
    return (EXPORTADOS / fuente.relative_to(FUENTES)).with_suffix(extension)


def _desactualizada(fuente: Path) -> bool:
    for extension in FORMATOS:
        destino = _destino(fuente, extension)
        if not destino.exists() or fuente.stat().st_mtime > destino.stat().st_mtime:
            return True
    return False


def _exportar(mmdc: str, fuente: Path) -> str | None:
    """Exporta `fuente` en cada formato; devuelve el error de mmdc, o None si salió bien."""
    for extension in FORMATOS:
        destino = _destino(fuente, extension)
        destino.parent.mkdir(parents=True, exist_ok=True)
        orden = [mmdc, "-i", str(fuente), "-o", str(destino), "-c", str(CONFIGURACION)]
        orden += ["-b", "white", "-s", "2"]
        if extension in (".png", ".pdf"):
            # Sin tope, mmdc encoge el diagrama a 800 px de ancho y en uno grande el texto
            # queda ilegible.
            orden += ["--size", LADO_MAYOR]
        if PUPPETEER.exists():
            orden += ["-p", str(PUPPETEER)]
        resultado = subprocess.run(
            orden, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if resultado.returncode != 0:
            salida = (resultado.stderr or resultado.stdout).strip().splitlines()
            return "\n".join(r for r in salida if not PILA_DE_MMDC.search(r))
        print(f"  {_relativa(destino)}")
    return None


def _avisar_desajustes(fuentes: list[Path]) -> None:
    en_el_catalogo = _del_catalogo()
    en_disco = {f.relative_to(FUENTES).as_posix() for f in fuentes}
    for ruta in sorted(en_disco - en_el_catalogo):
        print(f"AVISO: fuentes/{ruta} no está en catalogo.md.", file=sys.stderr)
    for ruta in sorted(en_el_catalogo - en_disco):
        print(f"AVISO: catalogo.md lista {ruta}, pero no existe su .mmd.", file=sys.stderr)


def _del_catalogo() -> set[str]:
    if not CATALOGO.exists():
        print(f"AVISO: no existe {_relativa(CATALOGO)}.", file=sys.stderr)
        return set()
    filas = (FILA_DEL_CATALOGO.match(r) for r in CATALOGO.read_text("utf-8").splitlines())
    return {f.group(1) for f in filas if f}


def _relativa(ruta: Path) -> str:
    return ruta.relative_to(RAIZ).as_posix()


if __name__ == "__main__":
    sys.exit(main())
