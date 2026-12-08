"""La semana de lunes a domingo y la quincena (1 al 15, 16 al fin de mes) de un día: las mismas
para todas las obras, para Cobro, Pagos y Reportes (spec #35, #37)."""

import datetime

import pytest

from cuentas import periodos


def _d(texto: str) -> datetime.date:
    return datetime.date.fromisoformat(texto)


@pytest.mark.parametrize(
    ("dia", "lunes", "domingo"),
    [
        ("2026-11-04", "2026-11-02", "2026-11-08"),  # miércoles
        ("2026-11-08", "2026-11-02", "2026-11-08"),  # domingo: la misma semana
        ("2026-11-02", "2026-11-02", "2026-11-08"),  # lunes
        ("2026-11-09", "2026-11-09", "2026-11-15"),  # el lunes siguiente: otra
    ],
)
def test_la_semana_de_un_dia_va_del_lunes_al_domingo_que_lo_contienen(dia, lunes, domingo):
    semana = periodos.semana(_d(dia))

    assert (semana.inicio, semana.fin) == (_d(lunes), _d(domingo))


@pytest.mark.parametrize(
    ("dia", "inicio", "fin"),
    [
        ("2026-11-01", "2026-11-01", "2026-11-15"),
        ("2026-11-15", "2026-11-01", "2026-11-15"),
        ("2026-11-16", "2026-11-16", "2026-11-30"),
        ("2026-12-31", "2026-12-16", "2026-12-31"),
        ("2027-02-20", "2027-02-16", "2027-02-28"),
        ("2028-02-20", "2028-02-16", "2028-02-29"),  # año bisiesto
    ],
)
def test_la_quincena_de_un_dia_va_del_1_al_15_o_del_16_al_fin_de_mes(dia, inicio, fin):
    quincena = periodos.quincena(_d(dia))

    assert (quincena.inicio, quincena.fin) == (_d(inicio), _d(fin))


def test_un_dia_esta_en_su_periodo_y_el_siguiente_a_su_fin_no():
    semana = periodos.semana(_d("2026-11-04"))
    quincena = periodos.quincena(_d("2026-11-04"))

    assert _d("2026-11-08") in semana
    assert _d("2026-11-09") not in semana
    assert _d("2026-11-01") not in semana
    assert _d("2026-11-15") in quincena
    assert _d("2026-11-16") not in quincena


def test_los_limites_van_de_las_0_00_del_inicio_a_las_0_00_del_dia_despues_del_fin():
    desde, hasta = periodos.semana(_d("2026-11-04")).limites()

    # Ciudad de México va 6 horas detrás de UTC en noviembre.
    assert desde == datetime.datetime(2026, 11, 2, 6, 0, tzinfo=datetime.UTC)
    assert hasta == datetime.datetime(2026, 11, 9, 6, 0, tzinfo=datetime.UTC)

    desde, hasta = periodos.quincena(_d("2026-11-20")).limites()

    assert desde == datetime.datetime(2026, 11, 16, 6, 0, tzinfo=datetime.UTC)
    assert hasta == datetime.datetime(2026, 12, 1, 6, 0, tzinfo=datetime.UTC)
