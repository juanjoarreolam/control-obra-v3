"""Correr en las pruebas un guion de bash de `scripts/`, o funciones sueltas de uno, con dobles de
los programas que llama: cada doble es un guion de bash que va primero en el PATH."""

import os
import shutil
import subprocess
from pathlib import Path


def _bash() -> str:
    """El bash de los guiones. En Windows, el de Git: el que Windows encuentra primero es el de
    WSL, que no ve los mismos programas ni las mismas rutas."""
    if os.name != "nt":
        return shutil.which("bash")
    de_git = subprocess.run(
        ["git", "--exec-path"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return str(Path(de_git).parents[2] / "usr" / "bin" / "bash.exe")


def correr_en_bash(
    *argumentos: str, dobles: dict[str, str], carpeta: Path, entrada: str = "", cwd=None, **ambiente
) -> subprocess.CompletedProcess:
    """Corre `bash argumentos…` con `entrada` en el teclado. `carpeta` es donde se escriben los
    dobles ({programa: su guion}); la salida junta la normal y la de errores."""
    bash = _bash()
    carpeta.mkdir(exist_ok=True)
    for programa, guion in dobles.items():
        ruta = carpeta / programa
        ruta.write_text(f"#!/usr/bin/env bash\n{guion}\n", encoding="utf-8", newline="\n")
        ruta.chmod(0o755)
    caminos = [str(carpeta), str(Path(bash).parent), os.environ["PATH"]]
    return subprocess.run(
        [bash, *argumentos],
        input=entrada.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=cwd,
        env={**os.environ, **ambiente, "PATH": os.pathsep.join(caminos)},
        timeout=60,
        check=False,
    )


def funcion_de_bash(texto: str, nombre: str) -> str:
    """Una función de un guion de bash, entera, para correrla suelta."""
    inicio = texto.index(f"\n{nombre}() {{\n") + 1
    return texto[inicio : texto.index("\n}\n", inicio) + 3]
