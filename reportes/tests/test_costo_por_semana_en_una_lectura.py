"""La vista por semana del reporte de costo lee el consumo del almacén una sola vez (#784): las
mismas consultas con pocas semanas que con muchas, cada salida en la semana de su fecha local de
registro y un día con movimientos que suman cero abre su semana.

Obra Arboleda; su semana empieza el lunes. El cemento gris se recibe a 200 el bulto.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import salidas
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_costo import HOY, _el_dia, _recibir_cemento

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cemex, robledo, foto, cabo = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
)

LUNES_5 = datetime.date(2026, 10, 5)
MARTES_13 = datetime.date(2026, 10, 13)
LUNES_7_DIC = datetime.date(2026, 12, 7)
_UNA_SEMANA = datetime.timedelta(days=7)


def _filas(reporte):
    return [(f.semana and f.semana.inicio, f.real, f.real_acumulado) for f in reporte.filas]


def _a_las(time_machine, dia: int, hora: int, minuto: int) -> None:
    """Una hora de octubre de 2026 en UTC."""
    time_machine.move_to(
        datetime.datetime(2026, 10, dia, hora, minuto, tzinfo=datetime.UTC), tick=False
    )


@pytest.fixture
def cada_semana(g, almacenista, cemex, robledo, foto, cabo, time_machine):
    """Fecha de corte el lunes 5 oct; sale 1 bulto (200) a Muros del Edificio 1 cada lunes, del
    5 oct al 7 dic: diez semanas."""
    g.obra.fecha_de_corte = LUNES_5
    g.obra.save()
    _el_dia(time_machine, LUNES_5)
    _recibir_cemento(g, almacenista, cemex, robledo, foto)  # 10 bultos
    cemento = g.insumo("MAT-CEM")
    for semana in range(10):
        _el_dia(time_machine, LUNES_5 + semana * _UNA_SEMANA)
        salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe=cabo)
    return g


@pytest.mark.parametrize("vista", ["reportes:semanas", "reportes:semanas_excel"])
def test_la_vista_por_semana_y_su_excel_consultan_lo_mismo_con_2_semanas_que_con_10(
    client, cada_semana, vista
):
    client.force_login(cada_semana.direccion)
    url = reverse(vista, args=[cada_semana.obra.pk])

    def consultas(al: datetime.date) -> int:
        with CaptureQueriesContext(connection) as hechas:
            respuesta = client.get(url, {"al": al.isoformat()})
        assert respuesta.status_code == 200
        return len(hechas)

    consultas(LUNES_7_DIC)  # la primera llena los cachés de la sesión y de los tipos de contenido

    assert consultas(MARTES_13) == consultas(LUNES_7_DIC)


@pytest.mark.parametrize(("al", "semanas"), [(MARTES_13, 2), (LUNES_7_DIC, 10)])
def test_con_pocas_o_muchas_semanas_cada_una_lleva_su_salida(cada_semana, al, semanas):
    reporte = costo.por_semana(cada_semana.obra, al, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0),
        *((LUNES_5 + n * _UNA_SEMANA, D("200"), D("200") * (n + 1)) for n in range(semanas)),
    ]


def test_cada_salida_cae_en_la_semana_de_su_fecha_local_de_registro(
    g, almacenista, cemex, robledo, foto, cabo, time_machine
):
    cemento = g.insumo("MAT-CEM")
    _el_dia(time_machine, LUNES_5)
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    _a_las(time_machine, 12, 5, 30)  # domingo 11, 23:30 en la Ciudad de México
    salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe=cabo)
    _a_las(time_machine, 12, 6, 30)  # lunes 12, 00:30 en la Ciudad de México
    salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe=cabo)
    _el_dia(time_machine, HOY)

    reporte = costo.por_semana(g.obra, MARTES_13, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0),
        (LUNES_5, D("200"), D("200")),
        (datetime.date(2026, 10, 12), D("200"), D("400")),
    ]


def test_un_dia_con_movimientos_que_suman_cero_abre_su_semana(
    g, almacenista, cemex, robledo, foto, cabo, time_machine
):
    cemento = g.insumo("MAT-CEM")
    _el_dia(time_machine, datetime.date(2026, 9, 29))  # en la semana del lunes 28
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    salida = salidas.registrar(almacenista, cemento, g.muros(1), D("1"), recibe=cabo)
    salidas.devolver(almacenista, salida, D("1"))
    _el_dia(time_machine, HOY)
    g.obra.fecha_de_corte = datetime.date(2026, 10, 14)  # la cambiaron después: semana del 12
    g.obra.save()

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == [
        (None, 0, 0),
        (datetime.date(2026, 9, 28), 0, 0),
        (LUNES_5, 0, 0),
        (datetime.date(2026, 10, 12), 0, 0),
        (datetime.date(2026, 10, 19), 0, 0),
    ]
