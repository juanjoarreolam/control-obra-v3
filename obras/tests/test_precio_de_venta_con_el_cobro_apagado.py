"""Con el cobro al cliente apagado, el editor de roles no ofrece «Ver precio de venta» (#720),
pero la app la pregunta igual: los roles de serie la conservan."""

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


def test_apagado_control_de_obra_ve_precio_de_venta_y_el_residente_no(settings):
    settings.COBRO_AL_CLIENTE = False
    arboleda = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", arboleda)
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)

    assert puede(control, Accion.VER_PRECIO_DE_VENTA, arboleda)
    assert not puede(residente, Accion.VER_PRECIO_DE_VENTA, arboleda)
    # El control: el residente sí ve costos, así que la negativa no es por no tener rol.
    assert puede(residente, Accion.VER_COSTOS, arboleda)
