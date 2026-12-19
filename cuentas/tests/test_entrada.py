"""Entrada y salida con usuario y contraseña, bloqueo por intentos y límite por IP (ADR 0004)."""

from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import reverse

from cuentas import acceso

pytestmark = pytest.mark.django_db

CONTRASENA = "andamio-de-obra-27"
OTRA_IP = "203.0.113.9"


@pytest.fixture
def residente():
    return get_user_model().objects.create_user(username="residente", password=CONTRASENA)


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(datetime(2026, 10, 15, 12, 0, tzinfo=UTC), tick=False)
    return time_machine


def entrar(client, usuario, contrasena, **extra):
    return client.post(
        reverse("cuentas:entrar"), {"username": usuario, "password": contrasena}, **extra
    )


def dentro(client) -> bool:
    return "_auth_user_id" in client.session


def test_un_usuario_creado_por_consola_entra_y_sale(client, monkeypatch):
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", CONTRASENA)
    call_command("createsuperuser", "--noinput", "--username=laura", "--email=", verbosity=0)

    respuesta = entrar(client, "laura", CONTRASENA)

    assert respuesta.status_code == 302
    assert respuesta.url == reverse("inicio")
    assert dentro(client)
    assert "laura" in client.get(reverse("inicio")).text

    respuesta = client.post(reverse("cuentas:salir"))

    assert respuesta.url == reverse("cuentas:entrar")
    assert not dentro(client)


def test_salir_pide_al_navegador_olvidar_las_paginas_guardadas(client, residente):
    """Para que «Atrás» no regrese a una pantalla ya vista. Solo al salir: las demás conservan lo
    que el navegador guarda, porque hay capturas que vuelven con «Atrás» a lo escrito."""
    entrar(client, "residente", CONTRASENA)
    en_uso = client.get(reverse("inicio"))

    salida = client.post(reverse("cuentas:salir"))

    assert salida.headers["Clear-Site-Data"] == '"cache"'
    assert en_uso.status_code == 200
    assert "Clear-Site-Data" not in en_uso.headers


def test_salir_desde_el_admin_de_emergencia_tambien_las_olvida(client):
    soporte = get_user_model().objects.create_superuser(username="soporte", password=CONTRASENA)
    client.force_login(soporte)
    en_uso = client.get(reverse("admin:index"))
    assert f'action="{reverse("admin:logout")}"' in en_uso.text
    assert "Clear-Site-Data" not in en_uso.headers

    salida = client.post(reverse("admin:logout"))

    assert salida.headers["Clear-Site-Data"] == '"cache"'
    assert salida.url == reverse("cuentas:entrar")
    assert not dentro(client)


def test_sin_sesion_toda_pantalla_manda_a_entrar(client):
    respuesta = client.get(reverse("inicio"))

    assert respuesta.status_code == 302
    assert respuesta.url == f"{reverse('cuentas:entrar')}?next=/"


def test_la_pantalla_de_entrada_pinta_con_csp(client):
    respuesta = client.get(reverse("cuentas:entrar"))

    assert respuesta.status_code == 200
    assert "Contraseña" in respuesta.text
    assert "script-src 'self'" in respuesta.headers["Content-Security-Policy"]


def test_contrasena_incorrecta_no_entra(client, residente):
    respuesta = entrar(client, "residente", "otra-cosa-123")

    assert respuesta.status_code == 200
    assert "Usuario o contraseña incorrectos." in respuesta.text
    assert not dentro(client)


def test_la_sesion_dura_30_dias_y_se_renueva_con_el_uso(client, residente, reloj):
    entrar(client, "residente", CONTRASENA)
    assert client.session.get_expiry_age() == timedelta(days=30).total_seconds()

    reloj.shift(timedelta(days=29))
    assert client.get(reverse("inicio")).status_code == 200
    reloj.shift(timedelta(days=29))

    assert client.get(reverse("inicio")).status_code == 200


def test_la_sesion_caduca_tras_30_dias_sin_uso(client, residente, reloj):
    entrar(client, "residente", CONTRASENA)

    reloj.shift(timedelta(days=30, minutes=1))

    assert client.get(reverse("inicio")).status_code == 302


