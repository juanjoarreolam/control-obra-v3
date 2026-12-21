"""`gunicorn.conf.py`, con un gunicorn de verdad. Render pone WEB_CONCURRENCY=1 en el plan del web:
con un proceso que atiende de uno en uno, mientras esperaba al SAT en una subida no quedaba quién
contestara `/salud/` (5 s de plazo) y Render reinició la instancia.

gunicorn no corre en Windows: estas pruebas corren en Linux (el CI).
"""

import contextlib
import http.client
import json
import os
import runpy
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
    if ruta == "/cuerpo":
        cuerpo = str(len(entorno["wsgi.input"].read())).encode()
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


@contextlib.contextmanager
def _gunicorn(tmp_path, conf: Path):
    """Un gunicorn con `conf` y un proceso, como en Render; su puerto y la carpeta de la app."""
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
        # El hijo hereda PYTEST_VERSION: sin estas, leería las del `.env`.
        "POSTGRES_PRUEBAS_USER": base["USER"],
        "POSTGRES_PRUEBAS_PASSWORD": base["PASSWORD"],
        "POSTGRES_DB": "postgres",
    }
    proceso = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "--config",
            str(conf),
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


CONF = Path(settings.BASE_DIR) / "gunicorn.conf.py"


@pytest.fixture
def web(tmp_path):
    """El gunicorn del repo."""
    with _gunicorn(tmp_path, CONF) as levantado:
        yield levantado


@pytest.fixture
def web_impaciente(tmp_path):
    """El gunicorn del repo, esperando 2 s en vez de 20 a quien deja de mandar."""
    conf = tmp_path / "impaciente.conf.py"
    conf.write_text(
        f"exec(open({str(CONF)!r}, encoding='utf-8').read())\nSEGUNDOS_SIN_DATOS = 2\n",
        encoding="utf-8",
    )
    with _gunicorn(tmp_path, conf) as levantado:
        yield levantado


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


A_MEDIAS = {
    "cabeceras": b"GET /salud/ HTTP/1.1\r\nHost: x\r\n",
    "cuerpo": b"POST /cuerpo HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nabc",
}


@pytest.mark.parametrize("inicio", A_MEDIAS.values(), ids=A_MEDIAS)
def test_las_peticiones_que_llegan_a_medias_sueltan_su_hilo(web_impaciente, inicio):
    puerto, _ = web_impaciente
    colgadas = []
    try:
        for _ in range(8):  # tantas como hilos
            enchufe = socket.create_connection(("127.0.0.1", puerto), timeout=10)
            enchufe.sendall(inicio)
            colgadas.append(enchufe)
        time.sleep(0.5)

        estado, _, _ = _pedir(puerto, "/salud/", plazo=10)

        assert estado == 200
    finally:
        for enchufe in colgadas:
            enchufe.close()


def test_a_quien_deja_de_mandar_se_le_suelta_antes_de_que_render_deje_de_mandar_trafico():
    """Render retira el tráfico tras 15 s sin que `/salud/` conteste."""
    assert runpy.run_path(str(CONF))["SEGUNDOS_SIN_DATOS"] == 10


def test_un_cuerpo_lento_que_sigue_llegando_no_se_corta(web_impaciente):
    """El plazo es sin recibir nada, no para toda la subida."""
    puerto, _ = web_impaciente
    with socket.create_connection(("127.0.0.1", puerto), timeout=15) as enchufe:
        enchufe.sendall(b"POST /cuerpo HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\n")
        for letra in b"abcde":  # 5 s en total, con huecos de 1 s
            time.sleep(1)
            enchufe.sendall(bytes([letra]))
        respuesta = b""
        while parte := enchufe.recv(4096):
            respuesta += parte

    assert respuesta.startswith(b"HTTP/1.1 200")
    assert respuesta.endswith(b"\r\n\r\n5")
