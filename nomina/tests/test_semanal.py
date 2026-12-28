"""La nómina semanal (#234, ADR 0015): un monto por obra, maistro y semana de la obra, sin
estados ni autorización. Se guarda en masa; un monto vacío borra el renglón; solo semanas
pasadas o la en curso, y el maistro debe estar en la obra al capturar."""

import datetime
from decimal import Decimal as D

import pytest

from nomina import semanal
from nomina.models import NominaSemanal
from obras import maistros
from obras.tests.utiles import crear_maistro, crear_obra, crear_usuario
from programa import semanas

pytestmark = pytest.mark.django_db

DOMINGO = datetime.date(2026, 10, 18)  # el último día de la semana pasada


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def rh():
    return crear_usuario("recursos-humanos")


@pytest.fixture
def tres(obra):
    return [
        crear_maistro(obra, nombre="Chuy Ibarra"),
        crear_maistro(obra, nombre="Pedro Soto"),
        crear_maistro(obra, nombre="Toño Ruiz"),
    ]


def _montos(obra, semana):
    return {r.maistro.nombre: r.monto for r in semanal.de_la_semana(obra, semana) if r.monto}


def test_guardar_tres_montos_crea_tres_renglones_y_con_uno_vacio_quedan_dos(obra, rh, tres):
    chuy, pedro, tono = tres
    en_curso = semanas.en_curso(obra)

    semanal.guardar(rh, obra, en_curso, {chuy: D("4500"), pedro: D("3800.50"), tono: D("2900")})
    assert _montos(obra, en_curso) == {
        "Chuy Ibarra": D("4500"),
        "Pedro Soto": D("3800.50"),
        "Toño Ruiz": D("2900"),
    }

    semanal.guardar(rh, obra, en_curso, {chuy: D("4500"), pedro: None, tono: D("3000")})
    assert _montos(obra, en_curso) == {"Chuy Ibarra": D("4500"), "Toño Ruiz": D("3000")}


def test_guardar_la_misma_semana_dos_veces_no_duplica(obra, rh, tres):
    chuy, *_ = tres
    en_curso = semanas.en_curso(obra)

    semanal.guardar(rh, obra, en_curso, {chuy: D("4500")})
    semanal.guardar(rh, obra, en_curso, {chuy: D("4700")})

    assert [(r.maistro.nombre, r.monto) for r in semanal.de_la_semana(obra, en_curso)] == [
        ("Chuy Ibarra", D("4700")),
        ("Pedro Soto", None),
        ("Toño Ruiz", None),
    ]


def test_una_semana_pasada_se_captura_y_una_futura_se_rechaza(obra, rh, tres):
    chuy, *_ = tres
    en_curso = semanas.en_curso(obra)

    semanal.guardar(rh, obra, en_curso.anterior(3), {chuy: D("4100")})
    with pytest.raises(semanal.NominaRechazada, match="aún no"):
        semanal.guardar(rh, obra, en_curso.siguiente(), {chuy: D("4500")})

    assert _montos(obra, en_curso.anterior(3)) == {"Chuy Ibarra": D("4100")}
    assert _montos(obra, en_curso.siguiente()) == {}


def test_una_fecha_que_no_es_el_inicio_de_una_semana_de_la_obra_se_rechaza(obra, rh, tres):
    chuy, *_ = tres

    with pytest.raises(semanal.NominaRechazada, match="semana"):
        semanal.guardar(rh, obra, semanas.Semana(DOMINGO), {chuy: D("4500")})

    assert not NominaSemanal.objects.filter(obra=obra).exists()  # ni la del domingo


def test_un_monto_negativo_se_rechaza_y_no_se_guarda_nada(obra, rh, tres):
    chuy, pedro, _ = tres

    with pytest.raises(semanal.NominaRechazada, match="Pedro Soto"):
        semanal.guardar(rh, obra, semanas.en_curso(obra), {chuy: D("4500"), pedro: D("-1")})

    assert _montos(obra, semanas.en_curso(obra)) == {}


def test_cada_renglon_guarda_quien_y_cuando_lo_capturo_por_ultima_vez(obra, rh, tres, time_machine):
    chuy, pedro, _ = tres
    otra = crear_usuario("otra-de-rh")
    en_curso = semanas.en_curso(obra)
    semanal.guardar(rh, obra, en_curso, {chuy: D("4500"), pedro: D("3800")})

    time_machine.shift(datetime.timedelta(hours=2))
    semanal.guardar(otra, obra, en_curso, {chuy: D("4500"), pedro: D("3900")})

    por_maistro = {r.maistro: r for r in semanal.de_la_semana(obra, en_curso)}
    assert por_maistro[chuy].capturada_por == rh  # no cambió: se queda quien lo capturó
    assert por_maistro[pedro].capturada_por == otra
    assert por_maistro[pedro].capturada_en > por_maistro[chuy].capturada_en


