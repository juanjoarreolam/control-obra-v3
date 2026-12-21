"""Lo que lleva datos reales o secretos (los respaldos de la base y de Opus, las e.firmas, los
ambientes locales) nunca se puede commitear por accidente."""

import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _git(*argumentos):
    return subprocess.run(
        ["git", *argumentos], cwd=RAIZ, capture_output=True, encoding="utf-8", check=False
    )


def _git_ignora(ruta):
    return _git("check-ignore", "--no-index", "--quiet", ruta).returncode == 0


@pytest.mark.parametrize(
    "ruta",
    [
        "control-obra-2026-10-15T090000Z.dump",  # el que se baja de R2 (docs/respaldos.md, A)
        "antes-de-restaurar.dump",  # el que se guarda antes de restaurar en Render (C)
        "respaldos/pitr.dump",  # en cualquier carpeta del repo
    ],
)
def test_git_ignora_los_respaldos_de_la_base(ruta):
    assert _git_ignora(ruta), f"git no ignora {ruta}: falta *.dump en .gitignore"


@pytest.mark.parametrize(
    "ruta",
    [
        "respaldo-de-opus.zip",  # el respaldo de Opus, como lo recibe importar_opus
        "presupuesto/respaldo.zip",  # en cualquier carpeta del repo
        "presupuestos-obras/obra.presupuesto.json.gz",
        "presupuestos-obras/catalogo.xlsx",  # la carpeta entera, traiga lo que traiga
        "efirmas/EMPRESA.cer",
        "efirmas/EMPRESA.key",
        ".env",
        ".env.local",
        ".env.produccion",
    ],
)
def test_git_ignora_los_presupuestos_las_efirmas_y_los_ambientes(ruta):
    assert _git_ignora(ruta), f"git no ignora {ruta}: revisa .gitignore"


@pytest.mark.parametrize(
    "ruta",
    [
        ".env.example",  # la plantilla del ambiente, sin secretos
        "cfdi/tests/xml/nuevo.xml",  # los XML inventados de las pruebas
        "compras/tests/plantilla.xlsx",
    ],
)
def test_git_no_ignora_lo_que_si_va_en_el_repo(ruta):
    assert not _git_ignora(ruta), f"git ignora {ruta}, que sí va en el repo"


def test_nada_de_lo_versionado_queda_ignorado():
    ignorados = _git("ls-files", "--cached", "--ignored", "--exclude-standard")

    assert ignorados.stdout.splitlines() == []
    assert ".env.example" in _git("ls-files").stdout.splitlines()  # control: sí lee el índice
