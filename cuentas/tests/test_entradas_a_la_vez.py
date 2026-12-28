"""Los intentos que llegan a la vez tampoco pasan del límite (ADR 0004), ni del de su usuario ni del
de su IP: cada uno se anota antes de revisar su contraseña, con un candado por usuario tecleado y
otro por IP (ADR 0010) que se sueltan antes de revisarla. Desde un navegador conocido, con uno
solo, por usuario y navegador, tampoco pasan de los 5 de su cuenta.

Cada envío corre en su hilo, con su conexión (`tests.hilos`). Anotar tarda un poco, para que los
que no se formen se crucen siempre. La revisión de la contraseña se detiene hasta que la prueba la
suelta, como cuando tarda: los que pasaron el límite se quedan revisándola y los demás contestan sin
esperarlos."""

import re
import threading
import time

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cuentas import acceso
from cuentas.models import IntentoFallido
from tests import hilos
from tests.elementos import elemento

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CONTRASENA = "andamio-de-obra-27"
INCORRECTA = "Usuario o contraseña incorrectos."
LA_ACTUAL_NO_ES = "La contraseña actual no es esa. Escríbela otra vez."
A_LA_VEZ = 8  # los hilos del web (`gunicorn.conf.py`)
LO_QUE_TARDA_ANOTAR = 0.3  # segundos, entre contar los intentos y anotar el suyo

Usuario = get_user_model()


class RevisionLenta:
    """`Usuario.check_password` detenida hasta `soltar`; anota si alguna corre dentro de una
    transacción, que tendría tomado el candado mientras revisa."""

    def __init__(self, monkeypatch):
        self._soltar = threading.Event()
        self.en_transaccion: list[bool] = []
        original = Usuario.check_password

        def detenida(usuario, contrasena):
            self.en_transaccion.append(connection.in_atomic_block)
            self._soltar.wait(timeout=hilos.ESPERA)
            return original(usuario, contrasena)

        monkeypatch.setattr(Usuario, "check_password", detenida)

    def soltar(self):
        self._soltar.set()


def _anotar_tarda(monkeypatch) -> None:
    """Entre contar los intentos y anotar el suyo pasa un rato: así la prueba ejercita siempre el
    candado."""
    original = IntentoFallido.save

    def tardada(intento, *args, **kwargs):
        time.sleep(LO_QUE_TARDA_ANOTAR)
        return original(intento, *args, **kwargs)

    monkeypatch.setattr(IntentoFallido, "save", tardada)


def _terminan(corriendo: list[hilos.Hilo], cuantos: int) -> bool:
    """¿Terminan al menos `cuantos`, sin soltar a los que revisan la contraseña?"""
    limite = time.monotonic() + hilos.PAUSA
    while time.monotonic() < limite:
        if sum(hilo.termina_en(0) for hilo in corriendo) >= cuantos:
            return True
        time.sleep(0.05)
    return False


def _las_pantallas(monkeypatch, envio, pasan: int) -> list[str]:
    """Manda `envio(n)` `A_LA_VEZ` veces a la vez, con la revisión detenida hasta que contestan
    los que no pasan, y devuelve lo que contestó cada uno."""
    _anotar_tarda(monkeypatch)
    revision = RevisionLenta(monkeypatch)
    corriendo = hilos.a_la_vez(*(lambda n=n: envio(n) for n in range(A_LA_VEZ)))
    try:
        sin_esperar = _terminan(corriendo, A_LA_VEZ - pasan)
    finally:
        revision.soltar()
    pantallas = [elemento(hilo.resultado().text, "#contenido") for hilo in corriendo]
    assert len(revision.en_transaccion) == pasan
    assert not any(revision.en_transaccion)
    assert sin_esperar, "los que ya no caben esperaron a los que revisaban su contraseña"
    return pantallas


def _entrar(usuario: str, contrasena: str, ip: str = "127.0.0.1"):
    datos = {"username": usuario, "password": contrasena}
    return Client().post(reverse("cuentas:entrar"), datos, REMOTE_ADDR=ip)


@pytest.mark.parametrize("previos, caben", [(0, 5), (4, 1)])
def test_a_la_vez_solo_se_revisan_las_entradas_que_caben_en_el_limite(monkeypatch, previos, caben):
    Usuario.objects.create_user("residente", password=CONTRASENA)
    for _ in range(previos):
        _entrar("residente", "equivocada-1")

    pantallas = _las_pantallas(
        monkeypatch, lambda n: _entrar("residente", f"equivocada-{n}"), caben
    )

    assert sum(INCORRECTA in pantalla for pantalla in pantallas) == caben
    assert sum(acceso.MENSAJE_DE_BLOQUEO in pantalla for pantalla in pantallas) == A_LA_VEZ - caben