def test_un_maistro_que_no_esta_en_la_obra_no_se_captura(obra, rh, tres):
    valle = crear_obra("Real del Valle")
    de_otra = crear_maistro(valle, nombre="Rafa Luna")
    baja = tres[0]
    maistros.cambiar(rh, baja, nombre=baja.nombre, activo=False, obras=[obra], entre=[obra])
    en_curso = semanas.en_curso(obra)

    with pytest.raises(semanal.NominaRechazada, match="Rafa Luna"):
        semanal.guardar(rh, obra, en_curso, {de_otra: D("4500")})
    with pytest.raises(semanal.NominaRechazada, match="Chuy Ibarra"):
        semanal.guardar(rh, obra, en_curso, {baja: D("4500")})

    assert _montos(obra, en_curso) == {}


def test_quien_salio_de_la_obra_y_ya_no_tiene_monto_no_frena_si_no_se_toco(obra, rh, tres):
    """Su monto se mostraba al abrir y otra persona lo borró: llega igual y no es un alta."""
    chuy, pedro, _ = tres
    en_curso = semanas.en_curso(obra)
    maistros.cambiar(rh, chuy, nombre=chuy.nombre, activo=False, obras=[obra], entre=[obra])
    montos = {chuy: D("4500"), pedro: D("3000")}

    with pytest.raises(semanal.NominaRechazada, match="Chuy Ibarra"):  # control: tocado, sí
        semanal.guardar(rh, obra, en_curso, montos, mostrado={chuy: D("4400"), pedro: None})
    semanal.guardar(rh, obra, en_curso, montos, mostrado={chuy: D("4500"), pedro: None})

    assert _montos(obra, en_curso) == {"Pedro Soto": D("3000")}


def test_el_que_salio_de_la_obra_aparece_solo_en_las_semanas_en_que_tiene_monto(obra, rh, tres):
    chuy, *_ = tres
    en_curso = semanas.en_curso(obra)
    pasada = en_curso.anterior()
    semanal.guardar(rh, obra, pasada, {chuy: D("4500")})

    maistros.cambiar(rh, chuy, nombre=chuy.nombre, activo=True, obras=[], entre=[obra])

    assert [r.maistro.nombre for r in semanal.de_la_semana(obra, pasada)] == [
        "Chuy Ibarra",
        "Pedro Soto",
        "Toño Ruiz",
    ]
    assert [r.maistro.nombre for r in semanal.de_la_semana(obra, en_curso)] == [
        "Pedro Soto",
        "Toño Ruiz",
    ]


def test_el_monto_de_quien_ya_salio_se_corrige_y_se_borra(obra, rh, tres):
    chuy, *_ = tres
    pasada = semanas.en_curso(obra).anterior()
    semanal.guardar(rh, obra, pasada, {chuy: D("4500")})
    maistros.cambiar(rh, chuy, nombre=chuy.nombre, activo=False, obras=[], entre=[obra])

    semanal.guardar(rh, obra, pasada, {chuy: D("4400")})
    assert _montos(obra, pasada) == {"Chuy Ibarra": D("4400")}

    semanal.guardar(rh, obra, pasada, {chuy: None})
    assert _montos(obra, pasada) == {}


def test_la_nomina_de_una_obra_no_se_mezcla_con_la_de_otra(obra, rh, tres):
    chuy, *_ = tres
    valle = crear_obra("Real del Valle")
    chuy.obras.add(valle)
    semana = semanas.en_curso(obra)

    semanal.guardar(rh, obra, semana, {chuy: D("4500")})
    semanal.guardar(rh, valle, semanas.en_curso(valle), {chuy: D("1200")})

    assert _montos(obra, semana) == {"Chuy Ibarra": D("4500")}
    assert _montos(valle, semanas.en_curso(valle)) == {"Chuy Ibarra": D("1200")}


def test_lo_pagado_por_semana_suma_a_todos_los_maistros_hasta_la_semana_pedida(obra, rh, tres):
    chuy, pedro, _ = tres
    en_curso = semanas.en_curso(obra)
    pasada, antepasada = en_curso.anterior(), en_curso.anterior(2)
    semanal.guardar(rh, obra, antepasada, {chuy: D("1000")})
    semanal.guardar(rh, obra, pasada, {chuy: D("4500"), pedro: D("3800.50")})
    semanal.guardar(rh, obra, en_curso, {pedro: D("2000")})

    assert semanal.por_semana(obra, pasada) == {antepasada: D("1000"), pasada: D("8300.50")}
    assert semanal.por_semana(obra, en_curso)[en_curso] == D("2000")
