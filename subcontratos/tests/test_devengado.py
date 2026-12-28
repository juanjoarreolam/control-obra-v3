"""Devengado de contratista a una fecha (#240, ADR 0016): por partida × lote del alcance (vigente
o quitada por un cambio) de los contratos autorizados, precio × (paso validado al corte - paso
base) / 100, con la regla del borrador de la estimación: lo que bajó resta y una quitada se
devenga hasta el paso con que salió. Al lado, lo ya estimado a la fecha de alta, lo estimado en
las autorizadas (sin IVA) y lo pagado (con IVA) hasta el corte."""

import datetime
from decimal import Decimal as D

import pytest

from avance import capturas
from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_usuario
from subcontratos import contratos, devengado, estimaciones, pagos
from subcontratos.tests.utiles import (
    HERRERIA,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

SIN_IVA = {"iva": D("0"), "retencion": D("0")}


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _dia(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


def _par(partida):
    return (partida.pk, partida.lote_id)


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


@pytest.fixture
def del_block(obra, control, residente, direccion, pb, time_machine, archivos_en_memoria):
    """Un subcontrato sin IVA de «Muro PB» en los edificios 1 y 2 a 1 000, autorizado el día 6
    con el edificio 1 validado en 25 (su paso base) y el 2 en 0; ya traía 7 000 estimados."""
    _hoy(time_machine, 5)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 25, maistro=el_maistro(obra)
    )
    elegido = contrato(obra, control, ya_estimado=D("7000"), **SIN_IVA)
    con_alcance(elegido, pb, D("1000"), 1, 2)
    _hoy(time_machine, 6)
    return autorizado(elegido, control, direccion)


def _del(obra, contrato, al):
    return next(d for d in devengado.de_la_obra(obra, al) if d.contrato == contrato)


def test_el_devengado_por_partida_y_lote_iguala_al_renglon_del_borrador_al_mismo_corte(
    obra, control, residente, pb, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 2), 50, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 2), 100, maistro=el_maistro(obra)
    )
    estimaciones.cambiar_periodo(del_block.creado_por, del_block, inicio=_dia(5), fin=_dia(8))

    del_contrato = _del(obra, del_block, _dia(8))

    propuestos = {
        (r.partida.pk, r.lote.pk): r.importe for r in estimaciones.borrador(del_block).renglones
    }
    assert del_contrato.por_partida == propuestos
    (edificio_1,), (edificio_2,) = en_lotes(pb, 1), en_lotes(pb, 2)
    assert del_contrato.por_partida == {
        _par(edificio_1): D("500.00"),
        _par(edificio_2): D("500.00"),
    }
    assert (del_contrato.devengado, del_contrato.ya_estimado) == (D("1000.00"), D("7000"))
    assert _del(obra, del_block, _dia(7)).por_partida == {}


def test_bajar_el_paso_resta_devengado_aunque_ya_se_haya_estimado(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    (edificio_1,) = en_lotes(pb, 1)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_1], 100, maistro=el_maistro(obra)
    )
    estimacion_autorizada(del_block, control, direccion)
    _hoy(time_machine, 10)
    capturas.capturar(
        residente, obra, [edificio_1], 50, motivo="Se demolió", maistro=el_maistro(obra)
    )

    assert _del(obra, del_block, _dia(9)).por_partida == {_par(edificio_1): D("750.00")}
    assert _del(obra, del_block, _dia(10)).por_partida == {_par(edificio_1): D("250.00")}


def test_una_partida_quitada_del_alcance_conserva_lo_devengado_hasta_su_salida(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    (edificio_1,) = en_lotes(pb, 1)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_1], 75, maistro=el_maistro(obra)
    )
    cambio = contratos.proponer_cambio(
        control, del_block, "Sale el edificio 1", contratos.Sale([edificio_1])
    )
    contratos.autorizar_cambio(direccion, cambio)
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_1], 100, maistro=el_maistro(obra)
    )

    assert _del(obra, del_block, _dia(9)).por_partida == {_par(edificio_1): D("500.00")}