def test_a_la_vez_desde_un_navegador_conocido_solo_se_revisan_las_que_caben(monkeypatch):
    """Su cuenta aparte tampoco pasa del límite: 5 por usuario y navegador, con un solo candado."""
    Usuario.objects.create_user("marta", password=CONTRASENA)
    valor = _entrar("marta", CONTRASENA).cookies[acceso.COOKIE_DEL_NAVEGADOR].value

    def desde_a(n: int):
        cliente = Client()
        cliente.cookies[acceso.COOKIE_DEL_NAVEGADOR] = valor
        datos = {"username": "marta", "password": f"equivocada-{n}"}
        return cliente.post(reverse("cuentas:entrar"), datos)

    pantallas = _las_pantallas(monkeypatch, desde_a, 5)

    assert sum(INCORRECTA in pantalla for pantalla in pantallas) == 5
    assert sum(acceso.MENSAJE_DE_BLOQUEO in pantalla for pantalla in pantallas) == A_LA_VEZ - 5
    assert not IntentoFallido.objects.filter(navegador="").exists()


@pytest.mark.parametrize("previos, caben", [(12, 8), (13, 7), (19, 1)])
def test_a_la_vez_y_con_usuarios_distintos_solo_se_revisan_las_que_caben_en_su_ip(
    monkeypatch, previos, caben
):
    for n in range(previos):
        _entrar(f"de-antes-{n}", "equivocada-1")
    for n in range(A_LA_VEZ):
        Usuario.objects.create_user(f"persona-{n}", password=CONTRASENA)

    pantallas = _las_pantallas(
        monkeypatch, lambda n: _entrar(f"persona-{n}", "equivocada-1"), caben
    )

    assert sum(INCORRECTA in pantalla for pantalla in pantallas) == caben
    assert sum(acceso.MENSAJE_DE_BLOQUEO in pantalla for pantalla in pantallas) == A_LA_VEZ - caben


@pytest.mark.parametrize("previos, caben", [(0, 5), (4, 1)])
def test_a_la_vez_solo_se_revisan_los_cambios_que_caben_en_el_limite(monkeypatch, previos, caben):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)
    clientes = [Client() for _ in range(A_LA_VEZ)]
    for cliente in clientes:
        cliente.force_login(residente)

    def envio(n: int):
        nueva = "mi-propia-contrasena-31"
        return clientes[n].post(
            reverse("cuentas:cambiar_contrasena"),
            {"old_password": f"equivocada-{n}", "new_password1": nueva, "new_password2": nueva},
        )

    for _ in range(previos):
        envio(0)

    pantallas = _las_pantallas(monkeypatch, envio, caben)

    assert sum(LA_ACTUAL_NO_ES in pantalla for pantalla in pantallas) == caben
    assert sum(acceso.MENSAJE_DE_BLOQUEO in pantalla for pantalla in pantallas) == A_LA_VEZ - caben


# --- Los dos candados, siempre en el mismo orden ------------------------------------------------


def _candados(anotar) -> list[str]:
    """Los textos de los candados que toma `anotar()`, en su orden."""
    with CaptureQueriesContext(connection) as consultas:
        assert anotar() is not None
    return [
        re.search(r"hashtextextended\('([^']*)'", consulta["sql"]).group(1)
        for consulta in consultas
        if "pg_advisory_xact_lock" in consulta["sql"]
    ]


def test_el_candado_de_la_ip_va_siempre_despues_del_del_usuario():
    """Quien tiene el de la IP ya no espera otro: dos intentos no se esperan uno al otro."""
    de_la_entrada = _candados(lambda: acceso.anotar_intento("Residente", "203.0.113.9"))

    assert de_la_entrada == ["entrada:residente", "ip:entrada:203.0.113.9"]
    # Sin IP conocida, y en «Cambiar contraseña», que no la cuenta, solo el del usuario.
    assert _candados(lambda: acceso.anotar_intento("residente")) == ["entrada:residente"]
    assert _candados(lambda: acceso.anotar_intento("residente", pantalla=acceso.CAMBIO)) == [
        "cambio:residente"
    ]


def test_desde_un_navegador_conocido_un_solo_candado_por_usuario_y_navegador():
    """Su cuenta no mira la IP: no toma su candado."""
    navegador = "0123456789abcdef" * 2

    candados = _candados(lambda: acceso.anotar_intento("Marta", "203.0.113.9", navegador=navegador))

    assert candados == [f"entrada:marta:{navegador}"]


def test_los_intentos_cruzados_de_dos_usuarios_y_dos_ip_terminan_todos(monkeypatch):
    """Los mismos dos usuarios desde las mismas dos IP, en todos los cruces y a la vez: ninguno se
    queda esperando a otro que lo espera."""
    _anotar_tarda(monkeypatch)
    cruces = [(usuario, ip) for usuario in ("ana", "beto") for ip in ("203.0.113.1", "203.0.113.2")]

    corriendo = hilos.a_la_vez(
        *(lambda c=cruce: acceso.anotar_intento(*c) for cruce in [*cruces, *reversed(cruces)])
    )

    assert all(hilo.resultado() is not None for hilo in corriendo)
    anotados = IntentoFallido.objects.values_list("usuario", "ip")
    assert sorted(anotados) == sorted(cruces * 2)
