"""La pregunta de las familias de presupuesto, por su interface y sin HTTP (spec #270).

Lotes es la familia de regla compuesta: la abre quien ve los presupuestos o edita los lotes en
la obra, y también el administrador que publica los presupuestos, en cualquier obra; la edita
solo quien edita los lotes.
"""

import pytest
from django.core.exceptions import PermissionDenied

from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import acceso

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obras(admin):
    return crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")


def test_los_lotes_los_abre_quien_ve_presupuestos_y_los_edita_quien_edita_lotes(admin, obras):
    arboleda, valle = obras
    ve = con_rol(admin, crear_usuario("ve"), arboleda, "presupuestos.ver")
    edita = con_rol(admin, crear_usuario("edita"), valle, "lotes.editar")
    lotes = acceso.LOTES

    assert lotes.abre(ve, arboleda)
    assert not lotes.abre(ve, valle)
    assert not lotes.edita(ve, arboleda)
    assert lotes.exigir(ve, arboleda) is False
    with pytest.raises(PermissionDenied):
        lotes.exigir(ve, arboleda, envia=True)
    with pytest.raises(PermissionDenied):
        lotes.exigir(ve, valle)
    assert list(lotes.obras_donde_abre(ve)) == [arboleda]

    assert lotes.abre(edita, valle)
    assert lotes.exigir(edita, valle, envia=True) is True
    assert not lotes.abre(edita, arboleda)
    assert list(lotes.obras_donde_abre(edita)) == [valle]


def test_el_administrador_que_publica_abre_los_lotes_de_cualquier_obra_sin_editarlos(admin, obras):
    arboleda, valle = obras
    con_rol(admin, admin, arboleda, "requisiciones.ver")
    lotes = acceso.LOTES

    for obra in obras:
        assert lotes.abre(admin, obra)
        assert not lotes.edita(admin, obra)
        assert lotes.exigir(admin, obra) is False
        with pytest.raises(PermissionDenied):
            lotes.exigir(admin, obra, envia=True)
    assert set(lotes.obras_donde_abre(admin)) == {arboleda, valle}
    # Ver costos no abre los lotes; con un rol de solo eso, el usuario no los ve.
    sin_presupuestos = con_rol(admin, crear_usuario("sin"), valle, "costos.ver")
    assert not lotes.abre(sin_presupuestos, valle)
    assert list(lotes.obras_donde_abre(sin_presupuestos)) == []
