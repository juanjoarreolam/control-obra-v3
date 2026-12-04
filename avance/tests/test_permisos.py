"""«Capturar avance» por omisión: residente y control de obra; los demás consultan (#194), salvo
recursos humanos, que solo lleva la nómina (#233)."""

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

CAPTURAN = {"residente", "control-de-obra"}
CONSULTAN = {"direccion", "compras", "almacenista", "contabilidad"}
NI_CONSULTAN = {"recursos-humanos"}


@pytest.mark.parametrize("clave", sorted(CAPTURAN | CONSULTAN | NI_CONSULTAN))
def test_capturan_residente_y_control_de_obra_y_los_demas_consultan_salvo_recursos_humanos(
    clave,
):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.CAPTURAR_AVANCE, obra) == (clave in CAPTURAN)
    assert puede(usuario, Accion.VER_PRESUPUESTOS, obra) == (clave not in NI_CONSULTAN)
