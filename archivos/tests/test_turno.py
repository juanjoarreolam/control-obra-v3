"""Un trabajo pesado a la vez en el proceso (`archivos.turno`): varios a la vez no caben en los
512 MB de la instancia."""

import contextlib
import threading
import time

import pytest

from archivos import turno


@contextlib.contextmanager
def _en_otro_hilo(entradas: list):
    """Otro hilo pide el turno y lo retiene hasta que se salga del bloque."""
    soltar = threading.Event()

    def pedir():
        try:
            with turno.de_uno_en_uno():
                entradas.append("entró")
                soltar.wait(10)
        except turno.Ocupado:
            entradas.append("ocupado")

    hilo = threading.Thread(target=pedir)
    hilo.start()
    try:
        yield soltar
    finally:
        soltar.set()
        hilo.join(10)


def _hasta(condicion, segundos: float = 5) -> None:
    limite = time.monotonic() + segundos
    while not condicion():
        assert time.monotonic() < limite, "no pasó a tiempo"
        time.sleep(0.01)


def _en_la_fila(cuantos: int) -> None:
    """Espera a que además de quien tiene el turno haya `cuantos` esperándolo."""
    libres = turno.EN_LA_FILA - cuantos
    _hasta(lambda: turno._admitidos._value == libres)


def test_el_segundo_espera_a_que_el_primero_termine():
    entradas = []
    with contextlib.ExitStack() as otros:
        with turno.de_uno_en_uno():
            otros.enter_context(_en_otro_hilo(entradas))
            _en_la_fila(1)
            assert entradas == []  # sigue esperando
        _hasta(lambda: entradas == ["entró"])


def test_si_no_le_toca_a_tiempo_se_le_dice_que_esta_ocupado(monkeypatch):
    monkeypatch.setattr(turno, "ESPERA", 0.05)

    with turno.de_uno_en_uno(), pytest.raises(turno.Ocupado), turno.de_uno_en_uno():
        pass


def test_con_la_fila_llena_no_se_espera(monkeypatch):
    """Quien espera ocupa un hilo del web: que no se acaben todos esperando."""
    monkeypatch.setattr(turno, "ESPERA", 30)
    entradas = []
    with contextlib.ExitStack() as otros:
        with turno.de_uno_en_uno():
            primero = otros.enter_context(_en_otro_hilo(entradas))
            segundo = otros.enter_context(_en_otro_hilo(entradas))
            _en_la_fila(2)
            antes = time.monotonic()
            with pytest.raises(turno.Ocupado), turno.de_uno_en_uno():
                pass
            assert time.monotonic() - antes < 1
            assert entradas == []  # los dos de la fila siguen ahí
        primero.set()  # al entrar, ninguno se queda con el turno
        segundo.set()


def test_una_falla_o_un_ocupado_no_se_quedan_con_el_turno(monkeypatch):
    monkeypatch.setattr(turno, "ESPERA", 0.05)

    for _ in range(turno.EN_LA_FILA + 2):
        with contextlib.suppress(KeyError), turno.de_uno_en_uno():
            raise KeyError
    with turno.de_uno_en_uno():
        for _ in range(turno.EN_LA_FILA + 2):
            with pytest.raises(turno.Ocupado), turno.de_uno_en_uno():
                pass

    entradas = []
    with _en_otro_hilo(entradas):
        _hasta(lambda: entradas == ["entró"])
