"""Quién ve, edita y autoriza los contratos con contratistas por omisión (#224)."""

import pytest

from cuentas.acciones import AUTORIZACIONES, Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

VEN = {"direccion", "control-de-obra", "residente", "contabilidad"}
EDITAN = {"control-de-obra", "residente"}
AUTORIZAN = {"direccion"}
NINGUNO = {"compras", "almacenista"}


@pytest.mark.parametrize("clave", sorted(VEN | NINGUNO))
def test_la_matriz_por_omision_de_los_contratos_con_contratistas(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_SUBCONTRATOS, obra) == (clave in VEN)
    assert puede(usuario, Accion.EDITAR_SUBCONTRATOS, obra) == (clave in EDITAN)
    otro = crear_usuario(f"otro-{clave}")
    assert puede(usuario, Accion.AUTORIZAR_SUBCONTRATOS, obra, autor=otro) == (clave in AUTORIZAN)


def test_autorizar_es_una_autorizacion():
    assert Accion.AUTORIZAR_SUBCONTRATOS in AUTORIZACIONES
