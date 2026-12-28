"""El reporte de costo por semana de la obra (#241, ADR 0016): de la primera semana con dato a la
que contiene el corte, el presupuesto ganado de la semana (por fecha de validación), su costo
real (consumo por fecha de registro, devengado por fecha de validación, nómina de la semana,
bolsa por fecha de recepción), los acumulados y los dos porcentajes: el físico sobre el importe de
las partidas y el de costo sobre el presupuesto total (#412).
La primera fila es «Antes de la app»: el ganado del saldo inicial de avance frente a las compras
previas, la nómina previa, el consumo previo del inventario inicial y lo que los contratos ya
traían estimado.

Misma obra que `test_costo`. Por lote, sin `(%)mo`: Muros 4,440 y Cimentación 13,332.4444, y
53,317.3332 las seis partidas; el presupuesto total de los tres edificios es 53,691.7332, con la
bolsa al centavo ($374.40; la explosión entera es 53,691.73608). El cemento se recibe a 200 el
bulto.
"""

import datetime
from decimal import Decimal as D

import pytest

from almacen import conteos, salidas
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from avance import capturas, saldo_inicial
from avance.tests.utiles import el_maistro
from compras import previas
from nomina import previa, semanal
from programa import semanas
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_costo import (
    HOY,
    PREVIA_DE_LA_ARENA,
    PREVIA_DEL_CEMENTO,
    _control,
    _destajo_de_muros_del_edificio_2,
    _el_dia,
    _recibir_cemento,
    _recibir_guantes,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto
cabo, rh = base.cabo, base.rh

MARTES_6 = datetime.date(2026, 10, 6)  # en la semana del lunes 5
LUNES_13 = datetime.date(2026, 10, 13)
TOTAL = D("53691.7332")


@pytest.fixture
def por_semanas(g, almacenista, cemex, robledo, foto, cabo, rh, time_machine, archivos_en_memoria):
    """Antes de la app: Cimentación 1 al 25 % de saldo inicial (3,333.1111 ganados), 2,705 de
    compras previas, 3,000 de nómina previa, un bulto que faltó al contar (200) y 1,000 que el
    destajo ya traía estimados. Semana del 5: salen 3 bultos a Muros 1 (600) y Muros 1 sube a
    25 (1,110). Semana del 12: nada. Semana del 19: se devuelve un bulto (-200), Muros 1 sube a
    50 (1,110), el destajo lleva Muros 2 al 50 (2,220 ganados, 750 devengados), la nómina de la
    semana (5,000) y los guantes de la bolsa (120)."""
    _el_dia(time_machine, MARTES_6)
    control = _control(g)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 25})
    saldo_inicial.cerrar(control, g.obra)
    _recibir_cemento(g, almacenista, cemex, robledo, foto)  # 10 bultos
    cemento = g.insumo("MAT-CEM")
    conteo = conteos.crear_inventario_inicial(almacenista, g.obra)
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=cemento), D("9"))
    hacer_inventario_inicial(almacenista, conteo)
    a_muros = salidas.registrar(almacenista, cemento, g.muros(1), D("3"), recibe=cabo)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=el_maistro(g.obra)
    )

    _el_dia(time_machine, HOY)
    salidas.devolver(almacenista, a_muros, D("1"))
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )
    _destajo_de_muros_del_edificio_2(g)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 50)
    semanal.guardar(rh, g.obra, semanas.en_curso(g.obra), {el_maistro(g.obra): D("5000")})
    _recibir_guantes(g, almacenista, cemex, robledo, foto)
    previa.guardar(rh, g.obra, datetime.date(2026, 9, 30), D("3000"))
    previas.guardar(g.compras, g.obra, {**PREVIA_DEL_CEMENTO, "partida": g.muros(1)})  # 2,105
    previas.guardar(g.compras, g.obra, PREVIA_DE_LA_ARENA)  # 600, sin partida
    return g


def _filas(reporte):
    return [
        (f.semana and f.semana.inicio, f.ganado, f.real, f.ganado_acumulado, f.real_acumulado)
        for f in reporte.filas
    ]


