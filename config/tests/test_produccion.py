"""Configuración de producción en Render (render.yaml, ADR 0004)."""

import os
import runpy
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


# Los proxies delante de la app los exige el web, en lo que solo él carga (`gunicorn.conf.py`): el
# cron del aviso de obra sin programa corre con los mismos settings y no los necesita.


def _configurar_el_web() -> dict:
    return runpy.run_path(str(settings.BASE_DIR / "gunicorn.conf.py"))


@pytest.mark.parametrize("proxies", [None, "", "0", "-1", "dos"])
def test_en_render_el_web_no_arranca_sin_decir_cuantos_proxies_tiene_delante(monkeypatch, proxies):
    monkeypatch.setenv("RENDER", "true")
    if proxies is None:
        monkeypatch.delenv("PROXIES_DE_CONFIANZA", raising=False)
    else:
        monkeypatch.setenv("PROXIES_DE_CONFIANZA", proxies)

    with pytest.raises(RuntimeError) as error:
        _configurar_el_web()

    assert "PROXIES_DE_CONFIANZA" in str(error.value)
    assert "pon 2" in str(error.value)


@pytest.mark.parametrize("proxies", ["1", "2"])
def test_en_render_el_web_arranca_con_sus_proxies(monkeypatch, proxies):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("PROXIES_DE_CONFIANZA", proxies)

    assert _configurar_el_web()["worker_class"] == "gthread"


def test_fuera_de_render_el_web_arranca_sin_proxies(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("PROXIES_DE_CONFIANZA", raising=False)

    assert _configurar_el_web()["worker_class"] == "gthread"


def test_en_render_el_cron_corre_sin_los_proxies(monkeypatch):
    monkeypatch.delenv("PROXIES_DE_CONFIANZA", raising=False)

    resultado = _manage("check", RENDER="true", SECRET_KEY=secrets.token_urlsafe(50))

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


@pytest.mark.parametrize("proxies", ["", "  ", "0", "2"])
def test_el_despliegue_corre_con_los_proxies_vacios_y_el_web_dice_despues_que_falta(proxies):
    """El build corre `collectstatic` con los settings: la variable vacía es como no tenerla, y lo
    que hay que poner lo dice el web al arrancar (`gunicorn.conf.py`)."""
    resultado = _manage(
        "check", RENDER="true", SECRET_KEY=secrets.token_urlsafe(50), PROXIES_DE_CONFIANZA=proxies
    )

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


@pytest.mark.parametrize("proxies", ["dos", "2.5"])
def test_unos_proxies_que_no_son_un_numero_detienen_el_despliegue_y_dicen_que_poner(proxies):
    resultado = _manage(
        "check", RENDER="true", SECRET_KEY=secrets.token_urlsafe(50), PROXIES_DE_CONFIANZA=proxies
    )

    assert resultado.returncode != 0
    ultimo = resultado.stderr.strip().splitlines()[-1]
    assert "ImproperlyConfigured" in ultimo
    assert f"PROXIES_DE_CONFIANZA vale «{proxies}»" in ultimo
    assert "pon 2" in ultimo


def test_en_render_sin_secret_key_no_arranca():
    resultado = _manage("check", RENDER="true", SECRET_KEY="")

    assert resultado.returncode != 0
    assert "SECRET_KEY" in resultado.stderr
