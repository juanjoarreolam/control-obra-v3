"""Arnés de hilos para las pruebas de concurrencia.

Una operación corre en otro hilo con su propia conexión a la base (que se cierra al terminar);
lo que devuelve, o el error que lanza, llega a la prueba con `Hilo.resultado`. Varias arrancan
al mismo tiempo con `a_la_vez`.

Para abrir la ventana de una carrera, la prueba detiene una operación justo después de que
llama a una función pública de un module colaborador (`detener`), o justo después de entrar al
context manager que esa función devuelve (`detener_al_entrar`: la unidad de trabajo del
almacén, con sus candados ya tomados), corre otra mientras tanto y luego la suelta. Si la
prueba tiene tomada una fila, `esperan_un_candado` le dice cuándo ya llegaron a esperarla;
`la_segunda_espera` arma lo de siempre: la primera detenida con sus candados y la segunda
esperándolos.

Para mandar dos envíos de una pantalla a la vez, `dos_clientes` da dos clientes con la misma
sesión, uno por hilo.
"""

import threading
import time
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
from django.db import connection
from django.test import Client

ESPERA = 30  # segundos que la prueba espera a un hilo antes de darlo por atorado
PAUSA = 10  # segundos que espera a que una operación detenida llegue, o a que la suelten

_este_hilo = threading.local()  # `del_arnes` es verdadero en los hilos que arranca el arnés


class Hilo:
    """Una operación que corre en otro hilo; arranca al crearse."""

    def __init__(self, operacion: Callable[[], Any]):
        self._operacion = operacion
        self._valor = None
        self._error: BaseException | None = None
        self._hilo = threading.Thread(target=self._correr, daemon=True)
        self._hilo.start()

    def _correr(self):
        _este_hilo.del_arnes = True
        try:
            self._valor = self._operacion()
        except BaseException as error:
            self._error = error
        finally:
            connection.close()

    def termina_en(self, segundos: float) -> bool:
        """¿Termina la operación en a lo más `segundos`? Si no, sigue corriendo (o esperando un
        candado) y la prueba puede seguir."""
        self._hilo.join(timeout=segundos)
        return not self._hilo.is_alive()

    def resultado(self, espera: float = ESPERA) -> Any:
        """Espera a que termine y devuelve lo que devolvió la operación, o lanza su error."""
        assert self.termina_en(espera), f"la operación no terminó en {espera} s"
        if self._error is not None:
            raise self._error
        return self._valor


def en_otro_hilo(operacion: Callable[[], Any]) -> Hilo:
    """Arranca `operacion` en otro hilo."""
    return Hilo(operacion)


def a_la_vez(*operaciones: Callable[[], Any]) -> list[Hilo]:
    """Arranca las operaciones al mismo tiempo, cada una en su hilo, en el orden dado."""
    return [Hilo(operacion) for operacion in operaciones]


def dos_clientes(usuario) -> list[Client]:
    """Dos clientes de las pantallas, cada uno con la sesión de `usuario`: como dos pestañas o
    dos reintentos del celular, uno por hilo."""
    clientes = [Client(), Client()]
    for cliente in clientes:
        cliente.force_login(usuario)
    return clientes


def esperan_un_candado(cuantas: int, espera: float = PAUSA) -> None:
    """Espera a que `cuantas` conexiones de la base de pruebas esperen un candado, según
    `pg_stat_activity`: así la prueba sabe que cada operación ya llegó a su candado, sin suponer
    que en un segundo alcanza. Si en `espera` segundos no son tantas, falla la prueba. Pregunta
    desde otro hilo, en autocommit, porque dentro de una transacción `pg_stat_activity` no
    cambia."""

    def contar() -> int:
        limite = time.monotonic() + espera
        with connection.cursor() as cursor:
            while True:
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
                (esperan,) = cursor.fetchone()
                if esperan >= cuantas or time.monotonic() > limite:
                    return esperan
                time.sleep(0.05)

    esperan = en_otro_hilo(contar).resultado()
    assert esperan >= cuantas, f"esperan un candado {esperan} conexiones, no {cuantas}"