def test_cinco_intentos_fallidos_bloquean_15_minutos(client, residente, reloj):
    for _ in range(5):
        entrar(client, "residente", "equivocada-1")

    respuesta = entrar(client, "residente", CONTRASENA)

    assert acceso.MENSAJE_DE_BLOQUEO in respuesta.text
    assert not dentro(client)

    reloj.shift(timedelta(minutes=14))
    entrar(client, "residente", CONTRASENA)
    assert not dentro(client)

    reloj.shift(timedelta(minutes=1, seconds=1))
    entrar(client, "residente", CONTRASENA)
    assert dentro(client)


def test_cuatro_intentos_fallidos_no_bloquean(client, residente):
    for _ in range(4):
        entrar(client, "residente", "equivocada-1")

    entrar(client, "residente", CONTRASENA)

    assert dentro(client)


def test_el_bloqueo_no_distingue_mayusculas_ni_se_alarga_al_insistir(client, residente, reloj):
    for _ in range(5):
        entrar(client, "RESIDENTE", "equivocada-1")
    bloqueado = entrar(client, "residente", CONTRASENA)

    assert not dentro(client)
    assert acceso.MENSAJE_DE_BLOQUEO in bloqueado.text

    reloj.shift(timedelta(minutes=10))
    for _ in range(3):
        entrar(client, "residente", "equivocada-1")

    reloj.shift(timedelta(minutes=5, seconds=1))
    entrar(client, "residente", CONTRASENA)

    assert dentro(client)


def test_los_fallos_viejos_no_suman_al_bloqueo(client, residente, reloj):
    for _ in range(4):
        entrar(client, "residente", "equivocada-1")
    reloj.shift(timedelta(minutes=16))
    entrar(client, "residente", "equivocada-1")

    entrar(client, "residente", CONTRASENA)

    assert dentro(client)


def test_entrar_con_exito_reinicia_la_cuenta(client, residente):
    for _ in range(4):
        entrar(client, "residente", "equivocada-1")
    entrar(client, "residente", CONTRASENA)
    client.post(reverse("cuentas:salir"))
    for _ in range(4):
        entrar(client, "residente", "equivocada-1")

    entrar(client, "residente", CONTRASENA)

    assert dentro(client)


def test_el_admin_de_emergencia_tambien_respeta_el_bloqueo(client, reloj):
    get_user_model().objects.create_superuser(username="admin", password=CONTRASENA)
    for _ in range(5):
        entrar(client, "admin", "equivocada-1")

    client.post(reverse("admin:login"), {"username": "admin", "password": CONTRASENA, "next": "/"})

    assert not dentro(client)


def test_acertar_no_deja_anotado_el_intento(client):
    """El intento se anota antes de revisar la contraseña y se borra si acierta, aunque después la
    pantalla no lo deje pasar: el admin de emergencia no abre a quien no es staff."""
    get_user_model().objects.create_user(username="residente", password=CONTRASENA)
    al_admin = {"username": "residente", "password": CONTRASENA, "next": "/"}
    for _ in range(acceso.LIMITE_POR_USUARIO + 1):
        client.post(reverse("admin:login"), al_admin)
        assert not dentro(client)

    entrar(client, "residente", CONTRASENA)

    assert dentro(client)


def test_muchos_fallos_desde_una_ip_la_bloquean(client, residente, reloj):
    for numero in range(acceso.LIMITE_POR_IP):
        entrar(client, f"alguien-{numero % 4}", "equivocada-1")

    entrar(client, "residente", CONTRASENA)
    assert not dentro(client)

    entrar(client, "residente", CONTRASENA, REMOTE_ADDR=OTRA_IP)
    assert dentro(client)


@pytest.mark.parametrize(
    ("proxies", "reenviado", "esperada"),
    [
        (0, "198.51.100.1", "10.0.0.1"),
        (1, "198.51.100.1, 198.51.100.2", "198.51.100.2"),
        (2, "198.51.100.1, 198.51.100.2", "198.51.100.1"),
        (1, "basura", None),
        (1, "", "10.0.0.1"),
    ],
)
def test_ip_del_cliente_tras_proxies(settings, proxies, reenviado, esperada):
    settings.PROXIES_DE_CONFIANZA = proxies
    peticion = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR=reenviado)

    assert acceso.ip_del_cliente(peticion) == esperada


@pytest.mark.parametrize("contrasena", ["corta1!", "password123", "12345678"])
def test_contrasenas_rechazadas(contrasena):
    with pytest.raises(ValidationError):
        validate_password(contrasena)


def test_contrasena_de_8_caracteres_no_comun_se_acepta():
    validate_password("grua-7x!")
