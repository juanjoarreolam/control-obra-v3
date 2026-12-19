"""`scripts/postgres-de-pruebas.ps1` compara el zip de Postgres con la huella que guarda el repo
antes de descomprimirlo."""

import hashlib
import re
from pathlib import Path

import pytest
from django.conf import settings

from tests.en_powershell import correr_en_powershell, funcion_de_powershell

GUION = Path(settings.BASE_DIR) / "scripts" / "postgres-de-pruebas.ps1"


@pytest.mark.parametrize(
    ("contenido", "sigue"), [("el zip de Postgres", True), ("otro zip", False)]
)
def test_un_zip_con_otra_huella_detiene_la_instalacion(tmp_path, contenido, sigue):
    zip_bajado = tmp_path / "postgres.zip"
    zip_bajado.write_text(contenido, encoding="utf-8")
    huella = hashlib.sha256(b"el zip de Postgres").hexdigest()

    resultado = correr_en_powershell(
        tmp_path,
        "$ErrorActionPreference = 'Stop'",
        funcion_de_powershell(GUION.read_text(encoding="utf-8-sig"), "Exigir-Huella"),
        f"Exigir-Huella '{zip_bajado}' '{huella}'",
        "Write-Host 'descomprime'",
    )

    assert ("descomprime" in resultado.stdout) is sigue, resultado.stdout + resultado.stderr
    assert (resultado.returncode == 0) is sigue


def test_instalar_compara_siempre_antes_de_descomprimir():
    texto = GUION.read_text(encoding="utf-8-sig")
    instalar = texto[texto.index("\n  'instalar' {") :]

    assert re.search(r"^\$HUELLA = '[0-9a-f]{64}'$", texto, re.MULTILINE)
    assert instalar.index("\n    Exigir-Huella $Zip $HUELLA\n") < instalar.index("tar.exe")
