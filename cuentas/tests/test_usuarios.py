"""Pantallas de usuarios del administrador y su historial de cambios."""

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse

from cuentas import usuarios
from cuentas.models import Cambio, Contratista
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

CONTRASENA = "andamio-de-obra-27"
TEMPORAL = "temporal-de-obra-31"

Usuario = get_user_model()


@pytest.fixture
def admin():
    return Usuario.objects.create_user("admin", password=CONTRASENA, es_administrador=True)


@pytest.fixture
def como_admin(client, admin):
    client.force_login(admin)
    return client


def entrar(client, usuario, contrasena):
    return client.post(reverse("cuentas:entrar"), {"username": usuario, "password": contrasena})


def alta(client, **datos):
    datos = {"username": "jperez", "first_name": "Juan", "last_name": "Pérez", "email": ""} | datos
    datos.setdefault("contrasena", TEMPORAL)
    return client.post(reverse("cuentas:usuario_nuevo"), datos)


def ultimo_cambio() -> Cambio:
    return Cambio.objects.first()


@pytest.mark.parametrize(
    "nombre", ["cuentas:usuarios", "cuentas:usuario_nuevo", "cuentas:roles", "cuentas:historial"]
)
def test_solo_el_administrador_entra_a_las_pantallas_de_usuarios(client, admin, nombre):
    client.force_login(Usuario.objects.create_user("residente", password=CONTRASENA))
    assert client.get(reverse(nombre)).status_code == 403

    client.force_login(admin)
    assert client.get(reverse(nombre)).status_code == 200


def test_el_administrador_da_de_alta_un_usuario(como_admin, admin, client):
    formulario = como_admin.get(reverse("cuentas:usuario_nuevo")).text
    assert 'name="username"' in formulario
    assert 'name="contratista"' not in formulario  # Todo usuario es de la constructora.

    respuesta = alta(como_admin)

    assert respuesta.status_code == 302
    nuevo = Usuario.objects.get(username="jperez")
    lista = como_admin.get(reverse("cuentas:usuarios")).text
    # En su renglón: el mensaje del alta también dice «jperez».
    renglon = elemento(lista, f"[data-usuario={nuevo.pk}]")
    assert "jperez" in renglon
    assert "Interno" not in renglon and "Externo" not in renglon
    cambio = ultimo_cambio()
    assert (cambio.quien, cambio.usuario) == (admin, nuevo)
    assert "Dio de alta a jperez" in cambio.descripcion

    client.logout()
    entrar(client, "jperez", TEMPORAL)
    assert "_auth_user_id" in client.session


def test_el_alta_rechaza_contrasenas_debiles(como_admin):
    respuesta = alta(como_admin, contrasena="123")

    assert respuesta.status_code == 200
    assert not Usuario.objects.filter(username="jperez").exists()


def test_quien_entra_con_contrasena_temporal_debe_cambiarla(como_admin, client):
    alta(como_admin)
    client.logout()
    entrar(client, "jperez", TEMPORAL)

    respuesta = client.get(reverse("inicio"))
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("cuentas:cambiar_contrasena")

    nueva = "mi-propia-contrasena-31"
    client.post(
        reverse("cuentas:cambiar_contrasena"),
        {"old_password": TEMPORAL, "new_password1": nueva, "new_password2": nueva},
    )

    assert client.get(reverse("inicio")).status_code == 200
    assert not Usuario.objects.get(username="jperez").debe_cambiar_contrasena


def test_el_administrador_restablece_una_contrasena(como_admin, admin, client):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)

    como_admin.post(reverse("cuentas:restablecer", args=[residente.pk]), {"contrasena": TEMPORAL})

    cambio = ultimo_cambio()
    assert (cambio.quien, cambio.usuario) == (admin, residente)
    assert "Restableció la contraseña de residente" in cambio.descripcion
    assert TEMPORAL not in cambio.descripcion and TEMPORAL not in str(cambio.detalle)
    client.logout()
    entrar(client, "residente", TEMPORAL)
    assert client.get(reverse("inicio")).url == reverse("cuentas:cambiar_contrasena")


