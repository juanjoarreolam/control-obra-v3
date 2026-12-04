"""«Ver estimaciones al cliente» por omisión: dirección, control de obra y contabilidad;
«preparar y emitir estimaciones», solo control de obra. Los firmantes son del administrador
(#201)."""

import pytest

from cuentas.acciones import DEL_ADMINISTRADOR, Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

VEN = {"direccion", "control-de-obra", "contabilidad"}
PREPARAN = {"control-de-obra"}
NO_VEN = {"residente", "compras", "almacenista"}


@pytest.mark.parametrize("clave", sorted(VEN | NO_VEN))
def test_la_matriz_por_omision_de_las_estimaciones_al_cliente(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_ESTIMACIONES_AL_CLIENTE, obra) == (clave in VEN)
    assert puede(usuario, Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE, obra) == (clave in PREPARAN)
    assert not puede(usuario, Accion.ADMINISTRAR_FIRMANTES)


def test_los_firmantes_son_del_administrador_y_no_le_dan_la_obra():
    obra = crear_obra()
    admin = crear_administrador()

    assert Accion.ADMINISTRAR_FIRMANTES in DEL_ADMINISTRADOR
    assert puede(admin, Accion.ADMINISTRAR_FIRMANTES)
    assert not puede(admin, Accion.VER_ESTIMACIONES_AL_CLIENTE, obra)
