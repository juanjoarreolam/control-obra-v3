"""El % de indirectos de la obra (spec #36, ticket #50): de 0 a 100 con dos decimales, lo fija quien
tiene «Fijar el % de indirectos» en esa obra (de serie, solo dirección), y el dominio lo vuelve a
preguntar (`obras.indirectos.fijar`).

Arboleda tiene dirección y control de obra; un usuario más tiene dirección en Arboleda y control
de obra en Cumbres, y otro, un rol con solo «Fijar el % de indirectos» en Arboleda."""

from decimal import Decimal as D

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras import indirectos
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

SEIS = D("6.03")


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda")


@pytest.fixture
def cumbres():
    return crear_obra("Cumbres")


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


@pytest.fixture
def control(arboleda):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", arboleda)
    return usuario


def _porcentaje(obra) -> D:
    obra.refresh_from_db()
    return obra.porcentaje_de_indirectos


def test_una_obra_nueva_arranca_en_cero(arboleda):
    assert _porcentaje(arboleda) == D("0.00")


def test_direccion_guarda_6_03_en_arboleda(arboleda, direccion):
    indirectos.fijar(direccion, arboleda, SEIS)

    assert _porcentaje(arboleda) == SEIS


@pytest.mark.parametrize("porcentaje", [D("0"), D("100")])
def test_cero_y_cien_se_guardan(arboleda, direccion, porcentaje):
    indirectos.fijar(direccion, arboleda, SEIS)

    indirectos.fijar(direccion, arboleda, porcentaje)

    assert _porcentaje(arboleda) == porcentaje


@pytest.mark.parametrize("porcentaje", ["100.01", "-0.01", "6.035"])
def test_fuera_de_0_a_100_o_con_tres_decimales_se_rechaza_y_sigue_el_que_tenia(
    arboleda, direccion, porcentaje
):
    indirectos.fijar(direccion, arboleda, SEIS)

    with pytest.raises(ValidationError):
        indirectos.fijar(direccion, arboleda, D(porcentaje))

    assert _porcentaje(arboleda) == SEIS


@pytest.mark.parametrize("vacio", [None, ""])
def test_vacio_se_rechaza_y_para_quitarlo_se_escribe_cero(arboleda, direccion, vacio):
    indirectos.fijar(direccion, arboleda, SEIS)

    with pytest.raises(ValidationError):
        indirectos.fijar(direccion, arboleda, vacio)

    assert _porcentaje(arboleda) == SEIS
    indirectos.fijar(direccion, arboleda, D("0"))
    assert _porcentaje(arboleda) == D("0.00")


def test_control_de_obra_no_fija_el_porcentaje_y_direccion_si(arboleda, control, direccion):
    with pytest.raises(PermissionDenied):
        indirectos.fijar(control, arboleda, SEIS)

    assert _porcentaje(arboleda) == D("0.00")
    indirectos.fijar(direccion, arboleda, SEIS)
    assert _porcentaje(arboleda) == SEIS


def test_direccion_en_arboleda_y_control_de_obra_en_cumbres_lo_fija_solo_en_arboleda(
    arboleda, cumbres
):
    usuario = crear_usuario("de-las-dos")
    asignar(usuario, "direccion", arboleda)
    asignar(usuario, "control-de-obra", cumbres)

    indirectos.fijar(usuario, arboleda, SEIS)
    with pytest.raises(PermissionDenied):
        indirectos.fijar(usuario, cumbres, SEIS)

    assert _porcentaje(arboleda) == SEIS
    assert _porcentaje(cumbres) == D("0.00")


def test_un_rol_con_solo_el_permiso_lo_fija(arboleda):
    solo = con_rol(crear_administrador(), crear_usuario("solo"), arboleda, Accion.FIJAR_INDIRECTOS)

    indirectos.fijar(solo, arboleda, SEIS)

    assert _porcentaje(arboleda) == SEIS


ROLES_DE_SERIE = [
    "direccion",
    "control-de-obra",
    "residente",
    "compras",
    "almacenista",
    "contabilidad",
    "recursos-humanos",
]


@pytest.mark.parametrize("clave", ROLES_DE_SERIE)
def test_de_los_roles_de_serie_solo_direccion_trae_el_permiso(arboleda, clave):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, arboleda)

    assert puede(usuario, Accion.FIJAR_INDIRECTOS, arboleda) == (clave == "direccion")
    # Control: el rol sí está en la obra.
    assert puede(usuario, Accion.VER_OBRA, arboleda)
