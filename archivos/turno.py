"""Un trabajo pesado a la vez en el proceso del web.

El web atiende con hilos (`gunicorn.conf.py`) en una instancia de 512 MB: leer una subida de XML o
un presupuesto, o armar el PDF de una estimación con sus fotos, puede pesar cientos de MB, y tres a
la vez la agotan. Quien llega mientras corre otro espera su turno; si no le toca a tiempo, o ya hay
`EN_LA_FILA` esperando (cada uno ocupa un hilo), `Ocupado`, que `config.cortes` contesta con 503.
Es por proceso, y no se anida: quien ya tiene el turno no lo vuelve a pedir.
"""

import contextlib
import threading

ESPERA = 10  # segundos; cuentan en el minuto de la petición (`config.cortes`)
EN_LA_FILA = 2

_admitidos = threading.BoundedSemaphore(1 + EN_LA_FILA)
_turno = threading.Lock()


class Ocupado(Exception):
    MENSAJE = "El servidor está ocupado con otro archivo grande. Intenta de nuevo en un momento."

    def __init__(self):
        super().__init__(self.MENSAJE)


@contextlib.contextmanager
def de_uno_en_uno():
    """Bloque, o decorador, que corre cuando no hay otro trabajo pesado corriendo."""
    if not _admitidos.acquire(blocking=False):
        raise Ocupado
    try:
        if not _turno.acquire(timeout=ESPERA):
            raise Ocupado
        try:
            yield
        finally:
            _turno.release()
    finally:
        _admitidos.release()
