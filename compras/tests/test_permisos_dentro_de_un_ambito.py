"""`cuentas.permisos` dentro y fuera de un ámbito (spec #702, ticket #703): dentro, los roles
asignados de cada usuario se leen una vez y caducan al cambiar roles; fuera, cada pregunta lee
como antes.

El caso base: Arboleda (`compras.tests.utiles.arboleda`), con control de obra, residente,
compras y dirección. Un «rol a la medida» tiene solo los permisos que dice el caso
(`obras.tests.utiles.con_rol`)."""

import pytest

from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.permisos import ambito, puede, tiene
from obras.asignaciones import quitar_rol
from obras.models import Asignacion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.consultas import anotar_consultas, roles_leidos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


# --- Dentro de un ámbito --------------------------------------------------------------------


def test_dentro_de_un_ambito_quitarle_el_rol_a_compras_se_ve_en_la_siguiente_pregunta(g):
    admin = crear_administrador()
    suya = Asignacion.objects.get(usuario=g.compras, obra=g.obra)

    with ambito():
        assert puede(g.compras, Accion.EDITAR_PEDIDOS, g.obra)
        quitar_rol(admin, suya)

        assert not puede(g.compras, Accion.EDITAR_PEDIDOS, g.obra)


def test_dentro_de_un_ambito_darle_el_rol_a_quien_no_tenia_se_ve_en_la_siguiente_pregunta(g):
    nuevo = crear_usuario("nuevo")

    with ambito():
        assert not puede(nuevo, Accion.EDITAR_REQUISICIONES, g.obra)  # control: ya se leyó
        asignar(nuevo, "residente", g.obra)

        assert puede(nuevo, Accion.EDITAR_REQUISICIONES, g.obra)


def test_dentro_de_un_ambito_quitarle_un_permiso_al_rol_y_guardarlo_se_ve_en_la_siguiente(g):
    admin = crear_administrador()
    usuario = con_rol(
        admin, crear_usuario("a-la-medida"), g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS
    )
    rol = Rol.objects.get(asignaciones__usuario=usuario)

    with ambito():
        assert puede(usuario, Accion.EDITAR_PEDIDOS, g.obra)  # control: ya se leyó
        rol.permisos = [str(Accion.VER_PEDIDOS)]
        rol.save()

        assert not puede(usuario, Accion.EDITAR_PEDIDOS, g.obra)
        assert puede(usuario, Accion.VER_PEDIDOS, g.obra)


def test_dentro_de_un_ambito_la_memoria_no_se_cruza_entre_usuarios(g):
    with ambito():
        assert puede(g.compras, Accion.EDITAR_PEDIDOS, g.obra)
        assert not puede(g.residente, Accion.EDITAR_PEDIDOS, g.obra)
        assert puede(g.residente, Accion.EDITAR_REQUISICIONES, g.obra)
        assert not puede(g.compras, Accion.EDITAR_REQUISICIONES, g.obra)
        # Y en el otro orden, ya de memoria.
        assert tiene(g.residente, Accion.EDITAR_REQUISICIONES, g.obra)
        assert not tiene(g.residente, Accion.EDITAR_PEDIDOS, g.obra)


def test_un_ambito_dentro_de_otro_sigue_con_la_memoria_del_de_afuera(g):
    def pregunta():
        assert puede(g.compras, Accion.EDITAR_PEDIDOS, g.obra)

    with anotar_consultas() as dentro, ambito():
        pregunta()
        with ambito():
            pregunta()
        pregunta()
    with anotar_consultas() as despues:
        pregunta()

    assert roles_leidos(dentro, de=g.compras) == 1
    # Control: cerrado también el de afuera, la misma pregunta vuelve a leer.
    assert roles_leidos(dentro, de=g.compras) + roles_leidos(despues, de=g.compras) == 2


# --- Fuera de un ámbito ---------------------------------------------------------------------


def test_sin_ambito_darle_un_rol_al_residente_se_ve_en_la_siguiente_pregunta(g):
    assert not puede(g.residente, Accion.EDITAR_PEDIDOS, g.obra)

    asignar(g.residente, "compras", g.obra)

    assert puede(g.residente, Accion.EDITAR_PEDIDOS, g.obra)


def test_sin_ambito_cada_pregunta_lee_los_roles(g):
    with anotar_consultas() as consultas:
        for _ in range(3):
            assert puede(g.compras, Accion.EDITAR_PEDIDOS, g.obra)

    assert roles_leidos(consultas, de=g.compras) == 3
