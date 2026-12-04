"""Configuración de producción en Render (render.yaml, ADR 0004)."""

import os
import secrets
import subprocess
import sys

import pytest
from django.conf import settings
from django.db import OperationalError, connection
from django.urls import reverse


@pytest.mark.django_db
def test_salud_responde_sin_sesion(client):
    respuesta = client.get(reverse("salud"))

    assert respuesta.status_code == 200
    assert respuesta.content == b"ok"


@pytest.mark.django_db
def test_salud_avisa_si_no_alcanza_la_base(client, monkeypatch):
    def sin_base():
        raise OperationalError("la base no responde")

    monkeypatch.setattr(connection, "cursor", sin_base)

    assert client.get(reverse("salud")).status_code == 503


def _manage(*argumentos: str, **entorno: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "manage.py", *argumentos],
        cwd=settings.BASE_DIR,
        env={**os.environ, **entorno},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_en_render_pasa_las_revisiones_de_despliegue():
    resultado = _manage(
        "check",
        "--deploy",
        "--fail-level",
        "WARNING",
        RENDER="true",
        DEBUG="0",
        SECRET_KEY=secrets.token_urlsafe(50),
        ALLOWED_HOSTS="obra.example.com",
    )

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


def test_en_render_sin_secret_key_no_arranca():
    resultado = _manage("check", RENDER="true", SECRET_KEY="")

    assert resultado.returncode != 0
    assert "SECRET_KEY" in resultado.stderr
