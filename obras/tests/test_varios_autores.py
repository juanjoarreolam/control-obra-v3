"""`puede` con varios autores: contratos con contratistas, estimaciones de subcontrato y conteos
tienen a quien los creó, los llenó o los envió. Quien está entre ellos no los autoriza, salvo
dirección; sin ningún autor no se pregunta (`TypeError`), como con uno solo."""

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import exigir, puede
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

AUTORIZA = Accion.AUTORIZAR_SUBCONTRATOS


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def direccion(obra):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", obra)
    return usuario


@pytest.fixture
def marta(obra, direccion):
    return con_rol(direccion, crear_usuario("marta"), obra, "subcontratos.ver", AUTORIZA)


def test_dentro_de_la_coleccion_no_autoriza_y_fuera_si(obra, direccion, marta):
    ana, beto = crear_usuario("ana"), crear_usuario("beto")

    assert not puede(marta, AUTORIZA, obra, autor=[ana, marta, beto])
    assert not puede(marta, AUTORIZA, obra, autor={ana.pk, marta.pk})  # también sus pks
    assert puede(marta, AUTORIZA, obra, autor=[ana, beto])
    assert puede(marta, AUTORIZA, obra, autor={ana.pk, beto.pk, None})
    # Dirección sí, aunque esté entre ellos.
    assert puede(direccion, AUTORIZA, obra, autor=[ana, direccion])


@pytest.mark.parametrize("vacio", [[], set(), (), [None], None], ids=repr)
def test_sin_ningun_autor_es_typeerror(obra, marta, vacio):
    with pytest.raises(TypeError, match="exige autor"):
        puede(marta, AUTORIZA, obra, autor=vacio)
    with pytest.raises(TypeError, match="exige autor"):
        exigir(marta, AUTORIZA, obra, autor=vacio)


def test_un_solo_autor_sigue_igual(obra, marta):
    ana = crear_usuario("ana")

    assert not puede(marta, AUTORIZA, obra, autor=marta)
    assert not puede(marta, AUTORIZA, obra, autor=marta.pk)
    assert puede(marta, AUTORIZA, obra, autor=ana)
