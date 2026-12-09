"""La matriz por omisión de los reportes (#240, ADR 0016): ven el reporte de costo dirección,
control de obra y contabilidad. «Por pagar a contratistas» (#909) lo abre, además, residente;
compras ya no, desde que perdió «Ver pagos» (spec #35)."""

import pytest

from cuentas.acciones import AUTORIZACIONES, Accion
from cuentas.permisos import puede
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from reportes.acceso import POR_PAGAR_A_CONTRATISTAS

pytestmark = pytest.mark.django_db

VEN = {"direccion", "control-de-obra", "contabilidad"}
ROLES = [
    "direccion",
    "control-de-obra",
    "residente",
    "compras",
    "almacenista",
    "contabilidad",
    "recursos-humanos",
]


@pytest.mark.parametrize("clave", ROLES)
def test_la_matriz_por_omision_de_los_reportes(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_REPORTES, obra) == (clave in VEN)


@pytest.mark.parametrize("clave", sorted(VEN))
def test_quien_ve_los_reportes_de_serie_tambien_ve_costos(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert puede(usuario, Accion.VER_COSTOS, obra)


# Lo abre quien abre los pagos de un contrato (los pagos de la obra o los contratos con
# contratistas) y además ve costos en la obra. La spec nombra a dirección y control de obra; de
# serie también contabilidad y residente, que ya ven esos montos en las estimaciones de
# subcontrato. Control de obra y residente lo abren por sus contratos, ya sin «Ver pagos»; compras,
# sin contratos ni «Ver pagos» (spec #35), ya no. Almacenista y recursos humanos, no.
ABREN_POR_PAGAR = {"direccion", "control-de-obra", "contabilidad", "residente"}


@pytest.mark.parametrize("clave", ROLES)
def test_la_matriz_por_omision_de_por_pagar_a_contratistas(clave):
    obra = crear_obra()
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)

    assert POR_PAGAR_A_CONTRATISTAS.abre(usuario, obra) == (clave in ABREN_POR_PAGAR)


def test_ver_reportes_no_es_una_autorizacion():
    assert Accion.VER_REPORTES not in AUTORIZACIONES
