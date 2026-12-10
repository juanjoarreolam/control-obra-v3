"""Capturar, corregir y quitar un gasto indirecto (spec #36, #53), en el dominio: lleva obra,
concepto, fecha (no futura, con el día en la hora de la app) y monto sin IVA, mayor que cero y a
centavos, con quién y cuándo lo capturó o lo corrigió por última vez; quitarlo lo borra. Cada
escritura vuelve a preguntar «Registrar pagos» en la obra del gasto (al pasarlo a otra obra, #74,
también en esa), y solo ese permiso.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: el reloj, en el miércoles 21 oct
a las 10:00, hora de la app.
"""

from decimal import Decimal as D

import pytest

from pagos import bolsa_de_indirectos, gastos_indirectos
from pagos.gastos_indirectos import GastoRechazado
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import (
    HOY,
    RENTA,
    TOPOGRAFIA,
    VIGILANCIA,
    Gastos,
    dia,
)
from tests.a_la_hora import a_las

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _capturar(c, *, quien=None, obra=None, concepto="Papelería", fecha=None, monto="99.00"):
    return gastos_indirectos.capturar(
        quien or c.c1, obra or c.arboleda, concepto, fecha or dia(10, 20), D(monto)
    )


def _de_arboleda(c) -> list[tuple]:
    return [
        (g.concepto, g.fecha, g.monto)
        for g in GastoIndirecto.objects.filter(obra=c.arboleda).order_by("fecha")
    ]


# Lo que lleva: obra, concepto, fecha y monto sin IVA, con quién y cuándo.


def test_c1_captura_la_renta_y_quedan_su_obra_su_fecha_su_monto_y_quien_y_cuando(c):
    renta = GastoIndirecto.objects.get(pk=c.renta.pk)

    assert (renta.obra, renta.concepto, renta.fecha, renta.monto) == (
        c.arboleda,
        RENTA,
        dia(10, 5),
        D("1200.00"),
    )
    assert renta.capturado_por == c.c1
    assert renta.capturado_en.isoformat() == "2026-10-21T16:00:00+00:00"  # las 10:00 de la app


@pytest.mark.parametrize("monto", ["0.00", "-10.00", "10.005"])
def test_un_monto_de_cero_negativo_o_de_medio_centavo_se_rechaza(c, monto):
    antes = _de_arboleda(c)

    with pytest.raises(GastoRechazado):
        _capturar(c, monto=monto)

    assert _de_arboleda(c) == antes


def test_un_monto_de_un_centavo_se_acepta(c):
    gasto = _capturar(c, monto="0.01")

    assert GastoIndirecto.objects.get(pk=gasto.pk).monto == D("0.01")


@pytest.mark.parametrize("concepto", ["", "   "])
def test_sin_concepto_se_rechaza(c, concepto):
    with pytest.raises(GastoRechazado, match="concepto"):
        _capturar(c, concepto=concepto)

    assert len(_de_arboleda(c)) == 2


def test_el_concepto_se_guarda_sin_espacios_alrededor(c):
    gasto = _capturar(c, concepto="  Papelería  ")

    assert GastoIndirecto.objects.get(pk=gasto.pk).concepto == "Papelería"


def test_un_concepto_de_201_caracteres_se_rechaza_y_uno_de_200_se_acepta(c):
    with pytest.raises(GastoRechazado, match="El concepto va en 200 caracteres a lo más"):
        _capturar(c, concepto="x" * 201)
    with pytest.raises(GastoRechazado, match="200 caracteres"):
        gastos_indirectos.corregir(c.c1, c.renta, "x" * 201, dia(10, 5), D("1200.00"))
    assert [concepto for concepto, _, _ in _de_arboleda(c)] == [RENTA, VIGILANCIA]

    # Los espacios de alrededor no cuentan: con ellos son 202.
    gasto = _capturar(c, concepto=" " + "x" * 200 + " ")
    assert GastoIndirecto.objects.get(pk=gasto.pk).concepto == "x" * 200


def test_una_fecha_del_22_oct_es_futura_y_se_rechaza(c):
    with pytest.raises(GastoRechazado, match="22/10/2026"):
        _capturar(c, fecha=dia(10, 22))

    assert len(_de_arboleda(c)) == 2


@pytest.mark.parametrize(
    "fecha", [dia(10, 21), dia(9, 30)], ids=["hoy", "antes-de-la-fecha-de-corte"]
)
def test_una_fecha_de_hoy_o_de_antes_de_la_fecha_de_corte_se_acepta(c, fecha):
    gasto = _capturar(c, fecha=fecha)

    assert GastoIndirecto.objects.get(pk=gasto.pk).fecha == fecha


def test_a_las_23_30_del_21_oct_que_ya_es_22_en_utc_un_gasto_del_22_se_rechaza(c, time_machine):
    a_las(time_machine, HOY, 23, 30)

    with pytest.raises(GastoRechazado):
        _capturar(c, fecha=dia(10, 22))

    # Control: a las 00:30 del 22 oct, hora de la app, ya se acepta.
    a_las(time_machine, dia(10, 22), 0, 30)
    gasto = _capturar(c, fecha=dia(10, 22))
    assert GastoIndirecto.objects.get(pk=gasto.pk).fecha == dia(10, 22)


