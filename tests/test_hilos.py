"""El arnés de hilos de las pruebas de concurrencia (`tests.hilos`)."""

import contextlib
import threading
import time
import types

import pytest
from django.db import DEFAULT_DB_ALIAS, connection, connections, transaction

from tests import hilos


def test_lo_que_devuelve_la_operacion_llega_a_la_prueba():
    hilo = hilos.en_otro_hilo(lambda: 42)

    assert hilo.resultado() == 42


def test_el_error_de_la_operacion_llega_a_la_prueba():
    def falla():
        raise ValueError("sin existencia")

    hilo = hilos.en_otro_hilo(falla)

    with pytest.raises(ValueError, match="sin existencia"):
        hilo.resultado()


def _consulta_y_luego(desenlace):
    """Una operación que consulta la base con la conexión de su hilo, la anota en `conexiones`
    y luego hace `desenlace`."""
    conexiones = []

    def operacion():
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        conexiones.append(connections[DEFAULT_DB_ALIAS])
        return desenlace()

    return operacion, conexiones


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_cierra_la_conexion_del_hilo_al_terminar():
    operacion, conexiones = _consulta_y_luego(lambda: None)

    hilos.en_otro_hilo(operacion).resultado()

    (conexion,) = conexiones
    assert conexion is not connections[DEFAULT_DB_ALIAS]
    assert conexion.connection is None


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_cierra_la_conexion_del_hilo_aunque_la_operacion_falle():
    def falla():
        raise ValueError("sin existencia")

    operacion, conexiones = _consulta_y_luego(falla)

    with pytest.raises(ValueError):
        hilos.en_otro_hilo(operacion).resultado()

    (conexion,) = conexiones
    assert conexion.connection is None


@pytest.fixture
def bolsa():
    """Un module colaborador de juguete: `apartar` anota lo que aparta y devuelve el doble."""
    modulo = types.ModuleType("bolsa")
    modulo.apartado = []

    def apartar(cantidad):
        modulo.apartado.append(cantidad)
        return cantidad * 2

    modulo.apartar = apartar
    return modulo


def test_la_operacion_detenida_no_avanza_hasta_que_se_suelta(monkeypatch, bolsa):
    pasos = []

    def pedir():
        pasos.append(bolsa.apartar(3))
        pasos.append("emitido")
        return "CA-1"

    detenida = hilos.detener(monkeypatch, bolsa, "apartar")
    hilo = hilos.en_otro_hilo(pedir)
    detenida.esperar()

    assert bolsa.apartado == [3]  # se detiene justo después de llamar a `apartar`
    assert not hilo.termina_en(0.2)
    assert pasos == []

    detenida.soltar()

    assert hilo.resultado() == "CA-1"
    assert pasos == [6, "emitido"]


def test_solo_se_detiene_la_primera_llamada(monkeypatch, bolsa):
    detenida = hilos.detener(monkeypatch, bolsa, "apartar")
    primera = hilos.en_otro_hilo(lambda: bolsa.apartar(3))
    detenida.esperar()

    segunda = hilos.en_otro_hilo(lambda: bolsa.apartar(5))

    assert segunda.resultado() == 10
    assert not primera.termina_en(0.2)
    detenida.soltar()
    assert primera.resultado() == 6


def test_solo_se_detiene_en_funciones_publicas(monkeypatch, bolsa):
    bolsa._convertir = lambda cantidad: cantidad

    with pytest.raises(ValueError, match="públicas"):
        hilos.detener(monkeypatch, bolsa, "_convertir")


def test_a_la_vez_corre_las_operaciones_al_mismo_tiempo():
    todas = threading.Barrier(3, timeout=5)

    def operacion(nombre):
        todas.wait()  # solo pasa cuando las tres están corriendo
        return nombre

    corriendo = hilos.a_la_vez(*(lambda n=n: operacion(n) for n in ("uno", "dos", "tres")))

    assert [h.resultado() for h in corriendo] == ["uno", "dos", "tres"]


def test_la_prueba_llama_a_la_funcion_detenida_sin_detenerse(monkeypatch, bolsa):
    """Preparar datos con la función ya detenida no detiene a la prueba ni gasta la detención."""
    detenida = hilos.detener(monkeypatch, bolsa, "apartar")

    assert bolsa.apartar(1) == 2

    hilo = hilos.en_otro_hilo(lambda: bolsa.apartar(3))
    detenida.esperar()
    assert not hilo.termina_en(0.2)
    detenida.soltar()
    assert hilo.resultado() == 6


@pytest.fixture
def almacen():
    """Otro module de juguete: `abrir(nombre)` es un context manager que anota cuándo entra y
    cuándo sale; adentro, `guardar` anota lo que se guarda."""
    modulo = types.ModuleType("almacen")
    modulo.pasos = []

    @contextlib.contextmanager
    def abrir(nombre):
        modulo.pasos.append(f"abre {nombre}")
        try:
            yield nombre.upper()
        finally:
            modulo.pasos.append(f"cierra {nombre}")

    modulo.abrir = abrir
    return modulo


