"""Pantallas de roles del administrador y su historial de cambios."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.models import Cambio, Rol
from tests.elementos import elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return get_user_model().objects.create_user("admin", password="x", es_administrador=True)


@pytest.fixture
def como_admin(client, admin):
    client.force_login(admin)
    return client


def test_los_roles_de_serie_vienen_con_la_app(como_admin):
    """Subcontratista y destajista eran roles de usuarios de un contratista (ADR 0017)."""
    texto = como_admin.get(reverse("cuentas:roles")).text

    renglones = " ".join(elementos(texto, "[data-nombre-del-rol]"))
    for nombre in [
        "Dirección",
        "Control de obra",
        "Residente",
        "Compras",
        "Almacenista",
        "Contabilidad",
        "Recursos humanos",
    ]:
        assert nombre in renglones
    assert "Subcontratista" not in texto
    assert "Destajista" not in texto


def test_ningun_rol_valida_avance_y_la_accion_ya_no_esta_en_el_catalogo():
    """La validación del avance reportado se fue con los contratistas (ADR 0017); capturar
    avance sigue en residente y control de obra."""
    assert "avance.validar" not in Accion.values
    assert Accion.CAPTURAR_AVANCE in Accion.values
    assert not Rol.objects.filter(permisos__contains=["avance.validar"]).exists()
    capturan = Rol.objects.filter(permisos__contains=["avance.capturar"])
    assert {rol.clave for rol in capturan} == {"control-de-obra", "residente"}


def test_el_administrador_crea_un_rol_y_queda_en_el_historial(como_admin, admin):
    como_admin.post(
        reverse("cuentas:rol_nuevo"),
        {"nombre": "Gerente de compras", "permisos": ["pedidos.ver", "pedidos.autorizar"]},
    )

    rol = Rol.objects.get(nombre="Gerente de compras")
    assert sorted(rol.permisos) == ["pedidos.autorizar", "pedidos.ver"]
    cambio = Cambio.objects.first()
    assert cambio.quien == admin
    assert "Creó el rol Gerente de compras" in cambio.descripcion
    assert Accion.AUTORIZAR_PEDIDOS.label in cambio.descripcion


def test_cambiar_los_permisos_de_un_rol_queda_en_el_historial(como_admin):
    residente = Rol.objects.get(clave="residente")
    permisos = [p for p in residente.permisos if p != "costos.ver"] + ["bolsa.ver"]

    como_admin.post(
        reverse("cuentas:rol", args=[residente.pk]), {"nombre": "Residente", "permisos": permisos}
    )

    cambio = Cambio.objects.first()
    assert cambio.detalle["agrego"] == ["bolsa.ver"]
    assert cambio.detalle["quito"] == ["costos.ver"]
    assert f"agregó {Accion.VER_BOLSA.label}" in cambio.descripcion
    assert f"quitó {Accion.VER_COSTOS.label}" in cambio.descripcion
    guardados = Rol.objects.get(pk=residente.pk).permisos
    assert "bolsa.ver" in guardados and "costos.ver" not in guardados
    pantalla = como_admin.get(reverse("cuentas:rol", args=[residente.pk])).text
    assert "checked" in _casilla(pantalla, "bolsa.ver")
    assert "checked" not in _casilla(pantalla, "costos.ver")


def test_el_editor_de_roles_no_reparte_facultades_del_administrador(como_admin):
    respuesta = como_admin.post(
        reverse("cuentas:rol_nuevo"),
        {"nombre": "Colado", "permisos": ["usuarios.administrar"]},
    )

    assert respuesta.status_code == 200
    assert not Rol.objects.filter(nombre="Colado").exists()
    assert Accion.ADMINISTRAR_USUARIOS.label not in respuesta.text


def test_el_historial_muestra_los_cambios_del_mas_reciente_al_mas_antiguo(client, admin):
    """El primero lo hizo otra administradora: en su renglón va ella, no quien pide la página."""
    jefa = get_user_model().objects.create_user("jefa", password="x", es_administrador=True)
    client.force_login(jefa)
    client.post(reverse("cuentas:rol_nuevo"), {"nombre": "Primero", "permisos": []})
    client.force_login(admin)
    client.post(reverse("cuentas:rol_nuevo"), {"nombre": "Segundo", "permisos": []})

    texto = client.get(reverse("cuentas:historial")).text

    segundo, primero = elementos(texto, "[data-cambio]")
    assert "Creó el rol Segundo" in segundo and "Creó el rol Primero" in primero
    assert "admin" in segundo and "jefa" not in segundo
    assert "jefa" in primero and "admin" not in primero


def _casilla(html: str, permiso: str) -> str:
    """La casilla del permiso en el formulario del rol."""
    (casilla,) = re.findall(rf'<input[^>]*value="{re.escape(permiso)}"[^>]*>', html)
    return casilla