def test_cada_cambio_de_un_usuario_queda_en_el_historial(como_admin, admin):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)

    como_admin.post(
        reverse("cuentas:usuario", args=[residente.pk]),
        {
            "first_name": "Ana",
            "last_name": "",
            "email": "",
            "es_administrador": "on",
            # is_active sin marcar: se desactiva.
        },
    )

    residente.refresh_from_db()
    assert residente.es_administrador
    assert not residente.is_active
    cambio = ultimo_cambio()
    assert cambio.usuario == residente
    assert cambio.detalle["es_administrador"] == [False, True]
    assert cambio.detalle["is_active"] == [True, False]
    assert cambio.detalle["first_name"] == ["", "Ana"]
    assert cambio.descripcion == (
        "Dio de baja a residente. También cambió Nombre: (vacío) → Ana; Administrador: no → sí."
    )


def _guardar_la_ficha(client, usuario, **datos) -> list[str]:
    """Guarda la ficha con los datos que ya tiene y `datos`; lo que dice la app."""
    ya_tiene = {c: getattr(usuario, c) for c in ("first_name", "last_name", "email", "telefono")}
    url = reverse("cuentas:usuario", args=[usuario.pk])
    respuesta = client.post(url, ya_tiene | datos, follow=True)
    return mensajes(respuesta.text)


def test_la_baja_y_la_reactivacion_se_llaman_asi_en_la_pantalla_y_en_el_historial(como_admin):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)
    ficha = como_admin.get(reverse("cuentas:usuario", args=[residente.pk])).text
    assert texto(elemento(ficha, "#id_is_active_helptext")) == (
        "Desmárcalo para darlo de baja: ya no podrá entrar. Lo que capturó se queda."
    )

    dice = _guardar_la_ficha(como_admin, residente)  # «Activo» sin marcar

    assert dice == ["residente quedó dado de baja: ya no puede entrar."]
    assert ultimo_cambio().descripcion == "Dio de baja a residente."

    dice = _guardar_la_ficha(como_admin, residente, is_active="on")

    assert dice == ["Usuario residente guardado."]
    assert ultimo_cambio().descripcion == "Reactivó a residente."

    # Control: un cambio de otro dato no habla de la baja, y lo dice con su etiqueta.
    dice = _guardar_la_ficha(como_admin, residente, is_active="on", telefono="55 1111 1111")

    assert dice == ["Usuario residente guardado."]
    assert ultimo_cambio().descripcion == ("Cambió a residente: Teléfono: (vacío) → 55 1111 1111.")


def test_el_cambio_de_un_usuario_no_tiene_contratista(como_admin):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)

    formulario = como_admin.get(reverse("cuentas:usuario", args=[residente.pk])).text

    assert 'name="first_name"' in formulario
    assert 'name="contratista"' not in formulario


def test_el_historial_va_en_paginas_de_100_con_las_ligas_al_pie(como_admin, admin):
    """Con más de 100 cambios, el pie de la primera página (`templates/_paginas.html`, el mismo
    de «Pedidos de la obra») liga a la segunda, y el de la segunda, de regreso."""
    Cambio.objects.bulk_create(Cambio(quien=admin, descripcion=f"Cambio {n}") for n in range(101))
    url = reverse("cuentas:historial")

    primera = elemento(como_admin.get(url).text, "[data-paginas]")
    segunda = elemento(como_admin.get(f"{url}?pagina=2").text, "[data-paginas]")

    assert "Página 1 de 2" in texto(primera) and "Más recientes" not in texto(primera)
    assert 'href="?pagina=2">Más antiguos</a>' in primera
    assert "Página 2 de 2" in texto(segunda) and "Más antiguos" not in texto(segunda)
    assert 'href="?pagina=1">Más recientes</a>' in segunda


def test_guardar_sin_cambios_no_llena_el_historial(como_admin):
    residente = Usuario.objects.create_user("residente", password=CONTRASENA)
    antes = Cambio.objects.count()

    como_admin.post(
        reverse("cuentas:usuario", args=[residente.pk]),
        {"first_name": "", "last_name": "", "email": "", "is_active": "on"},
    )

    assert Cambio.objects.count() == antes


@pytest.mark.parametrize(
    "cambio",
    [
        {"is_active": "on"},  # Se quita la facultad de administrador.
        {"es_administrador": "on"},  # Se desactiva.
    ],
)
def test_siempre_queda_al_menos_un_administrador_activo(como_admin, admin, cambio):
    datos = {"first_name": "", "last_name": "", "email": ""} | cambio

    respuesta = como_admin.post(reverse("cuentas:usuario", args=[admin.pk]), datos)

    assert respuesta.status_code == 200
    assert "al menos un administrador activo" in respuesta.text
    admin.refresh_from_db()
    assert admin.es_administrador
    assert admin.is_active


