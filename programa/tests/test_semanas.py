"""La semana de la obra (#213): de su día de inicio al anterior de la siguiente, congelada desde
ese día."""

import datetime

import pytest

from obras.models import DiaDeLaSemana, Obra
from programa import semanas


def dia(d: int, mes: int = 10) -> datetime.date:
    return datetime.date(2026, mes, d)


def obra(inicio=DiaDeLaSemana.LUNES) -> Obra:
    return Obra(nombre="Bosques Arboleda", inicio_de_semana=inicio)


@pytest.mark.parametrize(
    ("inicio", "del_", "al"),
    [(DiaDeLaSemana.JUEVES, dia(15), dia(21)), (DiaDeLaSemana.LUNES, dia(19), dia(25))],
)
def test_la_semana_de_una_fecha_va_del_dia_de_inicio_al_anterior_de_la_siguiente(inicio, del_, al):
    semana = semanas.de(obra(inicio), dia(20))

    assert (semana.inicio, semana.fin) == (del_, al)
    assert dia(20) in semana
    assert del_ in semana and al in semana
    assert del_ - datetime.timedelta(days=1) not in semana
    assert al + datetime.timedelta(days=1) not in semana


def test_el_dia_de_inicio_es_el_primero_de_su_semana():
    assert semanas.de(obra(DiaDeLaSemana.JUEVES), dia(15)).inicio == dia(15)
    assert semanas.de(obra(DiaDeLaSemana.JUEVES), dia(14)).inicio == dia(8)


def test_las_semanas_visibles_son_la_en_curso_y_4_adelante_y_solo_la_en_curso_esta_congelada():
    visibles = semanas.visibles(obra(), hoy=dia(20))

    assert [s.inicio for s in visibles] == [dia(19), dia(26), dia(2, 11), dia(9, 11), dia(16, 11)]
    assert [s.congelada(hoy=dia(20)) for s in visibles] == [True, False, False, False, False]
    assert visibles[0] == semanas.en_curso(obra(), hoy=dia(20))
    assert semanas.editables(obra(), hoy=dia(20)) == visibles[1:]


def test_una_semana_se_congela_desde_su_dia_de_inicio():
    semana = semanas.de(obra(), dia(26))

    assert not semana.congelada(hoy=dia(25))
    assert semana.congelada(hoy=dia(26))
    assert semana.congelada(hoy=dia(9, 11))


def test_de_una_semana_se_pasa_a_la_anterior_y_a_la_siguiente():
    jueves = obra(DiaDeLaSemana.JUEVES)
    semana = semanas.de(jueves, dia(20))

    assert semana.siguiente() == semanas.de(jueves, dia(22))
    assert semana.anterior() == semanas.de(jueves, dia(8))
    assert semana.siguiente(4).inicio == dia(12, 11)
    assert semana.anterior() < semana < semana.siguiente()


def test_hoy_es_el_dia_en_la_zona_horaria_de_la_app(time_machine):
    # El lunes 19 a las 3:00 UTC todavía es domingo 18 en la hora de la app: sigue la del 12.
    time_machine.move_to(datetime.datetime(2026, 10, 19, 3, tzinfo=datetime.UTC), tick=False)

    assert semanas.en_curso(obra()).inicio == dia(12)
    assert not semanas.de(obra(), dia(19)).congelada()
    assert semanas.visibles(obra())[0].inicio == dia(12)

    time_machine.move_to(datetime.datetime(2026, 10, 19, 7, tzinfo=datetime.UTC), tick=False)

    assert semanas.en_curso(obra()).inicio == dia(19)
    assert semanas.de(obra(), dia(19)).congelada()
