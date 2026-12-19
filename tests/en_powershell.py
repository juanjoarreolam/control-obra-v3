"""Correr en las pruebas funciones sueltas de los guiones de PowerShell de `scripts/`. En una
máquina sin PowerShell, la prueba se salta."""

import shutil
import subprocess
from pathlib import Path

import pytest


def funcion_de_powershell(texto: str, nombre: str) -> str:
    """Una función de un guion de PowerShell, entera, para correrla suelta."""
    inicio = texto.index(f"\nfunction {nombre}") + 1
    return texto[inicio : texto.index("\n}\n", inicio) + 3]


def correr_en_powershell(carpeta: Path, *partes: str) -> subprocess.CompletedProcess:
    """Corre `partes`, una tras otra, como un solo guion escrito en `carpeta`."""
    powershell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if powershell is None:
        pytest.skip("no hay PowerShell")
    guion = carpeta / "guion.ps1"
    # Con BOM: Windows PowerShell 5.1 lee sin él los acentos como ANSI.
    guion.write_text("\n".join(partes), encoding="utf-8-sig")
    return subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", guion],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
