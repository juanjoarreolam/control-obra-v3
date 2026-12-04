"""El valor ganado de mano de obra de una partida de varios conceptos (ADR 0020, spec #375): el
importe de mano de obra de sus conceptos por el incremento de paso de cada captura con maistro
mayor, como el de cualquier otra partida.

Los datos son la cimentación de `con_cimentacion_y_losas` en tres edificios, con la cuadrilla de
colado en las contraligas y en la losa plana (`mano_de_obra_en_los_colados`). La mano de obra de
cada contraliga es la mitad de su importe en las de 25x40 y la quinta parte en las de 25x35:
$78,566.50, $995.20, $566.40 y $5,909, $86,037.10 las cuatro juntas en «Contraligas». La losa
plana, que va entre la primera y las otras tres, lleva $48,804.60 y es su propia partida; la
excavación, $38,000. El Edificio 3 no trae la CT-2: su réplica junta las otras tres, $85,470.70.
Hoy es el martes 20/10/2026 (`conftest`): S es la semana del lunes 12/10.

El archivo no trae el salario base de la excavación ni del colado: la obra se compara a salario
real (#524), y esas son las cifras."""

import datetime
from decimal import Decimal as D

import pytest

from nomina import comparacion, semanal, valor_ganado
from nomina.tests.utiles import el_dia
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    CT2_25X35,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from programa import semanas
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

S = datetime.date(2026, 10, 12)
MARTES, JUEVES = datetime.date(2026, 10, 13), datetime.date(2026, 10, 15)


def _de_la_cimentacion(presupuesto, *cuales) -> list:
    """Esos conceptos de la «CIMENTACION EDIFICIO» del Edificio 1."""
    return [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual)) for cual in cuales]


def _tres_maistros_en_la_semana(time_machine, archivos_en_memoria):
    """Chuy sube del 0 al 25 y del 25 al 75 % las contraligas del Edificio 1; Pedro, del 0 al
    100 las del Edificio 3; Lalo, la losa plana del Edificio 2 a la mitad. Devuelve la obra, el
    residente y a Chuy."""
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra,
        edificios=3,
        sin_conceptos=[concepto_de_la_cimentacion(3, CT2_25X35)],
        mano_de_obra_en_los_colados=True,
    )
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)
    contraligas = _de_la_cimentacion(presupuesto, *CONTRALIGAS)
    edificio_1, _, edificio_3 = partidas.juntar(
        control, presupuesto, contraligas, "Contraligas"
    ).creadas
    (_, losa_plana_2, _) = partidas.elegir(
        control, presupuesto, _de_la_cimentacion(presupuesto, LOSA_PLANA)
    ).creadas
    chuy = crear_maistro(obra, nombre="Chuy Ibarra")
    pedro = crear_maistro(obra, nombre="Pedro Soto")
    lalo = crear_maistro(obra, nombre="Lalo Reyes")

    def capturar(partida, paso, maistro):
        capturar_con_foto(archivos_en_memoria, residente, obra, [partida], paso, maistro=maistro)

    el_dia(time_machine, MARTES)
    capturar(edificio_1, 25, chuy)
    capturar(edificio_3, 100, pedro)
    capturar(losa_plana_2, 50, lalo)
    el_dia(time_machine, JUEVES)
    capturar(edificio_1, 75, chuy)
    return obra, residente, chuy


def test_gana_la_mano_de_obra_de_sus_conceptos_por_el_incremento_de_paso(
    time_machine, archivos_en_memoria
):
    obra, _, _ = _tres_maistros_en_la_semana(time_machine, archivos_en_memoria)

    ganado = valor_ganado.de_la_semana(obra, semanas.de(obra, S))

    assert {importe.a_salario_base for importe in ganado.values()} == {None}
    assert {m.nombre: importe.a_salario_real for m, importe in ganado.items()} == {
        # El 75 % de las cuatro contraligas del Edificio 1 es 64,527.825: el empate de medio
        # centavo sube.
        "Chuy Ibarra": D("64527.83"),
        # Las tres contraligas del Edificio 3, completas.
        "Pedro Soto": D("85470.70"),
        # Control: la losa plana del Edificio 2, que va entre ellas, a la mitad con lo suyo.
        "Lalo Reyes": D("24402.30"),
    }


def test_la_diferencia_es_el_ganado_en_centavos_menos_lo_pagado(time_machine, archivos_en_memoria):
    obra, residente, chuy = _tres_maistros_en_la_semana(time_machine, archivos_en_memoria)
    semanal.guardar(residente, obra, semanas.de(obra, S), {chuy: D("70000.00")})

    (de_la_semana,) = comparacion.de_la_obra(obra).semanas
    (de_chuy,) = [r for r in de_la_semana.renglones if r.maistro == chuy]

    assert (de_chuy.pagado, de_chuy.ganado, de_chuy.diferencia) == (
        D("70000.00"),
        D("64527.83"),
        D("-5472.17"),
    )
