"""«Recordar» corre al iniciar la sesión del administrador con `pythonw.exe -m sat recordar`, desde
su clon de trabajo: si algo no importa en ese clon, muere sin ventana ni traza y el cuadro, el
único aviso de que el script anda mal, no sale. Por eso lee el estado solo con la biblioteca
estándar y `sat.aviso`, sin el resto del script ni sus dependencias.

Aquí corre en otro proceso, como `python -m sat recordar <estado>`, con `defusedxml` y `satcfdi`
bloqueados como en un `.venv` que no los trae, y con el cuadro de Windows simulado."""

import json
import subprocess
import sys
from pathlib import Path

from django.conf import settings

RAIZ = Path(settings.BASE_DIR)
EJEMPLO = RAIZ / "sat" / "estado-de-ejemplo.json"  # el que el asistente prueba al instalar

# En el otro proceso: `python -m sat recordar <estado>` con lo de fuera bloqueado y el cuadro de
# Windows simulado. Imprime los cuadros que salieron, lo que importó «recordar» y su código.
RECORDAR = """
import ctypes, json, runpy, sys, types

for bloqueado in ("defusedxml", "satcfdi"):
    sys.modules[bloqueado] = None  # importarlo es ImportError, como en un .venv sin él
mostrados = []

def message_box(ventana, texto, titulo, estilo):
    mostrados.append([titulo, texto])
    return 1

ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=message_box))
antes = set(sys.modules)
sys.argv = ["python -m sat", "recordar", sys.argv[1]]
try:
    runpy.run_module("sat", run_name="__main__")
    codigo = None
except SystemExit as salida:
    codigo = salida.code
print(json.dumps({
    "mostrados": mostrados,
    "importados": sorted(set(sys.modules) - antes),
    "codigo": codigo,
}))
"""


def _recordar(estado: Path) -> dict:
    corrida = subprocess.run(
        [sys.executable, "-c", RECORDAR, str(estado)],
        cwd=RAIZ,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert corrida.returncode == 0, corrida.stderr
    return json.loads(corrida.stdout)


def _fuera_de_la_biblioteca_estandar(importados: list[str]) -> list[str]:
    return [
        nombre
        for nombre in importados
        if nombre.split(".")[0] not in sys.stdlib_module_names
        and nombre not in {"sat", "sat.aviso"}
    ]


def test_recordar_muestra_el_cuadro_sin_las_dependencias_del_script():
    salida = _recordar(EJEMPLO)

    assert salida["mostrados"] == [
        [
            "Revisa el script de facturas del SAT",
            "Corrida del 2026-11-10 a las 02:17.\n"
            "\n"
            "PRUEBA: este es el cuadro de prueba del asistente de instalación: «recordar» corre "
            "desde tu clon. Ciérralo para seguir.",
        ]
    ]
    assert salida["codigo"] == 0
    assert _fuera_de_la_biblioteca_estandar(salida["importados"]) == []
    # Control: «recordar» sí corrió el script desde este clon.
    assert "sat.aviso" in salida["importados"]


def test_sin_nada_que_avisar_recordar_no_muestra_cuadro(tmp_path):
    estado = json.loads(EJEMPLO.read_text(encoding="utf-8"))
    estado["empresas"]["PRUEBA"]["efirma_inservible"] = False
    sin_avisos = tmp_path / "estado.json"
    sin_avisos.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")

    salida = _recordar(sin_avisos)

    assert salida["mostrados"] == []
    assert salida["codigo"] == 0
    assert "sat.aviso" in salida["importados"]
