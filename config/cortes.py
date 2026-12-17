"""Lo que corta una petición, y lo que ve quien la pidió.

Con hilos (`gunicorn.conf.py`) gunicorn ya no mata una petición lenta: seguiría, y guardaría después
de que el proxy le contestó error a quien la pidió, que la volvería a mandar. Pasado `PLAZO` la app
no escribe ni confirma nada más en la base: la transacción en curso se deshace y lo ya confirmado
se queda. Leer sigue: no guarda nada, y así lo que se guardó a tiempo puede contestar con su
resultado. Lo que sigue a un commit que entró a tiempo (sus `on_commit`) corre entero. Una
sentencia ya empezada termina; su tope es el de Postgres.

Lo que Postgres corta por tardado (`statement_timeout`) y el turno ocupado (`archivos.turno`) se
avisan igual, con un 503.

Va después de `SessionMiddleware`: guardar la sesión no cuenta.
"""

import logging
import time

import psycopg
from django.db import DatabaseError, connections
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string

from archivos import turno

PLAZO = 60  # segundos: los que antes daba gunicorn
CORTADA = "La petición tardó demasiado y se cortó. Revisa qué quedó guardado antes de repetirla."

_bitacora = logging.getLogger(__name__)
_ESCRIBE = ("INSERT", "UPDATE", "DELETE")  # como empieza cada escritura del ORM


class PlazoVencido(DatabaseError):
    """Un `DatabaseError`: así el `commit` que la lanza se deshace como cualquier otro."""


class PlazoDeLaPeticion:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        conexion = connections["default"]
        vence = time.monotonic() + PLAZO
        tras_confirmar = False  # corriendo los `on_commit` de un commit que entró a tiempo

        def exigir_a_tiempo() -> None:
            if not tras_confirmar and time.monotonic() > vence:
                raise PlazoVencido(CORTADA)

        def vigilar(execute, sql, params, many, context):
            if str(sql).lstrip().startswith(_ESCRIBE):
                exigir_a_tiempo()
            return execute(sql, params, many, context)

        # Django no tiene un gancho antes de confirmar ni alrededor de los `on_commit`: se envuelven
        # los de esta conexión.
        confirmar, ganchos = conexion._commit, conexion.run_and_clear_commit_hooks

        def confirmar_a_tiempo():
            exigir_a_tiempo()
            return confirmar()

        def correr_los_ganchos():
            nonlocal tras_confirmar
            antes, tras_confirmar = tras_confirmar, True
            try:
                ganchos()
            finally:
                tras_confirmar = antes

        conexion._commit = confirmar_a_tiempo
        conexion.run_and_clear_commit_hooks = correr_los_ganchos
        try:
            with conexion.execute_wrapper(vigilar):
                return self.get_response(request)
        finally:
            del conexion._commit, conexion.run_and_clear_commit_hooks

    def process_exception(self, request, exception):
        if isinstance(exception, turno.Ocupado):
            return _aviso(request, str(exception))
        cortada_por_postgres = isinstance(exception.__cause__, psycopg.errors.QueryCanceled)
        if isinstance(exception, PlazoVencido) or cortada_por_postgres:
            _bitacora.warning("Petición cortada: %s", request.path, exc_info=exception)
            return _aviso(request, CORTADA)
        return None


def _aviso(request, aviso: str) -> HttpResponse:
    """Una página, o JSON para quien no pide HTML (el script del SAT). Sin consultar la base."""
    if "text/html" not in request.headers.get("accept", ""):
        return JsonResponse({"error": aviso}, status=503)
    return HttpResponse(render_to_string("no_se_pudo.html", {"aviso": aviso}), status=503)
