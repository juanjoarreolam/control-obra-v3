"""Quitarle permisos a un rol que tiene un superusuario o un usuario staff activo lo hace solo un
superusuario (ADR 0004), como cambiar sus roles: lo que el rol deja de dar, lo deja de dar también a
ellos. Agregarle permisos o cambiarle el nombre lo sigue pudiendo cualquier administrador. Un
guardado que agrega unos y quita otros se rechaza completo.

El caso base: Iñaki es superusuario y administrador, con Dirección en todas las obras; Iván es
administrador; Pablo tiene Compras en Torre Norte."""

import pytest
from django.urls import reverse

from cuentas import permisos
from cuentas.acciones import Accion
from cuentas.models import Cambio, Rol
from cuentas.roles import SOLO_SUPERUSUARIOS_QUITAN
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


class Mundo:
    pass


@pytest.fixture
def m():
    m = Mundo()
    m.ivan = crear_administrador("ivan")
    m.inaki = crear_usuario("inaki", es_administrador=True, is_superuser=True)
    m.torre_norte = crear_obra("Torre Norte")
    m.direccion = Rol.objects.get(clave="direccion")
    m.compras = Rol.objects.get(clave="compras")
    asignar_rol(m.inaki, m.inaki, m.direccion)
    m.pablo = crear_usuario("pablo")
    asignar(m.pablo, "compras", m.torre_norte)
    return m


def renglones() -> int:
    return Cambio.objects.count()


def guardar(client, quien, rol, *, nombre=None, permisos):
    client.force_login(quien)
    return client.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": nombre or rol.nombre, "permisos": [str(p) for p in permisos]},
    )


def sin(rol, *quitados) -> list[str]:
    return [p for p in rol.permisos if p not in {str(q) for q in quitados}]


def el_rechazo(respuesta) -> str:
    return texto(elemento(respuesta.text, "[data-errores-del-rol]"))


def test_ivan_no_puede_vaciar_la_direccion_de_inaki(client, m):
    antes, permisos_antes = renglones(), list(m.direccion.permisos)

    respuesta = guardar(client, m.ivan, m.direccion, permisos=[])

    assert respuesta.status_code == 200
    assert el_rechazo(respuesta) == SOLO_SUPERUSUARIOS_QUITAN
    assert SOLO_SUPERUSUARIOS_QUITAN == (
        "Ese rol lo tiene un superusuario o un usuario staff: solo un superusuario le quita "
        "permisos."
    )
    m.direccion.refresh_from_db()
    assert m.direccion.permisos == permisos_antes
    assert renglones() == antes
    assert permisos.tiene(m.inaki, Accion.VER_COSTOS, m.torre_norte)


def test_inaki_si_le_quita_un_permiso_a_la_direccion(client, m):
    antes = renglones()

    respuesta = guardar(client, m.inaki, m.direccion, permisos=sin(m.direccion, Accion.VER_PAGOS))

    assert respuesta.status_code == 302
    m.direccion.refresh_from_db()
    assert Accion.VER_PAGOS not in m.direccion.permisos
    assert renglones() == antes + 1


def test_ivan_si_le_agrega_un_permiso_o_le_cambia_el_nombre(client, m):
    assert Accion.EDITAR_PEDIDOS not in m.direccion.permisos
    antes = renglones()

    agregado = guardar(
        client, m.ivan, m.direccion, permisos=[*m.direccion.permisos, Accion.EDITAR_PEDIDOS]
    )
    m.direccion.refresh_from_db()
    renombrado = guardar(
        client, m.ivan, m.direccion, nombre="Dirección general", permisos=m.direccion.permisos
    )

    assert (agregado.status_code, renombrado.status_code) == (302, 302)
    m.direccion.refresh_from_db()
    assert Accion.EDITAR_PEDIDOS in m.direccion.permisos
    assert m.direccion.nombre == "Dirección general"
    assert renglones() == antes + 2


def test_ivan_agrega_uno_y_quita_otro_a_la_vez_se_rechaza_completo(client, m):
    permisos_antes, antes = list(m.direccion.permisos), renglones()

    respuesta = guardar(
        client,
        m.ivan,
        m.direccion,
        nombre="Dirección general",
        permisos=[*sin(m.direccion, Accion.VER_PAGOS), Accion.EDITAR_PEDIDOS],
    )

    assert respuesta.status_code == 200
    assert el_rechazo(respuesta) == SOLO_SUPERUSUARIOS_QUITAN
    m.direccion.refresh_from_db()
    assert (m.direccion.nombre, m.direccion.permisos) == ("Dirección", permisos_antes)
    assert renglones() == antes


def test_ivan_le_quita_ver_costos_a_compras_que_ningun_superusuario_tiene(client, m):
    assert Accion.VER_COSTOS in m.compras.permisos

    respuesta = guardar(client, m.ivan, m.compras, permisos=sin(m.compras, Accion.VER_COSTOS))

    assert respuesta.status_code == 302
    m.compras.refresh_from_db()
    assert Accion.VER_COSTOS not in m.compras.permisos


def test_si_compras_lo_tiene_un_usuario_staff_se_rechaza(client, m):
    staff = crear_usuario("soporte", is_staff=True)
    asignar_rol(m.inaki, staff, m.compras, m.torre_norte)

    respuesta = guardar(client, m.ivan, m.compras, permisos=sin(m.compras, Accion.VER_COSTOS))

    assert respuesta.status_code == 200
    assert el_rechazo(respuesta) == SOLO_SUPERUSUARIOS_QUITAN
    m.compras.refresh_from_db()
    assert Accion.VER_COSTOS in m.compras.permisos


def test_si_solo_lo_tiene_un_superusuario_dado_de_baja_si_se_puede(client, m):
    m.inaki.is_active = False
    m.inaki.save()

    respuesta = guardar(client, m.ivan, m.direccion, permisos=sin(m.direccion, Accion.VER_PAGOS))

    assert respuesta.status_code == 302
    m.direccion.refresh_from_db()
    assert Accion.VER_PAGOS not in m.direccion.permisos


def test_guardar_sin_cambios_no_se_rechaza_ni_deja_renglon(client, m):
    antes = renglones()

    respuesta = guardar(client, m.ivan, m.direccion, permisos=m.direccion.permisos)

    assert respuesta.status_code == 302
    assert renglones() == antes


def test_con_el_cobro_apagado_los_ocultos_no_cuentan_como_quitados(client, m, settings):
    del_cobro = ["estimaciones.preparar", "estimaciones.ver"]
    m.direccion.permisos = sorted({*m.direccion.permisos, *del_cobro})
    m.direccion.save()
    settings.COBRO_AL_CLIENTE = False
    del_editor = [p for p in m.direccion.permisos if p not in del_cobro]

    respuesta = guardar(
        client, m.ivan, m.direccion, nombre="Dirección general", permisos=del_editor
    )

    assert respuesta.status_code == 302
    m.direccion.refresh_from_db()
    assert m.direccion.nombre == "Dirección general"
    assert set(del_cobro) <= set(m.direccion.permisos)
