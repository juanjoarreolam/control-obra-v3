"""Las cuotas de mano de obra de una obra (spec #36, #51): lo pagado en un mes de IMSS, de
Infonavit y de impuesto sobre nómina, ya repartido entre obras. Se guardan por obra y mes, los
tres tipos juntos y todo o nada; un vacío borra y uno igual no cuenta como cambio. Un mes que no
ha empezado no se acepta, con el día en la hora de la app; los de antes de la app sí.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`); Arboleda tiene su fecha
de corte el 1 de octubre."""

import datetime
import zoneinfo
from decimal import Decimal as D

import pytest

from nomina import cuotas
from nomina.models import CuotaDeManoDeObra
from obras.tests.utiles import crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

IMSS = CuotaDeManoDeObra.Tipo.IMSS
INFONAVIT = CuotaDeManoDeObra.Tipo.INFONAVIT
ISN = CuotaDeManoDeObra.Tipo.IMPUESTO_SOBRE_NOMINA
OCTUBRE = datetime.date(2026, 10, 1)
NOVIEMBRE = datetime.date(2026, 11, 1)
DE_OCTUBRE = {IMSS: D("12345.67"), INFONAVIT: D("4321.09"), ISN: D("1500.00")}
MEXICO = zoneinfo.ZoneInfo("America/Mexico_City")
A_LAS_9 = datetime.datetime(2026, 10, 20, 9, tzinfo=MEXICO)


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda", fecha_de_corte=datetime.date(2026, 10, 1))


@pytest.fixture
def cumbres():
    return crear_obra("Las Cumbres")


@pytest.fixture
def rh():
    return crear_usuario("rh")


@pytest.fixture
def rh2():
    return crear_usuario("rh2")


def _montos(obra, mes) -> dict:
    return {r.tipo: r.monto for r in cuotas.del_mes(obra, mes) if r.monto is not None}


def _quien_y_cuando(obra, mes) -> dict:
    return {
        r.tipo: (r.capturada_por.username, r.capturada_en)
        for r in cuotas.del_mes(obra, mes)
        if r.cuota is not None
    }


def _a_las(time_machine, hora: datetime.datetime) -> None:
    time_machine.move_to(hora, tick=False)


# Se guardan por obra, con los tres tipos juntos, y con quién y cuándo.


def test_el_mes_trae_los_tres_tipos_en_orden_aunque_no_tenga_ninguno(arboleda):
    renglones = cuotas.del_mes(arboleda, OCTUBRE)

    assert [r.tipo for r in renglones] == [IMSS, INFONAVIT, ISN]
    assert [r.tipo.label for r in renglones] == ["IMSS", "Infonavit", "Impuesto sobre nómina"]
    assert [r.monto for r in renglones] == [None, None, None]


def test_rh_guarda_octubre_de_arboleda_con_los_tres_montos_cada_uno_con_rh_y_la_hora(arboleda, rh):
    guardado = cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)

    assert len(guardado.guardadas) == 3 and guardado.borradas == 0
    assert _montos(arboleda, OCTUBRE) == DE_OCTUBRE
    assert _quien_y_cuando(arboleda, OCTUBRE) == {
        IMSS: ("rh", A_LAS_9),
        INFONAVIT: ("rh", A_LAS_9),
        ISN: ("rh", A_LAS_9),
    }


def test_las_de_otra_obra_no_cambian_las_de_arboleda(arboleda, cumbres, rh):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)

    cuotas.guardar(rh, cumbres, OCTUBRE, {IMSS: D("999.00"), INFONAVIT: None, ISN: None})

    assert _montos(arboleda, OCTUBRE) == DE_OCTUBRE
    assert _montos(cumbres, OCTUBRE) == {IMSS: D("999.00")}


def test_un_monto_de_cero_se_acepta(arboleda, rh):
    cuotas.guardar(rh, arboleda, OCTUBRE, {IMSS: D("0.00"), INFONAVIT: None, ISN: None})

    assert _montos(arboleda, OCTUBRE) == {IMSS: D("0.00")}


# Todo o nada.


def test_con_un_monto_negativo_se_rechaza_todo(arboleda, rh):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)

    with pytest.raises(cuotas.CuotasRechazadas) as rechazo:
        cuotas.guardar(
            rh, arboleda, OCTUBRE, {**DE_OCTUBRE, IMSS: D("100.00"), INFONAVIT: D("-0.01")}
        )

    assert rechazo.value.porques == ["Infonavit: el monto no puede ser negativo."]
    assert _montos(arboleda, OCTUBRE) == DE_OCTUBRE


def test_un_monto_con_mas_de_dos_decimales_se_rechaza(arboleda, rh):
    with pytest.raises(cuotas.CuotasRechazadas) as rechazo:
        cuotas.guardar(rh, arboleda, OCTUBRE, {IMSS: D("1.005"), INFONAVIT: D("20"), ISN: None})

    assert rechazo.value.porques == ["IMSS: el monto va a centavos, con dos decimales a lo más."]
    assert _montos(arboleda, OCTUBRE) == {}


# Un vacío borra y uno igual no cuenta como cambio.


