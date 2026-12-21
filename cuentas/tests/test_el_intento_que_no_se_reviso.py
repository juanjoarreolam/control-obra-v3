"""El intento se anota antes de revisar la contraseña. Si la base se cae antes de que la revisión
conteste, ese intento no cuenta: solo cuentan las contraseñas que no eran (ADR 0004).

La base se cae de verdad: otra conexión termina la de la petición justo cuando va a correr la
consulta del caso."""

import re
from contextlib import contextmanager

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.urls import reverse

from cuentas import acceso
from cuentas.models import IntentoFallido
from tests import hilos
from tests.elementos import elemento

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CONTRASENA = "andamio-de-obra-27"
NUEVA = "mi-propia-contrasena-31"
MD5 = "django.contrib.auth.hashers.MD5PasswordHasher"
SCRYPT = "django.contrib.auth.hashers.ScryptPasswordHasher"

# Las consultas en que se cae la base.
AL_LIMPIAR_LOS_VIEJOS = r'^DELETE FROM "cuentas_intentofallido" WHERE .*"creado" <'
AL_LEER_AL_USUARIO = r'^SELECT .* FROM "cuentas_usuario" WHERE .*"username" ='
AL_RENOVAR_LA_HUELLA = r'^UPDATE "cuentas_usuario" SET "password"'
AL_BORRAR_EL_INTENTO = r'^DELETE FROM "cuentas_intentofallido" WHERE .*"id"'
AL_OLVIDAR_LOS_DEL_USUARIO = r'^DELETE FROM "cuentas_intentofallido" WHERE .*"usuario" ='

Usuario = get_user_model()


@pytest.fixture
def residente():
    return Usuario.objects.create_user("residente", password=CONTRASENA)


def _terminar(pid: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_terminate_backend(%s, 5000)", [pid])
        assert cursor.fetchone() == (True,)


@contextmanager
def _se_cae_la_base(consulta: str):
    """La base termina la conexión de la petición cuando va a correr la primera que coincide con
    `consulta`. Al salir la prueba suelta la suya, como el web al terminar cada petición."""
    pendientes = [consulta]

    def cortar(execute, sql, params, many, context):
        if pendientes and re.search(pendientes[0], sql):
            pendientes.clear()
            pid = connection.connection.info.backend_pid
            hilos.en_otro_hilo(lambda: _terminar(pid)).resultado()
        return execute(sql, params, many, context)

    try:
        with connection.execute_wrapper(cortar):
            yield
    finally:
        connection.close()
    assert not pendientes, f"nunca corrió {consulta}"


def _entrar(contrasena: str = CONTRASENA):
    datos = {"username": "residente", "password": contrasena}
    return Client(raise_request_exception=False).post(reverse("cuentas:entrar"), datos)


def _cambiar(cliente, actual: str = CONTRASENA):
    datos = {"old_password": actual, "new_password1": NUEVA, "new_password2": NUEVA}
    return cliente.post(reverse("cuentas:cambiar_contrasena"), datos)


def _bloqueado(respuesta) -> bool:
    return acceso.MENSAJE_DE_BLOQUEO in elemento(respuesta.text, "#contenido")


@pytest.mark.parametrize("consulta", [AL_LIMPIAR_LOS_VIEJOS, AL_LEER_AL_USUARIO])
def test_cinco_caidas_de_la_base_no_bloquean_a_quien_tecleo_bien_su_contrasena(residente, consulta):
    for _ in range(acceso.LIMITE_POR_USUARIO):
        with _se_cae_la_base(consulta):
            assert _entrar().status_code == 500
    assert not IntentoFallido.objects.exists()

    assert _entrar().status_code == 302

    # Control: las mismas veces, con la base bien y la contraseña mal, sí bloquean.
    for _ in range(acceso.LIMITE_POR_USUARIO):
        assert not _bloqueado(_entrar("equivocada-1"))
    assert _bloqueado(_entrar())


@pytest.mark.parametrize("consulta", [AL_BORRAR_EL_INTENTO, AL_OLVIDAR_LOS_DEL_USUARIO])
def test_si_la_base_se_cae_al_borrar_lo_que_acerto_se_borra_con_otra_conexion(residente, consulta):
    for _ in range(acceso.LIMITE_POR_USUARIO - 1):
        _entrar("equivocada-1")
    assert IntentoFallido.objects.count() == 4  # control: los que no eran, anotados

    with _se_cae_la_base(consulta):
        assert _entrar().status_code == 302

    assert not IntentoFallido.objects.exists()


def test_cinco_caidas_de_la_base_no_frenan_el_cambio_de_contrasena(residente, settings):
    # La huella guardada es de un algoritmo anterior: al revisarla se renueva, y ahí se cae.
    settings.PASSWORD_HASHERS = [SCRYPT, MD5]
    cliente = Client(raise_request_exception=False)
    cliente.force_login(residente)

    for _ in range(acceso.LIMITE_POR_USUARIO):
        with _se_cae_la_base(AL_RENOVAR_LA_HUELLA):
            assert _cambiar(cliente).status_code == 500
    assert not IntentoFallido.objects.exists()
    residente.refresh_from_db()
    assert residente.password.startswith("md5$")  # control: nada se guardó

    assert _cambiar(cliente).status_code == 302
    residente.refresh_from_db()
    assert residente.check_password(NUEVA)


def test_si_la_base_se_cae_al_acertar_la_actual_el_cambio_sigue(residente):
    cliente = Client(raise_request_exception=False)
    cliente.force_login(residente)
    for _ in range(acceso.LIMITE_POR_USUARIO - 1):
        _cambiar(cliente, "equivocada-1")
    assert IntentoFallido.objects.count() == 4

    with _se_cae_la_base(AL_OLVIDAR_LOS_DEL_USUARIO):
        assert _cambiar(cliente).status_code == 302

    assert not IntentoFallido.objects.exists()
    residente.refresh_from_db()
    assert residente.check_password(NUEVA)
