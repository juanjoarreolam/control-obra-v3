"""Un respaldo de la base (`*.dump`, con datos reales) nunca se puede commitear por accidente."""

import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "ruta",
    [
        "control-obra-2026-10-15T090000Z.dump",  # el que se baja de R2 (docs/respaldos.md, A)
        "antes-de-restaurar.dump",  # el que se guarda antes de restaurar en Render (C)
        "respaldos/pitr.dump",  # en cualquier carpeta del repo
    ],
)
def test_git_ignora_los_respaldos_de_la_base(ruta):
    resultado = subprocess.run(
        ["git", "check-ignore", "--no-index", "--quiet", ruta], cwd=RAIZ, check=False
    )

    assert resultado.returncode == 0, f"git no ignora {ruta}: falta *.dump en .gitignore"