def test_el_alcance_a_una_fecha_es_lo_que_ya_entro_y_no_ha_salido(
    obra, control, residente, direccion, pb, del_block, time_machine
):
    (edificio_1,), (edificio_2,) = en_lotes(pb, 1), en_lotes(pb, 2)
    _hoy(time_machine, 8)
    cambio = contratos.proponer_cambio(
        control, del_block, "Sale el edificio 1", contratos.Sale([edificio_1])
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert _del(obra, del_block, _dia(7)).alcance == {_par(edificio_1), _par(edificio_2)}
    assert _del(obra, del_block, _dia(8)).alcance == {_par(edificio_2)}


def test_lo_devengado_cada_dia_suma_lo_devengado_a_cada_corte(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    (edificio_1,), (edificio_2,) = en_lotes(pb, 1), en_lotes(pb, 2)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_1], 75, maistro=el_maistro(obra)
    )
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_2], 50, maistro=el_maistro(obra)
    )
    _hoy(time_machine, 9)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_2], 100, maistro=el_maistro(obra)
    )
    cambio = contratos.proponer_cambio(
        control, del_block, "Sale el edificio 1", contratos.Sale([edificio_1])
    )
    contratos.autorizar_cambio(direccion, cambio)
    _hoy(time_machine, 10)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [edificio_1], 100, maistro=el_maistro(obra)
    )
    capturas.capturar(
        residente, obra, [edificio_2], 75, motivo="Se demolió", maistro=el_maistro(obra)
    )

    por_dia = devengado.por_dia(obra, _dia(12))

    # El 8, 500 de cada edificio; el 9, el 2 llega a 100; el 10, el 1 ya salió y el 2 baja.
    assert por_dia == {_dia(8): D("1000.00"), _dia(9): D("500.00"), _dia(10): D("-250.00")}
    for dia in range(4, 13):
        hasta_ese_dia = sum((d for fecha, d in por_dia.items() if fecha <= _dia(dia)), D(0))
        assert hasta_ese_dia == sum(c.devengado for c in devengado.de_la_obra(obra, _dia(dia)))
    assert devengado.por_dia(obra, _dia(9)) == {_dia(8): D("1000.00"), _dia(9): D("500.00")}


def test_solo_cuentan_los_contratos_autorizados(
    obra, control, residente, pb, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 5)
    con_alcance(contrato(obra, control, de=HERRERIA, **SIN_IVA), pb, D("1000"), 3)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 3), 100, maistro=el_maistro(obra)
    )

    assert devengado.de_la_obra(obra, _dia(5)) == []


def test_un_contrato_autorizado_despues_del_corte_no_cuenta_ni_lo_que_ya_traia_estimado(
    obra, del_block
):
    assert devengado.de_la_obra(obra, _dia(5)) == []
    assert _del(obra, del_block, _dia(6)).ya_estimado == D("7000")


def test_lo_estimado_y_lo_pagado_hasta_el_corte(
    obra, control, residente, direccion, pb, del_block, time_machine, archivos_en_memoria
):
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", obra)
    _hoy(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria, residente, obra, en_lotes(pb, 1), 75, maistro=el_maistro(obra)
    )
    estimacion = estimacion_autorizada(del_block, control, direccion)
    _hoy(time_machine, 10)
    pagos.registrar(
        contabilidad,
        del_block,
        estimacion=estimacion,
        fecha=_dia(9),
        monto=D("300"),
        referencia="SPEI 1",
    )
    pagos.registrar(
        contabilidad,
        del_block,
        estimacion=estimacion,
        fecha=_dia(10),
        monto=D("200"),
        referencia="SPEI 2",
    )

    al_7, al_9 = _del(obra, del_block, _dia(7)), _del(obra, del_block, _dia(9))

    assert (al_7.estimado, al_7.pagado) == (0, 0)
    assert (al_9.estimado, al_9.pagado) == (D("500.00"), D("300"))
