"""La pregunta del reporte de costo, por su interface y sin HTTP (spec #270): sin montos el
reporte no es nada, así que lo abre quien ve los reportes y además ve costos, en la misma obra.
Nadie lo edita."""

import pytest
from django.core.exceptions import PermissionDenied

from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from reportes import acceso

pytestmark = pytest.mark.django_db


def test_el_reporte_de_costo_lo_abre_quien_ve_reportes_y_costos_en_la_misma_obra():
    admin = crear_administrador()
    arboleda, valle = crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")
    gerente = con_rol(admin, crear_usuario("gerente"), arboleda, "reportes.ver", "costos.ver")
    repartido = con_rol(admin, crear_usuario("repartido"), arboleda, "reportes.ver")
    con_rol(admin, repartido, valle, "costos.ver")
    reporte = acceso.REPORTE_DE_COSTO

    assert reporte.abre(gerente, arboleda)
    assert not reporte.abre(gerente, valle)
    assert not reporte.edita(gerente, arboleda)
    assert reporte.exigir(gerente, arboleda) is False
    with pytest.raises(PermissionDenied):
        reporte.exigir(gerente, arboleda, envia=True)
    assert list(reporte.obras_donde_abre(gerente)) == [arboleda]

    for obra in (arboleda, valle):
        assert not reporte.abre(repartido, obra)
        with pytest.raises(PermissionDenied):
            reporte.exigir(repartido, obra)
    assert list(reporte.obras_donde_abre(repartido)) == []


def test_por_pagar_a_contratistas_lo_abre_quien_abre_los_pagos_o_los_contratos_y_ve_costos():
    """Los pagos de la obra o los contratos con contratistas (la familia de los pagos de un
    contrato), y además «ver costos», en la misma obra. Es de General: nadie lo edita."""
    admin = crear_administrador()
    arboleda, valle = crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")
    pagos = con_rol(admin, crear_usuario("pagos"), arboleda, "pagos.ver", "costos.ver")
    contratos = con_rol(admin, crear_usuario("contratos"), valle, "subcontratos.ver", "costos.ver")
    repartido = con_rol(admin, crear_usuario("repartido"), arboleda, "pagos.registrar")
    con_rol(admin, repartido, valle, "costos.ver")
    reporte = acceso.POR_PAGAR_A_CONTRATISTAS

    assert list(reporte.obras_donde_abre(pagos)) == [arboleda]
    assert list(reporte.obras_donde_abre(contratos)) == [valle]
    assert not reporte.edita(pagos, arboleda)
    assert reporte.exigir_en_alguna(pagos) is False
    with pytest.raises(PermissionDenied):
        reporte.exigir_en_alguna(pagos, envia=True)

    assert list(reporte.obras_donde_abre(repartido)) == []
    assert not reporte.abre_en_alguna(repartido)
    with pytest.raises(PermissionDenied):
        reporte.exigir_en_alguna(repartido)
