"""«Ver el programa» y «capturar el programa» por omisión (#214): ven residente, control de obra,
compras y dirección; capturan residente y control de obra."""

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

VEN = {"residente", "control-de-obra", "compras", "direccion"}
CAPTURAN = {"residente", "control-de-obra"}
ROLES = ["direccion", "control-de-obra", "residente", "compras", "almacenista", "contabilidad"]


@pytest.mark.parametrize("clave", ROLES)
def test_la_matriz_por_omision_del_programa(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_PROGRAMA, obra) == (clave in VEN)
    assert puede(usuario, Accion.CAPTURAR_PROGRAMA, obra) == (clave in CAPTURAN)
