"""`gunicorn.conf.py`, con un gunicorn de verdad. Render pone WEB_CONCURRENCY=1 en el plan del web:
con un proceso que atiende de uno en uno, mientras esperaba al SAT en una subida no quedaba quién
contestara `/salud/` (5 s de plazo) y Render reinició la instancia.

gunicorn no corre en Windows: estas pruebas corren en Linux (el CI).
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from django.conf import settings

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="gunicorn no corre en Windows")

PLAZO_DE_RENDER = 5  # segundos que Render espera la respuesta del health check

# La app que gunicorn sirve en estas pruebas. `/lenta` es la petición que espera afuera (el SAT):
# avisa que llegó y no contesta hasta que la prueba la suelta. `/topes` dice con qué topes conecta
# a Postgres un proceso del web.
APP = """
import json, pathlib, time

AQUI = pathlib.Path(__file__).parent


def application(entorno, responder):
    ruta = entorno["PATH_INFO"]
    cuerpo = b"ok"
    if ruta == "/lenta":
        (AQUI / "llego").touch()
        for _ in range(600):
            if (AQUI / "suelta").exists():
                break
            time.sleep(0.05)
    if ruta == "/topes":
        import django
        from psycopg.conninfo import timeout_from_conninfo

        django.setup()
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SHOW statement_timeout")
            consulta = cursor.fetchone()[0]
        conexion = timeout_from_conninfo(connection.get_connection_params())
        cuerpo = json.dumps({"consulta": consulta, "conexion": conexion}).encode()
    responder("200 OK", [("Content-Length", str(len(cuerpo)))])
    return [cuerpo]
"""


def _puerto_libre() -> int:
    with socket.socket() as enchufe:
        enchufe.bind(("127.0.0.1", 0))
        return enchufe.getsockname()[1]


def _pedir(puerto: int, ruta: str, plazo: float = PLAZO_DE_RENDER):
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=plazo)
    try:
        conexion.request("GET", ruta)
        respuesta = conexion.getresponse()
        return respuesta.status, respuesta.getheader("Connection"), respuesta.read()
    finally:
        conexion.close()


@pytest.fixture
def web(tmp_path):
    """El gunicorn del repo con un proceso, como en Render; su puerto y la carpeta de la app."""
    (tmp_path / "app_de_prueba.py").write_text(APP, encoding="utf-8")
    puerto = _puerto_libre()
    base = settings.DATABASES["default"]
    entorno = os.environ | {
        "PORT": str(puerto),
        "WEB_CONCURRENCY": "1",
        # Para `/topes`, que conecta como la app: el mismo servidor, en la base que siempre existe.
        "POSTGRES_HOST": base["HOST"],
        "POSTGRES_PORT": str(base["PORT"]),
        "POSTGRES_PRUEBAS_PORT": str(base["PORT"]),
        "POSTGRES_USER": base["USER"],
        "POSTGRES_PASSWORD": base["PASSWORD"],
        "POSTGRES_DB": "postgres",
    }
    proceso = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "--config",
            str(Path(settings.BASE_DIR) / "gunicorn.conf.py"),
            "--chdir",
            str(tmp_path),
            "--pythonpath",
            str(settings.BASE_DIR),
            # Su socket de control va por omisión en una ruta fija: el de otro gunicorn.
            "--no-control-socket",
            "app_de_prueba:application",
        ],
        env=entorno,
    )
    try:
        limite = time.monotonic() + 30
        while True:
            try:
                estado, _, cuerpo = _pedir(puerto, "/salud/", plazo=1)
                break
            except OSError:
                assert proceso.poll() is None, "gunicorn terminó al arrancar"
                assert time.monotonic() < limite, "gunicorn no arrancó en 30 s"
                time.sleep(0.1)
        assert (estado, cuerpo) == (200, b"ok"), "en ese puerto contesta otro servidor"
        yield puerto, tmp_path
    finally:
        (tmp_path / "suelta").touch()
        proceso.terminate()
        try:
            proceso.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proceso.kill()
            proceso.wait()


def test_con_un_proceso_salud_contesta_mientras_otra_peticion_espera(web):
    puerto, carpeta = web
    contestada = []
    lenta = threading.Thread(target=lambda: contestada.append(_pedir(puerto, "/lenta", plazo=40)))
    lenta.start()
    limite = time.monotonic() + 10
    while not (carpeta / "llego").exists():
        assert time.monotonic() < limite, "la petición lenta no llegó"
        time.sleep(0.02)

    estado, conexion, _ = _pedir(puerto, "/salud/")

    assert estado == 200
    assert contestada == []  # la lenta seguía esperando: no contestó antes que /salud/
    # Una petición por conexión, como hasta ahora: que el proxy no reuse una a punto de cerrarse.
    assert conexion == "close"
    (carpeta / "suelta").touch()
    lenta.join(timeout=40)
    assert [respuesta[0] for respuesta in contestada] == [200]


def test_el_web_conecta_a_postgres_con_topes(web):
    """Con hilos, gunicorn ya no corta una petición colgada: la corta la base."""
    puerto, _ = web

    _, _, cuerpo = _pedir(puerto, "/topes", plazo=20)

    assert json.loads(cuerpo) == {"consulta": "1min", "conexion": 5}
