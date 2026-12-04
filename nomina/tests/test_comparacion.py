"""Pagado contra valor ganado de mano de obra por semana y maistro (#235, ADR 0015): las semanas
desde la primera con nómina o con avance con maistro hasta la en curso, los acumulados por
maistro y el total de la obra, con lo «sin maistro» y la nómina previa contra el ganado del
saldo inicial. El ganado es a salario base, con el de salario real al lado (#524); las cifras, de
`nomina.tests.utiles`."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from avance import saldo_inicial
from compras.tests.utiles import arboleda
from nomina import comparacion, previa, semanal
from nomina.tests.utiles import antes_del_corte_7, el_dia, muros_del_edificio_1_de
from obras.tests.utiles import crear_maistro
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from programa import semanas
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

# Hoy es el martes 20/10: la semana en curso es la del lunes 19; S, la del 12.
ANTERIOR = datetime.date(2026, 10, 5)
S = datetime.date(2026, 10, 12)
EN_CURSO = datetime.date(2026, 10, 19)
HOY = datetime.date(2026, 10, 20)


@pytest.fixture
def g():
    # Muros del Edificio 1 (150 m2): 8,836.605 de mano de obra a salario base y 12,000 a
    # salario real. Los de otro edificio, 2,356.428; la cimentación, 706.95196428.
    return arboleda(contenido=muros_del_edificio_1_de(150))


@pytest.fixture
def a(g):
    return crear_maistro(g.obra, nombre="Chuy Ibarra")


@pytest.fixture
def b(g):
    return crear_maistro(g.obra, nombre="Pedro Soto")


def _renglones(renglones) -> list[tuple]:
    return [
        (r.maistro.nombre if r.maistro else None, r.pagado, r.ganado, r.diferencia)
        for r in renglones
    ]


def _con_el_real(renglones) -> list[tuple]:
    """Los renglones con el ganado a salario real de al lado."""
    return [(*r, x.a_salario_real) for r, x in zip(_renglones(renglones), renglones, strict=True)]


def _de_la(de_la_obra, inicio):
    (elegida,) = [s for s in de_la_obra.semanas if s.semana.inicio == inicio]
    return elegida.renglones


def _semana(de_la_obra, inicio) -> list[tuple]:
    return _renglones(_de_la(de_la_obra, inicio))


def _pagar(g, maistro, inicio, monto) -> None:
    semanal.guardar(g.residente, g.obra, semanas.de(g.obra, inicio), {maistro: D(monto)})


def test_la_semana_con_nomina_muestra_la_diferencia_y_la_que_no_tiene_el_pagado_vacio(
    g, a, b, time_machine, archivos_en_memoria
):
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=a)
    _pagar(g, a, S, "10000")
    el_dia(time_machine, HOY)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=b)

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert [s.semana.inicio for s in de_la_obra.semanas] == [S, EN_CURSO]
    assert _semana(de_la_obra, S) == [("Chuy Ibarra", D("10000"), D("8836.61"), D("-1163.39"))]
    # La cimentación a la mitad: 353.47598214.
    assert _semana(de_la_obra, EN_CURSO) == [("Pedro Soto", None, D("353.48"), None)]


def test_las_semanas_van_de_la_primera_con_nomina_o_avance_con_maistro_a_la_en_curso(
    g, a, time_machine, archivos_en_memoria
):
    el_dia(time_machine, ANTERIOR - datetime.timedelta(days=6))  # la semana del 28/09
    antes_del_corte_7(
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=a)
    )
    el_dia(time_machine, HOY)
    _pagar(g, a, ANTERIOR, "1000")

    de_la_obra = comparacion.de_la_obra(g.obra)

    # Una semana con solo lo «sin maistro» no abre las filas; sin nada, la semana sale vacía.
    assert [s.semana.inicio for s in de_la_obra.semanas] == [ANTERIOR, S, EN_CURSO]
    assert _semana(de_la_obra, ANTERIOR) == [("Chuy Ibarra", D("1000"), D("0"), D("-1000"))]
    assert _semana(de_la_obra, S) == []
    # Lo «sin maistro» cuenta en la obra: el 25 % de los Muros del Edificio 3, 589.107.
    assert de_la_obra.total.ganado == D("589.11")


def test_la_diferencia_va_contra_el_ganado_a_salario_base_y_el_real_va_al_lado(
    g, a, b, time_machine, archivos_en_memoria
):
    # Los Muros del Edificio 1 (150 m2), de cuadrilla dispareja: 8,836.605 a salario base y
    # 12,000 a salario real. Chuy los sube del 0 al 25 en S y Pedro, del 25 al 100 en la en
    # curso: 2,209.15125 y 6,627.45375 a salario base. A Chuy se le paga justo lo suyo en
    # centavos.
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=a)
    _pagar(g, a, S, "2209.15")
    el_dia(time_machine, HOY)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=b)
    _pagar(g, b, EN_CURSO, "6000")

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert de_la_obra.sin_salario_base == {}
    assert _con_el_real(_de_la(de_la_obra, S)) == [
        ("Chuy Ibarra", D("2209.15"), D("2209.15"), D("0"), D("3000"))
    ]
    assert _con_el_real(_de_la(de_la_obra, EN_CURSO)) == [
        ("Pedro Soto", D("6000"), D("6627.45"), D("627.45"), D("9000"))
    ]
    assert _con_el_real(de_la_obra.acumulado) == [
        ("Chuy Ibarra", D("2209.15"), D("2209.15"), D("0"), D("3000")),
        ("Pedro Soto", D("6000"), D("6627.45"), D("627.45"), D("9000")),
    ]
    # La obra suma las cifras de cada semana ya en centavos: 8,836.60, no 8,836.61.
    assert _con_el_real([de_la_obra.total]) == [
        (None, D("8209.15"), D("8836.60"), D("627.45"), D("12000"))
    ]


def test_con_una_version_vigente_sin_salarios_toda_la_obra_se_compara_a_salario_real(
    g, a, time_machine, archivos_en_memoria
):
    # La urbanización no trae salarios: los Muros, que sí, también van a salario real (12,000 los
    # del Edificio 1; la mitad de los del 2 en el saldo inicial, 1,600), y no llevan otra cifra
    # al lado.
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    saldo_inicial.cerrar(control, g.obra)
    previa.guardar(g.residente, g.obra, g.obra.fecha_de_corte, D("1500"))
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=a)
    _pagar(g, a, S, "10000")

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert list(de_la_obra.sin_salario_base) == [urbanizacion]
    assert _con_el_real(_de_la(de_la_obra, S)) == [
        ("Chuy Ibarra", D("10000"), D("12000"), D("2000"), None)
    ]
    assert _con_el_real([de_la_obra.previa]) == [(None, D("1500"), D("1600"), D("100"), None)]
    assert _con_el_real([de_la_obra.total]) == [(None, D("11500"), D("13600"), D("2100"), None)]


def test_sin_nomina_ni_avance_con_maistro_no_hay_semanas(g):
    assert comparacion.de_la_obra(g.obra).semanas == []


def test_acumulados_por_maistro_y_total_de_la_obra_con_lo_sin_maistro_y_la_nomina_previa(
    g, a, b, time_machine, archivos_en_memoria
):
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})  # 1,178.214
    saldo_inicial.cerrar(control, g.obra)
    previa.guardar(g.residente, g.obra, g.obra.fecha_de_corte, D("1500"))
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=a
    )  # 8,836.605
    antes_del_corte_7(
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=a)
    )
    _pagar(g, a, S, "10000")
    el_dia(time_machine, HOY)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=b
    )  # 353.47598214, en centavos 353.48
    _pagar(g, a, EN_CURSO, "500")

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert _semana(de_la_obra, S) == [
        ("Chuy Ibarra", D("10000"), D("8836.61"), D("-1163.39")),
        (None, None, D("589.11"), None),
    ]
    # La diferencia de un total suma solo la de los renglones con pagado: lo de Pedro, aún sin
    # nómina, y lo «sin maistro» cuentan en el ganado y no en la diferencia.
    assert _renglones([s.total for s in de_la_obra.semanas]) == [
        (None, D("10000"), D("9425.72"), D("-1163.39")),
        (None, D("500"), D("353.48"), D("-500")),
    ]
    assert _con_el_real(de_la_obra.acumulado) == [
        ("Chuy Ibarra", D("10500"), D("8836.61"), D("-1663.39"), D("12000")),
        ("Pedro Soto", None, D("353.48"), None, D("480.02")),
        (None, None, D("589.11"), None, D("800")),
    ]
    assert _con_el_real([de_la_obra.previa]) == [
        (None, D("1500"), D("1178.21"), D("-321.79"), D("1600"))
    ]
    # 1,178.21 + 8,836.61 + 353.48 + 589.11; al lado, 1,600 + 12,000 + 480.02 + 800.
    assert _con_el_real([de_la_obra.total]) == [
        (None, D("12000"), D("10957.41"), D("-1985.18"), D("14880.02"))
    ]


def test_el_acumulado_y_el_total_suman_el_ganado_de_las_semanas_en_centavos(
    g, b, time_machine, archivos_en_memoria
):
    # Cada semana gana 353.47598214, que se ve 353.48: el acumulado es 706.96, no 706.95.
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=b)
    _pagar(g, b, S, "500")
    el_dia(time_machine, HOY)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.cimentacion(2)], 50, maistro=b)
    _pagar(g, b, EN_CURSO, "400")

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert _renglones([s.total for s in de_la_obra.semanas]) == [
        (None, D("500"), D("353.48"), D("-146.52")),
        (None, D("400"), D("353.48"), D("-46.52")),
    ]
    # Al lado, a salario real: 480.016 cada semana, 960.04 y no 960.03.
    assert _con_el_real(de_la_obra.acumulado) == [
        ("Pedro Soto", D("900"), D("706.96"), D("-193.04"), D("960.04"))
    ]
    assert _renglones([de_la_obra.total]) == [(None, D("900"), D("706.96"), D("-193.04"))]


def test_sin_ningun_pagado_la_diferencia_del_total_queda_vacia(
    g, a, time_machine, archivos_en_memoria
):
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=a)
    el_dia(time_machine, HOY)

    de_la_obra = comparacion.de_la_obra(g.obra)

    assert _renglones([s.total for s in de_la_obra.semanas]) == [
        (None, None, D("8836.61"), None),
        (None, None, D("0"), None),
    ]
    assert _renglones([de_la_obra.total]) == [(None, None, D("8836.61"), None)]