def test_un_rechazo_dice_todos_sus_porques(c):
    with pytest.raises(GastoRechazado) as rechazo:
        _capturar(c, concepto="", fecha=dia(10, 22), monto="0.00")

    assert len(rechazo.value.porques) == 3


# La lista: los de las obras donde abre Pagos, por obra y, en cada una, por fecha.


def test_los_gastos_salen_por_fecha_aunque_se_capturen_en_otro_orden(c):
    """La fianza y la papelería se capturan después de la renta y la vigilancia, con fechas de
    antes de cada una."""
    _capturar(c, concepto="Papelería", fecha=dia(10, 9))
    _capturar(c, concepto="Fianza", fecha=dia(10, 2))

    de_arboleda = gastos_indirectos.de(c.c1, c.arboleda)
    de_todas = gastos_indirectos.de(c.c1)

    assert [(g.concepto, g.fecha) for g in de_arboleda] == [
        ("Fianza", dia(10, 2)),
        (RENTA, dia(10, 5)),
        ("Papelería", dia(10, 9)),
        (VIGILANCIA, dia(10, 14)),
    ]
    assert [g.concepto for g in de_todas] == ["Fianza", RENTA, "Papelería", VIGILANCIA, TOPOGRAFIA]


# Corregir deja quién y cuándo; quitar lo borra.


def test_c2_corrige_la_renta_a_1300_y_quedan_c2_y_la_hora_de_la_correccion(c, time_machine):
    a_las(time_machine, HOY, 12, 40)

    gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00"))

    renta = GastoIndirecto.objects.get(pk=c.renta.pk)
    assert (renta.concepto, renta.fecha, renta.monto) == (RENTA, dia(10, 5), D("1300.00"))
    assert renta.capturado_por == c.c2
    assert renta.capturado_en.isoformat() == "2026-10-21T18:40:00+00:00"  # las 12:40 de la app


def test_corregir_sin_otra_obra_cambia_el_concepto_y_la_fecha_y_deja_la_obra(c):
    gastos_indirectos.corregir(c.c1, c.renta, "Renta de octubre", dia(10, 1), D("1200.00"))

    renta = GastoIndirecto.objects.get(pk=c.renta.pk)
    assert (renta.obra, renta.concepto, renta.fecha) == (c.arboleda, "Renta de octubre", dia(10, 1))


@pytest.mark.parametrize(
    ("concepto", "fecha", "monto"),
    [
        ("", dia(10, 5), "1300.00"),
        (RENTA, dia(10, 22), "1300.00"),
        (RENTA, dia(10, 5), "0.00"),
        (RENTA, dia(10, 5), "1300.001"),
    ],
    ids=["sin-concepto", "futura", "en-cero", "medio-centavo"],
)
def test_una_correccion_invalida_se_rechaza_y_no_cambia_nada(c, concepto, fecha, monto):
    with pytest.raises(GastoRechazado):
        gastos_indirectos.corregir(c.c2, c.renta, concepto, fecha, D(monto))

    renta = GastoIndirecto.objects.get(pk=c.renta.pk)
    assert (renta.concepto, renta.fecha, renta.monto, renta.capturado_por) == (
        RENTA,
        dia(10, 5),
        D("1200.00"),
        c.c1,
    )


def test_c1_quita_la_vigilancia_y_ya_no_esta(c):
    gastos_indirectos.quitar(c.c1, c.vigilancia)

    assert not GastoIndirecto.objects.filter(pk=c.vigilancia.pk).exists()
    assert GastoIndirecto.objects.filter(pk=c.renta.pk).exists()  # control


def test_corregir_o_quitar_un_gasto_que_ya_se_quito_se_rechaza(c):
    gastos_indirectos.quitar(c.c1, c.vigilancia)

    with pytest.raises(GastoRechazado, match="ya no existe"):
        gastos_indirectos.quitar(c.c1, c.vigilancia)
    with pytest.raises(GastoRechazado, match="ya no existe"):
        gastos_indirectos.corregir(c.c1, c.vigilancia, "Vigilancia", dia(10, 14), D("900.00"))
    assert not GastoIndirecto.objects.filter(pk=c.vigilancia.pk).exists()


# Solo quien tiene «Registrar pagos» en la obra, también llamando directo al dominio.


def test_c2_no_captura_en_cumbres_y_en_arboleda_si(c):
    with pytest.raises(GastoRechazado, match="Cumbres"):
        _capturar(c, quien=c.c2, obra=c.cumbres)
    assert not GastoIndirecto.objects.filter(obra=c.cumbres, concepto="Papelería").exists()

    # Control: en Arboleda, donde es contabilidad, sí.
    gasto = _capturar(c, quien=c.c2, obra=c.arboleda)
    assert GastoIndirecto.objects.get(pk=gasto.pk).capturado_por == c.c2


