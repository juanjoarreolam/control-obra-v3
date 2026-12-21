"""El CI de `.github/workflows/ci.yml`, corrido en la máquina local.

Desde el 18 nov 2026 el repo se quedó sin minutos de GitHub Actions: este script corre los pasos de
los jobs `lint`, `pruebas` y `navegador`, en ese orden y en serie, y se detiene en el primero que
falla (en GitHub, las partes de `pruebas` y `navegador` corren a la vez después de `lint`, y una
roja no detiene a las demás). Las diferencias con el CI son las de la suite local: el Postgres
nativo del `.env` (POSTGRES_PRUEBAS_PORT, con su usuario sin superusuario POSTGRES_PRUEBAS_USER y
POSTGRES_PRUEBAS_PASSWORD; ver `scripts/postgres-de-pruebas.ps1`), `-n 8` en lugar
de `-n auto` (también en las de navegador, que en el CI van sin `-n`), `--reuse-db` y una sola
pasada: en las máquinas de GitHub cada job de pruebas va en partes (`--parte K/N`), cada una en su
máquina; aquí corre todo junto.

    uv run python scripts/ci_local.py                  # todo, con el job de navegador
    uv run python scripts/ci_local.py --sin-navegador  # sin el job de navegador
    uv run python scripts/ci_local.py --create-db      # si la base de pruebas llega sin roles
    uv run python scripts/ci_local.py --solo-lint      # lo de una PR borrador, sin las pruebas

Una suite completa a la vez y con la máquina libre: con agentes
corriendo se corta por memoria. Si cambias un paso de `lint`, `pruebas` o `navegador` en `ci.yml`,
cámbialo aquí también.
"""

import argparse
import os
import subprocess
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Los topes de Postgres del paso «Pruebas» del CI; libpq lee PGOPTIONS. Los respaldos reales de
# Opus no están en el CI y piden el SQL Server de Docker: vacías, sus pruebas se saltan como allá
# (el `.env` no pisa una variable que ya existe).
ENTORNO_DE_PRUEBAS = {
    "PGOPTIONS": "-c statement_timeout=120s -c lock_timeout=60s",
    "OPUS_ZIP_VIVIENDA": "",
    "OPUS_ZIP_URBANIZACION": "",
    "OPUS_ZIP_CUMBRES": "",
}

# pytest como módulo de python: Control inteligente de aplicaciones de Windows bloquea en la
# laptop el pytest.exe que uv crea en el .venv («Una directiva de Control de aplicaciones bloqueó
# este archivo»), y no el python.exe.
PYTEST = ["uv", "run", "python", "-m", "pytest"]


def pasos(args):
    base = "--create-db" if args.create_db else "--reuse-db"
    lista = [
        ("Instalar dependencias", ["uv", "sync", "--locked"], {}),
        ("Lint: ruff check", ["uv", "run", "ruff", "check", "."], {}),
        ("Lint: ruff format", ["uv", "run", "ruff", "format", "--check", "."], {}),
        ("Prueba de arquitectura", [*PYTEST, "tests/test_arquitectura.py"], {}),
        (
            "Migraciones al día",
            ["uv", "run", "python", "manage.py", "makemigrations", "--check", "--dry-run"],
            {},
        ),
        (
            "Pruebas",
            [
                *[*PYTEST, "--fail-on-template-vars", "-m", "not navegador"],
                *["-n", "8", "--dist", "loadfile", base, "--durations=25"],
            ],
            ENTORNO_DE_PRUEBAS,
        ),
    ]
    if args.solo_lint:  # lo que corre una PR borrador: sin las pruebas
        return lista[:-1]
    if not args.sin_navegador:
        lista.append(
            (
                "Pruebas en navegador",
                [
                    *[*PYTEST, "-m", "navegador"],
                    *["-n", "8", "--dist", "loadfile", base],
                ],
                {},
            )
        )
    return lista


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sin-navegador", action="store_true", help="salta el job de navegador")
    parser.add_argument("--create-db", action="store_true", help="recrea la base de pruebas")
    parser.add_argument(
        "--solo-lint",
        action="store_true",
        help="lint, arquitectura y migraciones, sin las pruebas: lo de una PR borrador",
    )
    args = parser.parse_args()

    inicio = time.monotonic()
    tiempos = []
    for nombre, orden, entorno in pasos(args):
        print(f"\n=== {nombre}: {' '.join(orden)}", flush=True)
        t = time.monotonic()
        codigo = subprocess.run(orden, cwd=RAIZ, env={**os.environ, **entorno}).returncode
        tiempos.append((nombre, time.monotonic() - t))
        if codigo != 0:
            print(f"\nFALLÓ «{nombre}» (código {codigo}).", flush=True)
            return codigo

    print("\nCI local en verde:")
    for nombre, segundos in tiempos:
        print(f"  {nombre:<24} {segundos:7.1f} s")
    print(f"  {'Total':<24} {time.monotonic() - inicio:7.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
