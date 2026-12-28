"""«Cambiar contraseña»: la nueva es distinta de la actual, guarda solo lo suyo y los fallos de la
actual tienen su propio límite, aparte del de la entrada (ADR 0004)."""

import re
from datetime import UTC, datetime, timedelta
from html import unescape

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cuentas import acceso, usuarios
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

ACTUAL = "andamio-de-obra-27"
NUEVA = "mi-propia-contrasena-31"
LA_ACTUAL_NO_ES = "La contraseña actual no es esa. Escríbela otra vez."

Usuario = get_user_model()


@pytest.fixture
def residente(client):
    """Residente con la sesión abierta y una contraseña propia."""
    usuario = Usuario.objects.create_user("residente", password=ACTUAL)
    client.force_login(usuario)
    return usuario


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(datetime(2026, 10, 15, 12, 0, tzinfo=UTC), tick=False)
    return time_machine


def cambiar(client, actual: str, nueva: str = NUEVA, otra_vez: str | None = None, **extra):
    datos = {"old_password": actual, "new_password1": nueva, "new_password2": otra_vez or nueva}
    return client.post(reverse("cuentas:cambiar_contrasena"), datos, **extra)


def entrar(client, usuario: str, contrasena: str):
    return client.post(reverse("cuentas:entrar"), {"username": usuario, "password": contrasena})


def en_la_pantalla(respuesta) -> str:
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "#contenido")


# --- La nueva es distinta de la actual ----------------------------------------------------------


def test_la_temporal_no_sirve_como_contrasena_propia(client):
    nuevo = Usuario.objects.create_user("jperez", password=ACTUAL, debe_cambiar_contrasena=True)
    client.force_login(nuevo)

    respuesta = cambiar(client, ACTUAL, ACTUAL)

    assert "Elige una distinta de la temporal." in en_la_pantalla(respuesta)
    nuevo.refresh_from_db()
    assert nuevo.debe_cambiar_contrasena
    assert client.get(reverse("inicio")).url == reverse("cuentas:cambiar_contrasena")

    # Control: con otra, la app deja de pedir el cambio.
    assert cambiar(client, ACTUAL, NUEVA).status_code == 302
    nuevo.refresh_from_db()
    assert not nuevo.debe_cambiar_contrasena
    assert nuevo.check_password(NUEVA)


def test_quien_la_cambia_por_su_gusto_tampoco_repite_la_actual(client, residente):
    pantalla = en_la_pantalla(cambiar(client, ACTUAL, ACTUAL))

    assert "Elige una distinta de la actual." in pantalla
    assert "temporal" not in pantalla


def test_solo_se_compara_con_la_actual_cuando_la_actual_es_correcta(client, residente):
    """Con la actual mal tecleada, la pantalla no dice si la nueva es la que ya tiene."""
    pantalla = en_la_pantalla(cambiar(client, "equivocada-1", ACTUAL))

    assert LA_ACTUAL_NO_ES in pantalla
    assert "Elige una distinta" not in pantalla


# --- Lo que la pantalla pide y dónde dice el error ----------------------------------------------


def campo(pantalla: str, nombre: str) -> tuple[str, str]:
    """La etiqueta y la ayuda con que se pide el campo (vacía si no lleva)."""
    (etiqueta,) = re.findall(rf'<label for="id_{nombre}">([^<]*)</label>', pantalla)
    ayuda = elementos(pantalla, f"#id_{nombre}_helptext")
    return etiqueta.rstrip(":"), texto(ayuda[0]) if ayuda else ""


def errores(pantalla: str) -> dict[str, list[str]]:
    """Lo que dice cada campo en su lista de errores; solo los que traen."""
    campos = ("old_password", "new_password1", "new_password2")
    listas = {nombre: elementos(pantalla, f"#id_{nombre}_error") for nombre in campos}
    return {
        nombre: [unescape(e) for e in re.findall(r"<li>([^<]*)</li>", lista[0])]
        for nombre, lista in listas.items()
        if lista
    }


def test_con_los_campos_vacios_pide_ocho_caracteres_sin_dar_errores(client):
    nuevo = Usuario.objects.create_user("jperez", password=ACTUAL, debe_cambiar_contrasena=True)
    client.force_login(nuevo)

    pantalla = en_la_pantalla(client.get(reverse("cuentas:cambiar_contrasena")))

    assert campo(pantalla, "old_password") == ("Contraseña actual", "")
    assert campo(pantalla, "new_password1") == (
        "Contraseña nueva",
        "Al menos 8 caracteres, y que no sea una muy usada, como 12345678.",
    )
    assert campo(pantalla, "new_password2") == ("Escríbela otra vez", "")
    assert errores(pantalla) == {}


@pytest.mark.parametrize("nueva", ["12345678", "obra7"], ids=["muy_usada", "corta"])
def test_lo_que_falla_de_la_nueva_sale_bajo_la_nueva(client, residente, nueva):
    dicen = errores(en_la_pantalla(cambiar(client, ACTUAL, nueva)))

    assert list(dicen) == ["new_password1"]
    residente.refresh_from_db()
    assert residente.check_password(ACTUAL)


def test_que_no_coinciden_sale_bajo_la_repetida(client, residente):
    dicen = errores(en_la_pantalla(cambiar(client, ACTUAL, NUEVA, "otra-distinta-31")))

    assert list(dicen) == ["new_password2"]