def test_al_entrar_se_detiene_ya_adentro_y_antes_de_seguir(monkeypatch, almacen):
    def salida():
        with almacen.abrir("cemento") as abierto:
            almacen.pasos.append(f"sale {abierto}")
        return "S-1"

    detenida = hilos.detener_al_entrar(monkeypatch, almacen, "abrir")
    hilo = hilos.en_otro_hilo(salida)
    detenida.esperar()

    assert almacen.pasos == ["abre cemento"]  # ya entró, todavía no sigue
    assert not hilo.termina_en(0.2)

    detenida.soltar()

    assert hilo.resultado() == "S-1"
    assert almacen.pasos == ["abre cemento", "sale CEMENTO", "cierra cemento"]


def test_al_entrar_solo_se_detiene_la_primera_entrada(monkeypatch, almacen):
    """La entrada anidada de la misma operación y las de otras pasan de largo."""

    def anidada(nombre):
        with almacen.abrir(nombre), almacen.abrir(f"{nombre} otra vez"):
            return nombre

    detenida = hilos.detener_al_entrar(monkeypatch, almacen, "abrir")
    primera = hilos.en_otro_hilo(lambda: anidada("cemento"))
    detenida.esperar()

    assert hilos.en_otro_hilo(lambda: anidada("arena")).resultado() == "arena"
    assert almacen.abrir("varilla").__enter__() == "VARILLA"  # la prueba tampoco se detiene
    assert not primera.termina_en(0.2)
    detenida.soltar()
    assert primera.resultado() == "cemento"


CANDADO = 4921  # un candado consultivo de Postgres, solo de estas pruebas


def _toma_el_candado(despues=lambda: None):
    """Una operación que toma el candado consultivo dentro de su transacción y luego hace
    `despues` (con el candado tomado)."""

    def operacion():
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CANDADO])
            despues()
            return "tomado"

    return operacion


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_segunda_espera_pasa_cuando_la_segunda_espera_el_candado_de_la_primera(
    monkeypatch, bolsa
):
    detenida = hilos.detener(monkeypatch, bolsa, "apartar")

    uno, otro = hilos.la_segunda_espera(
        detenida, _toma_el_candado(lambda: bolsa.apartar(3)), _toma_el_candado()
    )

    assert uno.resultado() == otro.resultado() == "tomado"
    assert bolsa.apartado == [3]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_segunda_espera_falla_pronto_y_suelta_a_la_primera_si_la_segunda_no_espera(
    monkeypatch, bolsa
):
    """La segunda se detiene en Python, sin candado: no cuenta como esperar a la primera."""
    detenida = hilos.detener(monkeypatch, bolsa, "apartar")
    segunda_sin_candado = threading.Event()

    inicio = time.monotonic()
    with pytest.raises(AssertionError, match="esperan un candado 0 conexiones, no 1"):
        hilos.la_segunda_espera(
            detenida,
            _toma_el_candado(lambda: bolsa.apartar(3)),
            lambda: segunda_sin_candado.wait(timeout=5),
            espera=0.5,
        )
    tardo = time.monotonic() - inicio
    segunda_sin_candado.set()

    assert tardo < 2  # esperó su tope (0.5 s), no la detención entera (`hilos.PAUSA`)
    # Soltó a la primera: terminó y dejó libre el candado.
    assert hilos.en_otro_hilo(_toma_el_candado()).resultado(espera=2) == "tomado"


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_segunda_espera_falla_si_la_segunda_termina_aunque_otra_conexion_espere_el_candado(
    monkeypatch, bolsa
):
    """Otra conexión espera el candado de la primera y la cuenta de `pg_stat_activity` da 1, pero
    la segunda ya terminó: no fue ella la que esperó."""
    detenida = hilos.detener(monkeypatch, bolsa, "apartar")
    otras = []

    def segunda_que_no_espera():
        otras.append(hilos.en_otro_hilo(_toma_el_candado()))
        return "sin esperar"

    with pytest.raises(AssertionError, match="la segunda terminó sin esperar a la primera"):
        hilos.la_segunda_espera(
            detenida, _toma_el_candado(lambda: bolsa.apartar(3)), segunda_que_no_espera
        )

    # Soltó a la primera: la otra conexión tomó pronto el candado que esperaba, sin aguardar a
    # que la detención se venza sola (`hilos.PAUSA`).
    (otra,) = otras
    assert otra.resultado(espera=2) == "tomado"
    assert bolsa.apartado == [3]


def test_al_entrar_solo_se_detiene_en_funciones_publicas(monkeypatch, almacen):
    almacen._abrir = almacen.abrir

    with pytest.raises(ValueError, match="públicas"):
        hilos.detener_al_entrar(monkeypatch, almacen, "_abrir")