def test_el_administrador_da_de_alta_contratistas(como_admin, client):
    como_admin.post(reverse("cuentas:contratistas"), {"nombre": "Herrería Hermanos Soto"})

    contratista = Contratista.objects.get(nombre="Herrería Hermanos Soto")
    lista = como_admin.get(reverse("cuentas:contratistas")).text
    # En su renglón: el mensaje del alta también trae el nombre.
    assert "Herrería Hermanos Soto" in elemento(lista, f"[data-contratista={contratista.pk}]")

    client.force_login(Usuario.objects.create_user("residente", password=CONTRASENA))
    assert client.get(reverse("cuentas:contratistas")).status_code == 403


# Superusuarios y staff: solo los cambia un superusuario (ADR 0004).

TECNICOS = [{"is_superuser": True}, {"is_staff": True}]


@pytest.mark.parametrize("tecnico", TECNICOS, ids=["superusuario", "staff"])
def test_un_administrador_no_restablece_la_contrasena_de_un_superusuario_ni_de_staff(
    como_admin, tecnico
):
    soporte = Usuario.objects.create_user("soporte", password=CONTRASENA, **tecnico)
    url = reverse("cuentas:restablecer", args=[soporte.pk])

    pantalla = como_admin.get(url, follow=True)
    directo = como_admin.post(url, {"contrasena": TEMPORAL}, follow=True)

    for respuesta in (pantalla, directo):
        assert respuesta.status_code == 200
        assert "solo los cambia un superusuario" in respuesta.text
        assert 'name="contrasena"' not in respuesta.text
    soporte.refresh_from_db()
    assert soporte.check_password(CONTRASENA)
    assert not soporte.debe_cambiar_contrasena


@pytest.mark.parametrize("tecnico", TECNICOS, ids=["superusuario", "staff"])
def test_un_administrador_no_edita_a_un_superusuario_ni_a_staff(como_admin, tecnico):
    soporte = Usuario.objects.create_user("soporte", password=CONTRASENA, **tecnico)
    url = reverse("cuentas:usuario", args=[soporte.pk])
    datos = {"first_name": "Intruso", "last_name": "", "email": "", "is_active": ""}

    pantalla = como_admin.get(url, follow=True)
    directo = como_admin.post(url, datos, follow=True)

    for respuesta in (pantalla, directo):
        assert "solo los cambia un superusuario" in respuesta.text
        assert 'name="first_name"' not in respuesta.text
    soporte.refresh_from_db()
    assert soporte.first_name == ""
    assert soporte.is_active


def test_la_lista_de_usuarios_no_ofrece_editar_superusuarios_ni_staff(como_admin, admin):
    superusuario = Usuario.objects.create_user("soporte", password=CONTRASENA, is_superuser=True)
    staff = Usuario.objects.create_user("tecnico", password=CONTRASENA, is_staff=True)

    lista = como_admin.get(reverse("cuentas:usuarios")).text

    for tecnico in (superusuario, staff):
        assert reverse("cuentas:usuario", args=[tecnico.pk]) not in lista
        assert reverse("cuentas:restablecer", args=[tecnico.pk]) not in lista
    assert reverse("cuentas:usuario", args=[admin.pk]) in lista
    assert lista.count("solo los cambia un superusuario") == 2


def test_el_servicio_rechaza_cambiar_un_superusuario_si_no_lo_pide_otro_superusuario(admin):
    soporte = Usuario.objects.create_user("soporte", password=CONTRASENA, is_superuser=True)

    with pytest.raises(ValidationError, match="solo los cambia un superusuario"):
        usuarios.restablecer_contrasena(admin, soporte, TEMPORAL)
    with pytest.raises(ValidationError, match="solo los cambia un superusuario"):
        usuarios.cambiar(admin, soporte, first_name="Intruso")

    soporte.refresh_from_db()
    assert soporte.check_password(CONTRASENA)
    assert soporte.first_name == ""


def test_un_superusuario_si_cambia_a_otro_superusuario():
    tecnico = Usuario.objects.create_superuser("tecnico", password=CONTRASENA)
    soporte = Usuario.objects.create_superuser("soporte", password=CONTRASENA)

    usuarios.restablecer_contrasena(tecnico, soporte, TEMPORAL)
    usuarios.cambiar(tecnico, soporte, first_name="Ana")

    soporte.refresh_from_db()
    assert soporte.check_password(TEMPORAL)
    assert soporte.first_name == "Ana"
