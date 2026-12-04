"""El puerto de la base: en pruebas, `POSTGRES_PRUEBAS_PORT` (el Postgres nativo); fuera, el de
siempre. Cada caso arma `config/settings.py` en otro proceso, sin el `.env` local, con el entorno
que diga."""

import json
import os
import subprocess
import sys

from django.conf import settings as django_settings

_VARIABLES = ("POSTGRES_PORT", "POSTGRES_PRUEBAS_PORT", "PYTEST_VERSION")


def _puerto_de_los_settings(**entorno: str) -> str:
    limpio = {k: v for k, v in os.environ.items() if k not in _VARIABLES}
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            "import dotenv, json; dotenv.load_dotenv = lambda *a, **k: False; "
            "from config import settings; print(json.dumps(settings.DATABASES['default']['PORT']))",
        ],
        cwd=django_settings.BASE_DIR,
        env={**limpio, **entorno},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return json.loads(resultado.stdout)


def test_en_pruebas_la_base_va_al_puerto_de_pruebas():
    assert (
        _puerto_de_los_settings(
            PYTEST_VERSION="9.1.1", POSTGRES_PORT="5432", POSTGRES_PRUEBAS_PORT="5433"
        )
        == "5433"
    )


def test_fuera_de_pruebas_el_puerto_de_pruebas_no_cuenta():
    # El servidor de desarrollo, con el mismo `.env`, sigue en el Postgres de Docker.
    assert _puerto_de_los_settings(POSTGRES_PORT="5432", POSTGRES_PRUEBAS_PORT="5433") == "5432"


def test_en_pruebas_sin_puerto_de_pruebas_queda_el_de_siempre():
    # Como en el CI, que solo define POSTGRES_PORT.
    assert _puerto_de_los_settings(PYTEST_VERSION="9.1.1", POSTGRES_PORT="5440") == "5440"
