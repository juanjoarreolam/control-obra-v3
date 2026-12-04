"""Configuración de gunicorn en Render (render.yaml la carga sola desde la raíz del repo).

gunicorn escucha en 0.0.0.0:$PORT, que define Render.
"""

import os

# 512 MB de RAM en el plan de Render: dos procesos de Django caben con holgura.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
timeout = 60

# Bitácora de accesos en la salida estándar (pestaña Logs de Render). Incluye X-Forwarded-For
# para medir cuántos proxies hay delante de la app y fijar PROXIES_DE_CONFIANZA.
accesslog = "-"
access_log_format = '%(h)s xff="%({x-forwarded-for}i)s" "%(r)s" %(s)s %(b)s %(M)sms'