def test_c2_no_corrige_ni_quita_la_topografia_de_cumbres_y_c1_si_la_corrige(c):
    with pytest.raises(GastoRechazado, match="Cumbres"):
        gastos_indirectos.corregir(c.c2, c.topografia, "Topografía", dia(10, 8), D("600.00"))
    with pytest.raises(GastoRechazado, match="Cumbres"):
        gastos_indirectos.quitar(c.c2, c.topografia)
    assert GastoIndirecto.objects.get(pk=c.topografia.pk).monto == D("500.00")

    # Control: C1, contabilidad en Cumbres, sí.
    gastos_indirectos.corregir(c.c1, c.topografia, "Topografía", dia(10, 8), D("600.00"))
    assert GastoIndirecto.objects.get(pk=c.topografia.pk).monto == D("600.00")


def test_el_servicio_solo_pregunta_registrar_pagos_y_acepta_el_gasto_de_w(c):
    """W tiene «Registrar pagos» en Arboleda sin ver costos: no entra a Pagos, pero el dominio no
    pregunta más que ese permiso."""
    gasto = _capturar(c, quien=c.w)

    assert GastoIndirecto.objects.get(pk=gasto.pk).capturado_por == c.w


def test_el_servicio_llamado_con_direccion_rechaza_el_gasto_y_con_c1_lo_acepta(c):
    with pytest.raises(GastoRechazado, match="Arboleda"):
        _capturar(c, quien=c.direccion)
    assert len(_de_arboleda(c)) == 2

    _capturar(c, quien=c.c1)  # control
    assert len(_de_arboleda(c)) == 3


# Corregir la obra (#74): el gasto pasa a la otra obra, con quién y cuándo, como toda corrección.


def test_c1_pasa_la_renta_de_1500_a_cumbres_y_sale_de_la_bolsa_de_indirectos_de_arboleda(
    time_machine,
):
    """El caso del ticket: Arboleda con la renta de $1,500.00 y otro gasto de $800.00."""
    c = Gastos(time_machine, con_gastos=False)
    renta = c.capturar(c.c1, c.arboleda, "Renta de oficina", dia(10, 5), "1500.00")
    otro = c.capturar(c.c1, c.arboleda, "Otro gasto", dia(10, 6), "800.00")
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("2300.00")

    gastos_indirectos.corregir(
        c.c1, renta, "Renta de oficina", dia(10, 5), D("1500.00"), obra=c.cumbres
    )

    assert GastoIndirecto.objects.get(pk=renta.pk).obra == c.cumbres
    assert bolsa_de_indirectos.de(c.arboleda).cargado == D("800.00")
    assert bolsa_de_indirectos.de(c.cumbres).cargado == D("1500.00")
    assert GastoIndirecto.objects.get(pk=otro.pk).obra == c.arboleda  # control: se queda


def test_c1_pasa_a_cumbres_la_papeleria_que_capturo_c2_y_queda_c1_con_la_hora(c, time_machine):
    papeleria = c.capturar(c.c2, c.arboleda, "Papelería", dia(10, 20), "100.00")
    a_las(time_machine, HOY, 12, 40)

    gastos_indirectos.corregir(
        c.c1, papeleria, "Papelería", dia(10, 20), D("100.00"), obra=c.cumbres
    )

    papeleria = GastoIndirecto.objects.get(pk=papeleria.pk)
    assert (papeleria.obra, papeleria.capturado_por) == (c.cumbres, c.c1)
    assert papeleria.capturado_en.isoformat() == "2026-10-21T18:40:00+00:00"  # las 12:40 de la app


def test_c2_no_pasa_la_renta_a_cumbres_donde_no_registra_pagos_y_c1_si(c):
    with pytest.raises(GastoRechazado, match="Cumbres"):
        gastos_indirectos.corregir(c.c2, c.renta, RENTA, dia(10, 5), D("1300.00"), obra=c.cumbres)
    renta = GastoIndirecto.objects.get(pk=c.renta.pk)
    assert (renta.obra, renta.monto, renta.capturado_por) == (c.arboleda, D("1200.00"), c.c1)

    # Control: C1, contabilidad en las dos, sí.
    gastos_indirectos.corregir(c.c1, c.renta, RENTA, dia(10, 5), D("1200.00"), obra=c.cumbres)
    assert GastoIndirecto.objects.get(pk=c.renta.pk).obra == c.cumbres


def test_c2_no_pasa_la_topografia_de_cumbres_a_arboleda_aunque_registre_pagos_en_arboleda(c):
    with pytest.raises(GastoRechazado, match="Cumbres"):
        gastos_indirectos.corregir(
            c.c2, c.topografia, TOPOGRAFIA, dia(10, 8), D("500.00"), obra=c.arboleda
        )

    assert GastoIndirecto.objects.get(pk=c.topografia.pk).obra == c.cumbres


def test_pasarlo_a_una_obra_donde_no_registra_pagos_dice_ese_porque_junto_con_los_demas(c):
    with pytest.raises(GastoRechazado) as rechazo:
        gastos_indirectos.corregir(c.c2, c.renta, "", dia(10, 5), D("0.00"), obra=c.cumbres)

    assert len(rechazo.value.porques) == 3
    assert "Cumbres" in rechazo.value.porques[0]
