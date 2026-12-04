"""Las asignaciones de roles de un usuario, agrupadas por obra con «Todas las obras» primero
(#333), en la lista de roles por usuario y en los roles de un usuario."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def como_admin(client):
    client.force_login(crear_administrador())
    return client


@pytest.fixture
def ana():
    """Residente en Real de Minas y en Arboleda, compras en Arboleda y dirección en todas. Se
    asigna en un orden que no es el de la pantalla: por nombre de obra, «Todas las obras» saldría
    al final (sin obra va después) y Real de Minas antes que Arboleda si se respetara la
    captura."""
    usuario = crear_usuario("ana")
    real = crear_obra("Real de Minas")
    arboleda = crear_obra("Bosques Arboleda")
    asignar(usuario, "residente", real)
    asignar(usuario, "residente", arboleda)
    asignar(usuario, "compras", arboleda)
    asignar(usuario, "direccion")
    return usuario, arboleda, real


def _obras(html: str) -> list[str]:
    return re.findall(r'data-obra-de-la-asignacion="([\w-]+)"', html)


def test_los_roles_de_un_usuario_van_por_obra_con_todas_las_obras_primero(como_admin, ana):
    usuario, arboleda, real = ana

    texto = como_admin.get(reverse("obras:roles_de_usuario", args=[usuario.pk])).text

    lista = elemento(texto, "[data-asignaciones]")
    assert _obras(lista) == ["todas", str(arboleda.pk), str(real.pk)]
    todas = elemento(lista, "[data-obra-de-la-asignacion=todas]")
    assert "Todas las obras" in todas and "Dirección" in todas
    assert "Residente" not in todas
    en_arboleda = elemento(lista, f"[data-obra-de-la-asignacion={arboleda.pk}]")
    assert "Bosques Arboleda" in en_arboleda
    roles = elementos(en_arboleda, "[data-rol-asignado]")
    assert ["Compras" in r for r in roles] == [True, False]
    assert ["Residente" in r for r in roles] == [False, True]
    # Sin «Rol en Obra» en cada renglón.
    assert all("Bosques Arboleda" not in r for r in roles)
    # Cada renglón conserva su botón para quitarlo.
    assert all("Quitar" in r for r in roles)
    en_real = elemento(lista, f"[data-obra-de-la-asignacion={real.pk}]")
    assert "Residente" in en_real and "Compras" not in en_real


def test_la_lista_de_roles_por_usuario_agrupa_igual(como_admin, ana):
    usuario, arboleda, real = ana
    sin_roles = crear_usuario("beto")

    texto = como_admin.get(reverse("obras:roles")).text

    renglon = elemento(texto, f"[data-usuario={usuario.pk}]")
    assert _obras(renglon) == ["todas", str(arboleda.pk), str(real.pk)]
    en_arboleda = elemento(renglon, f"[data-obra-de-la-asignacion={arboleda.pk}]")
    assert "Bosques Arboleda" in en_arboleda
    assert en_arboleda.index("Compras") < en_arboleda.index("Residente")
    assert "Dirección" not in en_arboleda
    en_real = elemento(renglon, f"[data-obra-de-la-asignacion={real.pk}]")
    assert "Residente" in en_real
    assert " en " not in en_real
    vacio = elemento(texto, f"[data-usuario={sin_roles.pk}]")
    assert "Sin roles" in vacio and "data-obra-de-la-asignacion" not in vacio