def test_un_campo_vacio_borra_lo_que_tenia_y_los_demas_siguen(arboleda, rh):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)

    guardado = cuotas.guardar(rh, arboleda, OCTUBRE, {**DE_OCTUBRE, INFONAVIT: None})

    assert guardado.borradas == 1 and guardado.guardadas == []
    assert _montos(arboleda, OCTUBRE) == {IMSS: D("12345.67"), ISN: D("1500.00")}


def test_un_monto_igual_no_cuenta_como_cambio_y_conserva_quien_y_cuando(
    arboleda, rh, rh2, time_machine
):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    a_las_11 = datetime.datetime(2026, 10, 20, 11, 15, tzinfo=MEXICO)
    _a_las(time_machine, a_las_11)

    guardado = cuotas.guardar(
        rh2, arboleda, OCTUBRE, {**DE_OCTUBRE, IMSS: D("12345.670"), INFONAVIT: D("4400.00")}
    )

    assert [c.tipo for c in guardado.guardadas] == [INFONAVIT]
    assert _montos(arboleda, OCTUBRE) == {**DE_OCTUBRE, INFONAVIT: D("4400.00")}
    assert _quien_y_cuando(arboleda, OCTUBRE) == {
        IMSS: ("rh", A_LAS_9),
        INFONAVIT: ("rh2", a_las_11),
        ISN: ("rh", A_LAS_9),
    }


# Los meses: uno que no ha empezado no se acepta; los de antes de la app, sí.


def test_noviembre_capturado_el_20_de_octubre_se_rechaza(arboleda, rh):
    with pytest.raises(cuotas.CuotasRechazadas) as rechazo:
        cuotas.guardar(rh, arboleda, NOVIEMBRE, DE_OCTUBRE)

    assert rechazo.value.porques == [
        "El mes de noviembre de 2026 aún no empieza: las cuotas se capturan del mes en curso "
        "o de los pasados."
    ]
    assert _montos(arboleda, NOVIEMBRE) == {}


@pytest.mark.parametrize("mes", [datetime.date(2026, 9, 1), datetime.date(2026, 8, 1)])
def test_los_meses_de_antes_de_la_fecha_de_corte_se_aceptan(arboleda, rh, mes):
    cuotas.guardar(rh, arboleda, mes, DE_OCTUBRE)

    assert _montos(arboleda, mes) == DE_OCTUBRE


def test_el_31_de_octubre_a_las_23_30_de_la_app_noviembre_aun_no_empieza(
    arboleda, rh, time_machine
):
    sabado = datetime.datetime(2026, 10, 31, 23, 30, tzinfo=MEXICO)
    _a_las(time_machine, sabado)
    assert sabado.astimezone(datetime.UTC) == datetime.datetime(
        2026, 11, 1, 5, 30, tzinfo=datetime.UTC
    )

    with pytest.raises(cuotas.CuotasRechazadas):
        cuotas.guardar(rh, arboleda, NOVIEMBRE, DE_OCTUBRE)

    assert _montos(arboleda, NOVIEMBRE) == {}


def test_el_1_de_noviembre_a_las_0_30_de_la_app_noviembre_se_acepta(arboleda, rh, time_machine):
    _a_las(time_machine, datetime.datetime(2026, 11, 1, 0, 30, tzinfo=MEXICO))

    cuotas.guardar(rh, arboleda, NOVIEMBRE, DE_OCTUBRE)

    assert _montos(arboleda, NOVIEMBRE) == DE_OCTUBRE


def test_un_mes_que_no_empieza_el_dia_1_se_rechaza(arboleda, rh):
    with pytest.raises(cuotas.CuotasRechazadas):
        cuotas.guardar(rh, arboleda, datetime.date(2026, 10, 15), DE_OCTUBRE)

    assert _montos(arboleda, OCTUBRE) == {}


# Los meses: su último día, el anterior y el siguiente, también al cambiar de año.


def _d(anio: int, mes: int, dia: int) -> datetime.date:
    return datetime.date(anio, mes, dia)


@pytest.mark.parametrize(
    ("mes", "ultimo", "anterior", "siguiente"),
    [
        (_d(2026, 10, 1), _d(2026, 10, 31), _d(2026, 9, 1), _d(2026, 11, 1)),
        (_d(2026, 11, 1), _d(2026, 11, 30), _d(2026, 10, 1), _d(2026, 12, 1)),
        (_d(2026, 12, 1), _d(2026, 12, 31), _d(2026, 11, 1), _d(2027, 1, 1)),
        (_d(2027, 1, 1), _d(2027, 1, 31), _d(2026, 12, 1), _d(2027, 2, 1)),
        (_d(2027, 2, 1), _d(2027, 2, 28), _d(2027, 1, 1), _d(2027, 3, 1)),
        (_d(2028, 2, 1), _d(2028, 2, 29), _d(2028, 1, 1), _d(2028, 3, 1)),
    ],
    ids=["octubre", "noviembre", "diciembre", "enero", "febrero", "febrero-bisiesto"],
)
def test_el_ultimo_dia_el_mes_anterior_y_el_siguiente(mes, ultimo, anterior, siguiente):
    assert cuotas.ultimo_dia(mes) == ultimo
    assert cuotas.anterior(mes) == anterior
    assert cuotas.siguiente(mes) == siguiente