def la_segunda_espera(
    detenida: "Detenida",
    primera: Callable[[], Any],
    segunda: Callable[[], Any],
    espera: float = PAUSA,
) -> tuple[Hilo, Hilo]:
    """Arranca `primera` hasta que `detenida` la detiene (con sus candados ya tomados), arranca
    `segunda`, comprueba que llegó a esperar un candado (a lo más `espera` segundos) y suelta a
    la primera, aunque la comprobación falle. Devuelve los dos hilos, para pedirles su
    resultado."""
    uno = en_otro_hilo(primera)
    detenida.esperar()
    try:
        otro = en_otro_hilo(segunda)
        esperan_un_candado(1, espera)
        assert not otro.termina_en(0), "la segunda terminó sin esperar a la primera"
    finally:
        detenida.soltar()
    return uno, otro


class Detenida:
    """Una operación que se detiene justo después de llamar a cierta función, hasta que la
    prueba la suelte."""

    def __init__(self):
        self._llego = threading.Event()
        self._soltar = threading.Event()
        self._turno = threading.Lock()

    def esperar(self, espera: float = PAUSA):
        """Espera a que la operación llegue a donde se detiene; si no llega, falla la prueba."""
        assert self._llego.wait(timeout=espera), f"la operación no se detuvo en {espera} s"

    def soltar(self):
        """Deja seguir a la operación detenida."""
        self._soltar.set()

    def _detener(self):
        """Detiene a la primera operación del arnés que llega; las demás, y la prueba misma
        (que prepara sus datos en su propio hilo), pasan de largo."""
        if not getattr(_este_hilo, "del_arnes", False):
            return
        with self._turno:
            primero = not self._llego.is_set()
            self._llego.set()
        if primero:
            self._soltar.wait(timeout=PAUSA)


def detener(monkeypatch: pytest.MonkeyPatch, modulo: ModuleType, nombre: str) -> Detenida:
    """La primera llamada a `modulo.nombre` desde un hilo del arnés, ya hecha, se detiene hasta
    que la prueba la suelte; las demás pasan de largo. Solo se detiene en funciones públicas: la
    ventana de la carrera se abre en la interface del module colaborador, no en sus detalles."""
    _exigir_publica(nombre)
    detenida = Detenida()
    original = getattr(modulo, nombre)

    def llamada_y_detenida(*args, **kwargs):
        resultado = original(*args, **kwargs)
        detenida._detener()
        return resultado

    monkeypatch.setattr(modulo, nombre, llamada_y_detenida)
    return detenida


def detener_al_entrar(monkeypatch: pytest.MonkeyPatch, modulo: ModuleType, nombre: str) -> Detenida:
    """Como `detener`, para una función que devuelve un context manager (`with modulo.nombre(...)`):
    la primera entrada desde un hilo del arnés se detiene ya adentro (`__enter__` hecho) y antes
    de seguir; las demás, incluidas las anidadas de la misma operación, pasan de largo. Quien
    llama debe usar la función por atributo (`modulo.nombre`), no importada por nombre."""
    _exigir_publica(nombre)
    detenida = Detenida()
    original = getattr(modulo, nombre)

    def abierto_y_detenido(*args, **kwargs):
        return _DetenidoAlEntrar(original(*args, **kwargs), detenida)

    monkeypatch.setattr(modulo, nombre, abierto_y_detenido)
    return detenida


class _DetenidoAlEntrar:
    def __init__(self, manager, detenida: Detenida):
        self._manager = manager
        self._detenida = detenida

    def __enter__(self):
        valor = self._manager.__enter__()
        self._detenida._detener()
        return valor

    def __exit__(self, *error):
        return self._manager.__exit__(*error)


def _exigir_publica(nombre: str) -> None:
    if nombre.startswith("_"):
        raise ValueError(f"Solo se detiene en funciones públicas, no en {nombre}.")
