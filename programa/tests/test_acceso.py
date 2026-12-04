"""La pregunta del programa de entregas, por su interface y sin HTTP (spec #270): no muestra
montos, así que lo abre quien ve el programa, quien ve los contratos con el cliente (le pregunta
a cobro) o quien edita las entregas; lo edita solo quien edita las entregas."""

import pytest
from django.core.exceptions import PermissionDenied

from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from programa import pantallas

pytestmark = pytest.mark.django_db


def test_el_programa_de_entregas_lo_abre_quien_ve_el_programa_o_los_contratos_o_lo_edita():
    admin = crear_administrador()
    arboleda, valle = crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")
    planeacion = con_rol(admin, crear_usuario("planeacion"), arboleda, "programa.ver")
    cobranza = con_rol(admin, crear_usuario("cobranza"), valle, "estimaciones.ver")
    control = con_rol(admin, crear_usuario("control"), valle, "entregas.editar")
    compras = con_rol(admin, crear_usuario("compras"), arboleda, "pedidos.ver", "costos.ver")
    entregas = pantallas.ENTREGAS

    assert entregas.abre(planeacion, arboleda)
    assert not entregas.abre(planeacion, valle)
    assert entregas.exigir(planeacion, arboleda) is False
    with pytest.raises(PermissionDenied):
        entregas.exigir(planeacion, arboleda, envia=True)
    assert list(entregas.obras_donde_abre(planeacion)) == [arboleda]

    assert entregas.abre(cobranza, valle)
    assert not entregas.edita(cobranza, valle)
    assert list(entregas.obras_donde_abre(cobranza)) == [valle]

    assert entregas.exigir(control, valle, envia=True) is True
    assert list(entregas.obras_donde_abre(control)) == [valle]

    with pytest.raises(PermissionDenied):
        entregas.exigir(compras, arboleda)
    assert list(entregas.obras_donde_abre(compras)) == []
