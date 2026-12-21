"""Configuración de gunicorn en Render (render.yaml la carga sola desde la raíz del repo).

gunicorn escucha en 0.0.0.0:$PORT, que define Render.
"""

import os
import socket
import struct


def _exigir_los_proxies():
    """En Render, el web no arranca sin saber cuántos proxies tiene delante: el límite de intentos
    por IP (`cuentas.acceso`) tomaría la del proxy por la de todos. Va aquí y no en los settings
    porque el cron, que los comparte, no atiende peticiones ni define la variable."""
    if not os.environ.get("RENDER"):
        return
    valor = os.environ.get("PROXIES_DE_CONFIANZA", "")
    try:
        bien = int(valor) >= 1
    except ValueError:
        bien = False
    if not bien:
        raise RuntimeError(
            f"PROXIES_DE_CONFIANZA vale «{valor}» y en Render debe ser 1 o más. En el panel del "
            "servicio (Environment) pon 2: Render y su Cloudflare. La etapa «Medir los proxies» "
            "de scripts/asistente-despliegue.sh lo confirma."
        )


_exigir_los_proxies()

# Render pone WEB_CONCURRENCY=1 en el plan del web (0.5 CPU y 512 MB): un solo proceso.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))

# Con hilos: un envío del script o una subida a mano espera al SAT hasta 25 s (compras/facturas.py)
# y, en un proceso que atiende de uno en uno, mientras tanto nadie contestaba /salud/ (5 s de
# plazo): Render reinició la instancia. Con `threads` de más de 1 gunicorn ya usaría gthread; se
# escribe para que se vea. A lo más dos hilos esperan al SAT a la vez (`cfdi.estatus.LUGARES`) y
# tres cargan un archivo pesado (`archivos.turno`): quedan al menos tres para lo demás. Los dos
# topes son por proceso; con WEB_CONCURRENCY=1, los de toda la app (ADR 0035).
worker_class = "gthread"
threads = 8
# Una petición por conexión, como con sync: que el proxy de Render no reuse una que gunicorn está
# por cerrar.
keepalive = 0

# Con hilos, timeout solo reinicia el proceso que deja de responder: no corta una petición lenta.
# Pasado un minuto la app no escribe ni confirma nada más (`config.cortes`). Sin max_requests: con
# un proceso, /salud/ esperaría a que el viejo terminara lo suyo antes de que naciera el nuevo.
timeout = 60
# Lo que se cuelga en la base tiene tope, que libpq lee del entorno. Solo en el web: `migrate` y los
# cron no cargan este archivo.
raw_env = ["PGCONNECT_TIMEOUT=5", "PGOPTIONS=-c statement_timeout=60s"]

# gthread suelta a los 5 s a quien no manda nada, pero a quien se queda a media petición lo espera
# sin tope, ocupando un hilo: tras estos segundos sin recibir nada se le suelta (en la bitácora, un
# «Socket error processing request» con BlockingIOError). No es un tope total: quien manda un byte
# cada tanto conserva su hilo.
#
# Con Cloudflare delante, este tope no ve las pausas de quien manda: el 21 dic 2026 un envío de 44 s
# con una pausa de 12 s llegó junto a gunicorn (888 ms en su bitácora), porque Cloudflare junta el
# cuerpo antes de pasarlo.
SEGUNDOS_SIN_DATOS = 10


def when_ready(server):
    """El tope de cada lectura, en el enchufe que escucha: Linux lo hereda a cada conexión."""
    plazo = struct.pack("ll", SEGUNDOS_SIN_DATOS, 0)  # un `timeval`
    for escucha in server.LISTENERS:
        escucha.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, plazo)


# Bitácora de accesos en la salida estándar (pestaña Logs de Render). Incluye X-Forwarded-For
# para medir cuántos proxies hay delante de la app y fijar PROXIES_DE_CONFIANZA.
accesslog = "-"
access_log_format = '%(h)s xff="%({x-forwarded-for}i)s" "%(r)s" %(s)s %(b)s %(M)sms'
