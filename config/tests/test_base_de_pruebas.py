"""La base de las pruebas: en pruebas, `POSTGRES_PRUEBAS_PORT` (el Postgres nativo) con su propio
usuario y clave, `POSTGRES_PRUEBAS_USER` y `POSTGRES_PRUEBAS_PASSWORD`; fuera, los de siempre. Cada
caso arma `config/settings.py` en otro proceso, sin el `.env` local, con el entorno que diga."""

import json
import os
import subprocess
import sys

from django.conf import settings as django_settings

_VARIABLES = (
    "POSTGRES_PORT",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_PRUEBAS_PORT",
    "POSTGRES_PRUEBAS_USER",
    "POSTGRES_PRUEBAS_PASSWORD",
    "PYTEST_VERSION",
)
_DEL_ENV = {
    "POSTGRES_PORT": "5432",
    "POSTGRES_USER": "control_obra",
    "POSTGRES_PASSWORD": "clave-del-de-docker",
    "POSTGRES_PRUEBAS_PORT": "5433",
    "POSTGRES_PRUEBAS_USER": "control_obra_pruebas",
    "POSTGRES_PRUEBAS_PASSWORD": "clave-del-de-pruebas",
}


def _base_de_los_settings(**entorno: str) -> dict:
    limpio = {k: v for k, v in os.environ.items() if k not in _VARIABLES}
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            "import dotenv, json; dotenv.load_dotenv = lambda *a, **k: False; "
            "from config import settings; base = settings.DATABASES['default']; "
            "print(json.dumps({k: base[k] for k in ('USER', 'PASSWORD', 'PORT')}))",
        ],
        cwd=django_settings.BASE_DIR,
        env={**limpio, **entorno},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return json.loads(resultado.stdout)


def _puerto_de_los_settings(**entorno: str) -> str:
    return _base_de_los_settings(**entorno)["PORT"]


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


def test_en_pruebas_entra_con_el_usuario_y_la_clave_de_pruebas():
    assert _base_de_los_settings(PYTEST_VERSION="9.1.1", **_DEL_ENV) == {
        "USER": "control_obra_pruebas",
        "PASSWORD": "clave-del-de-pruebas",
        "PORT": "5433",
    }


def test_fuera_de_pruebas_el_usuario_de_pruebas_no_cuenta():
    # El servidor de desarrollo, con el mismo `.env`, entra al de Docker con los de siempre.
    assert _base_de_los_settings(**_DEL_ENV) == {
        "USER": "control_obra",
        "PASSWORD": "clave-del-de-docker",
        "PORT": "5432",
    }


def test_en_pruebas_sin_usuario_de_pruebas_quedan_los_de_siempre():
    # Como en el CI, que solo define POSTGRES_USER y POSTGRES_PASSWORD.
    sin_los_de_pruebas = {
        k: v
        for k, v in _DEL_ENV.items()
        if k not in ("POSTGRES_PRUEBAS_USER", "POSTGRES_PRUEBAS_PASSWORD")
    }

    assert _base_de_los_settings(PYTEST_VERSION="9.1.1", **sin_los_de_pruebas) == {
        "USER": "control_obra",
        "PASSWORD": "clave-del-de-docker",
        "PORT": "5433",
    }


def test_en_pruebas_una_variable_de_pruebas_vacia_cuenta_como_ausente():
    vacias = _DEL_ENV | {"POSTGRES_PRUEBAS_USER": "", "POSTGRES_PRUEBAS_PASSWORD": ""}

    assert _base_de_los_settings(PYTEST_VERSION="9.1.1", **vacias)["USER"] == "control_obra"
    assert _base_de_los_settings(PYTEST_VERSION="9.1.1", **vacias)["PASSWORD"] == (
        "clave-del-de-docker"
    )