# --- Cambiarla no toca lo demás del usuario -----------------------------------------------------


def test_cambiar_la_contrasena_no_deshace_lo_que_el_administrador_cambia_mientras_tanto(
    client, monkeypatch
):
    """Mientras se revisa la actual, el administrador da de baja a la persona y le quita la
    administración: el cambio guarda solo la contraseña, y que ya no es temporal."""
    admin = Usuario.objects.create_user("admin", password=ACTUAL, es_administrador=True)
    nuevo = Usuario.objects.create_user(
        "jperez", password=ACTUAL, es_administrador=True, debe_cambiar_contrasena=True
    )
    client.force_login(nuevo)
    original, hechos = Usuario.check_password, []

    def mientras_tanto(usuario, contrasena):
        if not hechos:
            hechos.append(usuarios.cambiar(admin, nuevo, is_active=False, es_administrador=False))
        return original(usuario, contrasena)

    monkeypatch.setattr(Usuario, "check_password", mientras_tanto)

    assert cambiar(client, ACTUAL).status_code == 302

    assert hechos == [{"is_active": [True, False], "es_administrador": [True, False]}]
    nuevo.refresh_from_db()
    assert (nuevo.is_active, nuevo.es_administrador) == (False, False)
    assert nuevo.check_password(NUEVA)  # control: lo suyo sí se guardó
    assert not nuevo.debe_cambiar_contrasena


def test_el_cambio_va_en_un_solo_guardado_y_conserva_la_sesion(client, residente):
    with CaptureQueriesContext(connection) as consultas:
        assert cambiar(client, ACTUAL).status_code == 302

    (guardado,) = [c["sql"] for c in consultas if c["sql"].startswith('UPDATE "cuentas_usuario"')]
    columnas = guardado.partition(" WHERE ")[0]
    assert '"password"' in columnas and '"debe_cambiar_contrasena"' in columnas
    assert '"is_active"' not in columnas
    assert client.get(reverse("inicio")).status_code == 200  # su sesión sigue abierta


# --- Los fallos de la actual tienen su propio límite --------------------------------------------


def test_cinco_fallos_de_la_actual_frenan_el_cambio_15_minutos(client, residente, reloj):
    for _ in range(5):
        pantalla = en_la_pantalla(cambiar(client, "equivocada-1"))
        assert LA_ACTUAL_NO_ES in pantalla
        assert acceso.MENSAJE_DE_BLOQUEO not in pantalla

    assert acceso.MENSAJE_DE_BLOQUEO in en_la_pantalla(cambiar(client, ACTUAL))
    residente.refresh_from_db()
    assert residente.check_password(ACTUAL)

    reloj.shift(timedelta(minutes=14))
    assert acceso.MENSAJE_DE_BLOQUEO in en_la_pantalla(cambiar(client, ACTUAL))

    reloj.shift(timedelta(minutes=1, seconds=1))
    assert cambiar(client, ACTUAL).status_code == 302
    residente.refresh_from_db()
    assert residente.check_password(NUEVA)


def test_cuatro_fallos_de_la_actual_no_frenan_y_acertar_reinicia_la_cuenta(client, residente):
    for _ in range(4):
        cambiar(client, "equivocada-1")
    # La actual es correcta aunque la nueva no pase: la cuenta empieza de nuevo.
    assert acceso.MENSAJE_DE_BLOQUEO not in en_la_pantalla(cambiar(client, ACTUAL, "corta"))
    for _ in range(4):
        cambiar(client, "equivocada-1")

    assert cambiar(client, ACTUAL).status_code == 302


def test_los_fallos_de_la_actual_no_bloquean_la_entrada(client, residente):
    for _ in range(acceso.LIMITE_POR_IP + 1):
        cambiar(client, "equivocada-1")
    assert acceso.MENSAJE_DE_BLOQUEO in en_la_pantalla(cambiar(client, ACTUAL))  # control
    client.logout()

    assert entrar(client, "residente", ACTUAL).status_code == 302
    assert "_auth_user_id" in client.session


def test_los_fallos_de_la_entrada_no_frenan_el_cambio(client, residente):
    otro = type(client)()
    for _ in range(5):
        entrar(otro, "residente", "equivocada-1")
    bloqueada = entrar(otro, "residente", ACTUAL)
    assert acceso.MENSAJE_DE_BLOQUEO in en_la_pantalla(bloqueada)  # control

    assert cambiar(client, ACTUAL).status_code == 302


def test_los_fallos_de_uno_no_frenan_el_cambio_de_otro(client, residente):
    for _ in range(5):
        cambiar(client, "equivocada-1")
    client.force_login(Usuario.objects.create_user("compras", password=ACTUAL))

    assert cambiar(client, ACTUAL).status_code == 302


def test_el_cambio_del_admin_de_emergencia_lleva_el_mismo_limite(client):
    soporte = Usuario.objects.create_superuser("soporte", password=ACTUAL)
    client.force_login(soporte)
    url = reverse("admin:password_change")

    def por_el_admin(actual: str):
        datos = {"old_password": actual, "new_password1": NUEVA, "new_password2": NUEVA}
        return client.post(url, datos)

    for _ in range(5):
        assert LA_ACTUAL_NO_ES in por_el_admin("equivocada-1").text

    assert acceso.MENSAJE_DE_BLOQUEO in por_el_admin(ACTUAL).text
    soporte.refresh_from_db()
    assert soporte.check_password(ACTUAL)
