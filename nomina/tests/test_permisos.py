"""La matriz por omisión de la nómina (#233): ven dirección, control de obra, contabilidad y
recursos humanos; captura recursos humanos; mantienen los maistros recursos humanos y control de
obra."""

import pytest

from cuentas.acciones import AUTORIZACIONES, Accion
from cuentas.models import Rol
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

VEN = {"direccion", "control-de-obra", "contabilidad", "recursos-humanos"}
CAPTURAN = {"recursos-humanos"}
MANTIENEN_MAISTROS = {"recursos-humanos", "control-de-obra"}
ROLES = [
    "direccion",
    "control-de-obra",
    "residente",
    "compras",
    "almacenista",
    "contabilidad",
    "recursos-humanos",
]
NOMINA = [Accion.VER_NOMINA, Accion.CAPTURAR_NOMINA, Accion.MANTENER_MAISTROS]


@pytest.mark.parametrize("clave", ROLES)
def test_la_matriz_por_omision_de_la_nomina(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_NOMINA, obra) == (clave in VEN)
    assert puede(usuario, Accion.CAPTURAR_NOMINA, obra) == (clave in CAPTURAN)
    assert puede(usuario, Accion.MANTENER_MAISTROS, obra) == (clave in MANTIENEN_MAISTROS)


def test_recursos_humanos_es_un_rol_de_serie_con_la_nomina_y_sin_ver_costos():
    rol = Rol.objects.get(clave="recursos-humanos")

    assert rol.nombre == "Recursos humanos"
    assert sorted(rol.permisos) == sorted(NOMINA)
    assert Accion.VER_COSTOS not in rol.permisos


def test_ninguna_accion_de_la_nomina_es_una_autorizacion():
    assert not AUTORIZACIONES & set(NOMINA)
