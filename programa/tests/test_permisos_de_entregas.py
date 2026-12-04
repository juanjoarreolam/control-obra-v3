"""«Editar entregas» por omisión (#218): solo control de obra."""

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

EDITAN = {"control-de-obra"}
ROLES = ["direccion", "control-de-obra", "residente", "compras", "almacenista", "contabilidad"]


@pytest.mark.parametrize("clave", ROLES)
def test_la_matriz_por_omision_de_las_entregas(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.EDITAR_ENTREGAS, obra) == (clave in EDITAN)
