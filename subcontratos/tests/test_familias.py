"""La pregunta de las familias de los contratos con contratistas, por su interface y sin HTTP
(spec #270).

Dos familias de regla compuesta: la estimación de subcontrato, que es toda montos (la abre quien
abre los contratos y además ve costos), y los pagos de un contrato, que le preguntan a compras si
se abren los pagos de la obra.
"""

import pytest
from django.core.exceptions import PermissionDenied

from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from subcontratos import pantallas

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obras(admin):
    return crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")


def test_la_estimacion_la_abre_quien_abre_los_contratos_y_ve_costos_en_la_misma_obra(admin, obras):
    arboleda, valle = obras
    gerente = con_rol(admin, crear_usuario("gerente"), arboleda, "subcontratos.autorizar")
    con_rol(admin, gerente, valle, "costos.ver")
    con_costos = con_rol(
        admin, crear_usuario("con-costos"), valle, "subcontratos.autorizar", "costos.ver"
    )
    estimaciones = pantallas.ESTIMACIONES

    # Abre los contratos de Arboleda, pero no ve ahí sus costos; en Valle los ve sin contratos.
    assert pantallas.CONTRATOS.abre(gerente, arboleda)
    assert not estimaciones.abre(gerente, arboleda)
    assert not estimaciones.abre(gerente, valle)
    with pytest.raises(PermissionDenied):
        estimaciones.exigir(gerente, arboleda)
    assert list(estimaciones.obras_donde_abre(gerente)) == []

    assert estimaciones.abre(con_costos, valle)
    assert not estimaciones.edita(con_costos, valle)  # autoriza; no edita el contrato
    assert estimaciones.exigir(con_costos, valle) is False
    with pytest.raises(PermissionDenied):
        estimaciones.exigir(con_costos, valle, envia=True)
    assert list(estimaciones.obras_donde_abre(con_costos)) == [valle]


def test_la_estimacion_la_edita_quien_edita_el_contrato_con_sus_costos(admin, obras):
    arboleda, _ = obras
    control = con_rol(
        admin,
        crear_usuario("control"),
        arboleda,
        "subcontratos.ver",
        "subcontratos.editar",
        "costos.ver",
    )
    sin_costos = con_rol(
        admin, crear_usuario("sin-costos"), arboleda, "subcontratos.ver", "subcontratos.editar"
    )
    estimaciones = pantallas.ESTIMACIONES

    assert estimaciones.exigir(control, arboleda, envia=True) is True
    assert pantallas.CONTRATOS.abre(sin_costos, arboleda)
    assert not estimaciones.abre(sin_costos, arboleda)
    assert not estimaciones.edita(sin_costos, arboleda)


def test_los_pagos_de_un_contrato_los_abre_quien_abre_los_pagos_o_los_contratos(admin, obras):
    arboleda, valle = obras
    contabilidad = con_rol(admin, crear_usuario("contabilidad"), arboleda, "pagos.ver")
    paga = con_rol(admin, crear_usuario("paga"), valle, "pagos.registrar")
    gerente = con_rol(admin, crear_usuario("gerente"), valle, "subcontratos.autorizar")
    compras = con_rol(admin, crear_usuario("compras"), arboleda, "pedidos.ver", "costos.ver")
    pagos = pantallas.PAGOS_DEL_CONTRATO

    assert pagos.abre(contabilidad, arboleda)
    assert not pagos.abre(contabilidad, valle)
    assert pagos.exigir(contabilidad, arboleda) is False
    with pytest.raises(PermissionDenied):
        pagos.exigir(contabilidad, arboleda, envia=True)
    assert list(pagos.obras_donde_abre(contabilidad)) == [arboleda]

    assert pagos.exigir(paga, valle, envia=True) is True
    assert list(pagos.obras_donde_abre(paga)) == [valle]

    assert pagos.abre(gerente, valle)
    assert not pagos.edita(gerente, valle)
    assert list(pagos.obras_donde_abre(gerente)) == [valle]

    with pytest.raises(PermissionDenied):
        pagos.exigir(compras, arboleda)
    assert list(pagos.obras_donde_abre(compras)) == []
