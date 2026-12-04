"""Lo común de las pruebas de la estimación al cliente: una obra con el prototipo sintético de
cuatro niveles («Muro PB» a «Muro N3» en tres edificios) y un contrato que cubre sus lotes."""

import pytest

from cobro import contratos
from cobro.tests.utiles import contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles


@pytest.fixture(autouse=True)
def _bucket(archivos_en_memoria):
    """Las pruebas de cobro nunca hablan con R2: emitir guarda el PDF en el doble."""
    return archivos_en_memoria


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def lotes(presupuesto):
    return vigente.lotes(presupuesto)


@pytest.fixture
def muros(presupuesto):
    """Las posiciones por nombre: «Muro PB» … «Muro N3»."""
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def del_valle(obra, control, lotes):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    return elegido