def test_cada_semana_lleva_lo_suyo_con_acumulados_desde_antes_de_la_app(por_semanas):
    reporte = costo.por_semana(por_semanas.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, D("3333.1111"), D("6905"), D("3333.1111"), D("6905")),
        (datetime.date(2026, 10, 5), D("1110"), D("600"), D("4443.1111"), D("7505")),
        (datetime.date(2026, 10, 12), 0, 0, D("4443.1111"), D("7505")),
        (datetime.date(2026, 10, 19), D("3330"), D("5670"), D("7773.1111"), D("13175")),
    ]
    antes = reporte.antes_de_la_app
    assert (
        antes.compras_previas,
        antes.nomina_previa,
        antes.inventario_inicial,
        antes.ya_estimado,
    ) == (D("2705"), D("3000"), D("200"), D("1000"))
    ultima = reporte.filas[-1]
    assert ultima.diferencia == D("5670") - D("3330")
    assert reporte.presupuesto == TOTAL
    # 7,773.1111 de 53,317.3332, sin la bolsa, y 13,175 de 53,691.7332, con ella al centavo.
    assert (round(ultima.fisico, 4), round(ultima.de_costo, 4)) == (D("14.5790"), D("24.5382"))
    assert round(reporte.filas[0].fisico, 4) == D("6.2515")  # 3,333.1111 de 53,317.3332


@pytest.mark.parametrize("al", [LUNES_13, HOY])
def test_los_acumulados_de_la_ultima_semana_son_los_de_la_vista_de_la_obra(por_semanas, al):
    obra = costo.de_la_obra(por_semanas.obra, al, con_bolsa=True)

    reporte = costo.por_semana(por_semanas.obra, al, con_bolsa=True)

    ultima = reporte.filas[-1]
    assert ultima.semana == semanas.de(por_semanas.obra, al)
    assert (ultima.ganado_acumulado, ultima.real_acumulado) == (
        obra.total.ganado,
        obra.total.real,
    )
    assert reporte.presupuesto == obra.total.presupuesto


def test_lo_registrado_antes_de_la_fecha_de_corte_cuenta_en_su_semana(
    g, almacenista, cemex, robledo, foto, cabo, time_machine
):
    cemento = g.insumo("MAT-CEM")
    _el_dia(time_machine, datetime.date(2026, 9, 29))  # en la semana del lunes 28
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe=cabo)  # 200
    _el_dia(time_machine, MARTES_6)
    salidas.registrar(almacenista, cemento, g.muros(1), D("3"), recibe=cabo)  # 600
    _el_dia(time_machine, HOY)
    g.obra.fecha_de_corte = datetime.date(2026, 10, 14)  # la cambiaron después: semana del 12
    g.obra.save()

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0, 0, 0),
        (datetime.date(2026, 9, 28), 0, D("200"), 0, D("200")),
        (datetime.date(2026, 10, 5), 0, D("600"), 0, D("800")),
        (datetime.date(2026, 10, 12), 0, 0, 0, D("800")),
        (datetime.date(2026, 10, 19), 0, 0, 0, D("800")),
    ]
    assert (
        reporte.filas[-1].real_acumulado == costo.de_la_obra(g.obra, HOY, con_bolsa=True).total.real
    )


def test_lo_capturado_el_dia_de_corte_cuenta_en_su_semana_contra_el_saldo(g, archivos_en_memoria):
    g.obra.fecha_de_corte = HOY  # el saldo se cierra con la fecha de corte: semana del 19
    g.obra.save()
    control = _control(g)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 50})
    saldo_inicial.cerrar(control, g.obra)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 75, maistro=el_maistro(g.obra)
    )

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, D("2220"), 0, D("2220"), 0),  # el 50 % de Muros 1 (4,440)
        (datetime.date(2026, 10, 19), D("1110"), 0, D("3330"), 0),  # del 50 al 75
    ]
    assert (
        reporte.filas[-1].ganado_acumulado
        == costo.de_la_obra(g.obra, HOY, con_bolsa=True).total.ganado
    )


def test_sin_saldo_inicial_ni_previos_antes_de_la_app_va_en_cero(g, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0, 0, 0),
        (datetime.date(2026, 10, 19), D("2220"), 0, D("2220"), 0),
    ]
    assert reporte.antes_de_la_app.real == 0


def test_un_dia_que_deja_la_partida_en_el_mismo_paso_no_abre_semana(
    g, time_machine, archivos_en_memoria
):
    _el_dia(time_machine, MARTES_6)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=el_maistro(g.obra)
    )
    capturas.capturar(
        g.residente, g.obra, [g.muros(1)], 0, motivo="Era otro edificio", maistro=el_maistro(g.obra)
    )
    _el_dia(time_machine, HOY)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0, 0, 0),
        (datetime.date(2026, 10, 19), D("2220"), 0, D("2220"), 0),  # el 50 % de Muros 1
    ]


def test_sin_ningun_dato_solo_esta_la_fila_de_antes_de_la_app(g):
    assert _filas(costo.por_semana(g.obra, HOY, con_bolsa=True)) == [(None, 0, 0, 0, 0)]
