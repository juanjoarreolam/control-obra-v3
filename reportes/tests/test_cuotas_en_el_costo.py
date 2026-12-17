"""Las cuotas de mano de obra en el costo real (#54, spec #36): suman al real de «Mano de obra»,
junto a la nómina, a partir del último día de su mes; en la vista por semana caen en la semana de
ese día, y las de un mes que terminó antes de la fecha de corte, en «Antes de la app». El bloque
de nómina las muestra aparte. No entran a la vista por partida ni a la comparación de lo pagado
contra el valor ganado.

La obra armada de `test_costo`, con la fecha de corte el 1 oct y semanas que empiezan en lunes.
Al martes 20 oct, «Mano de obra» tiene 12,480.096 de presupuesto, 3,440.008 de ganado y 10,000 de
real: la nómina previa del 30 sep (3,000) y las semanas del 12 oct (2,000) y del 19 oct (5,000).
El destajo de Muros del Edificio 2 deja «Subcontrato» en 0, 0 y 1,750. Sin cuotas, el real total
es 7,705 al 15 oct y 15,375 al 29 y al 31; «Antes de la app», 5,705 al 15 y 6,705 al 29 y al 31.

Cuotas: septiembre, IMSS 1,000, Infonavit 300 e impuesto sobre nómina 200 (1,500); octubre,
12,345.67, 4,321.09 y 1,500 (18,166.76). El reporte se pide con el reloj en el lunes 2 nov, en
tres cortes de octubre: el jueves 15, a la mitad del mes; el jueves 29, dos días antes de su
último día y en su misma semana de la obra (del lunes 26 oct al domingo 1 nov); y el sábado 31.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from nomina import comparacion, cuotas
from nomina.models import CuotaDeManoDeObra
from reportes import costo, notas
from reportes.tests import test_costo as base
from reportes.tests.test_costo import _el_dia
from reportes.tests.test_excel import _bloque, _filas, _libro, _numero
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_hoy, g, armada = base._hoy, base.g, base.armada
almacenista, cemex, robledo, foto, cabo, rh, contabilidad = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
    base.rh,
    base.contabilidad,
)

Tipo = CuotaDeManoDeObra.Tipo
SEPTIEMBRE = datetime.date(2026, 9, 1)
OCTUBRE = datetime.date(2026, 10, 1)
JUEVES_15 = datetime.date(2026, 10, 15)
JUEVES_29 = datetime.date(2026, 10, 29)
SABADO_31 = datetime.date(2026, 10, 31)
LUNES_2_NOV = datetime.date(2026, 11, 2)
LUNES_26 = datetime.date(2026, 10, 26)
TOTAL = D("53691.7332")  # la explosión sin `(%)mo` más la bolsa al centavo


def _capturar_las_cuotas(rh, obra) -> None:
    cuotas.guardar(
        rh,
        obra,
        SEPTIEMBRE,
        {Tipo.IMSS: D("1000"), Tipo.INFONAVIT: D("300"), Tipo.IMPUESTO_SOBRE_NOMINA: D("200")},
    )
    cuotas.guardar(
        rh,
        obra,
        OCTUBRE,
        {
            Tipo.IMSS: D("12345.67"),
            Tipo.INFONAVIT: D("4321.09"),
            Tipo.IMPUESTO_SOBRE_NOMINA: D("1500"),
        },
    )


@pytest.fixture
def con_cuotas(armada, rh, time_machine):
    """La obra armada con las cuotas de septiembre y octubre, y el reloj en el lunes 2 nov."""
    _capturar_las_cuotas(rh, armada.obra)
    _el_dia(time_machine, LUNES_2_NOV)
    return armada


def _mano_de_obra(reporte) -> costo.RenglonDelCosto:
    (renglon,) = [r for r in reporte.por_tipo if r.nombre == "Mano de obra"]
    return renglon


def _semana(reporte, inicio) -> costo.DeLaSemana:
    (fila,) = [f for f in reporte.filas if (f.semana and f.semana.inicio) == inicio]
    return fila


# La vista de la obra.


@pytest.mark.parametrize(
    ("al", "real"),
    [
        (JUEVES_15, D("6500")),  # la nómina previa, la semana del 12 oct y septiembre
        (JUEVES_29, D("11500")),  # octubre aún no cuenta
        (SABADO_31, D("29666.76")),
    ],
)
def test_las_cuotas_de_un_mes_suman_a_la_mano_de_obra_desde_su_ultimo_dia(con_cuotas, al, real):
    reporte = costo.de_la_obra(con_cuotas.obra, al, con_bolsa=True)

    assert _mano_de_obra(reporte).real == real


def test_las_cuotas_no_cambian_el_presupuesto_ni_el_ganado_y_las_del_destajo_no_van_a_subcontrato(
    con_cuotas,
):
    reporte = costo.de_la_obra(con_cuotas.obra, SABADO_31, con_bolsa=True)

    por_tipo = {r.nombre: (r.presupuesto, r.ganado, r.real) for r in reporte.por_tipo}
    assert por_tipo["Mano de obra"] == (D("12480.096"), D("3440.008"), D("29666.76"))
    assert por_tipo["Subcontrato"] == (0, 0, D("1750"))


@pytest.mark.parametrize(
    ("al", "previa", "semanales", "de_las_cuotas", "total"),
    [
        (SABADO_31, D("3000"), D("7000"), D("19666.76"), D("29666.76")),
        (JUEVES_15, D("3000"), D("2000"), D("1500"), D("6500")),
    ],
)
def test_el_bloque_de_nomina_lleva_las_cuotas_aparte(
    con_cuotas, al, previa, semanales, de_las_cuotas, total
):
    reporte = costo.de_la_obra(con_cuotas.obra, al, con_bolsa=True)

    nomina = reporte.nomina
    assert (nomina.previa, nomina.semanales, nomina.cuotas, nomina.total) == (
        previa,
        semanales,
        de_las_cuotas,
        total,
    )
    assert nomina.total == _mano_de_obra(reporte).real


def test_la_pantalla_de_la_obra_muestra_las_cuotas_en_el_bloque_de_nomina(client, con_cuotas):
    client.force_login(con_cuotas.direccion)

    html = client.get(_url("reportes:obra", con_cuotas.obra, al=SABADO_31)).text

    nomina = texto(elemento(html, "[data-nomina]"))
    assert "Nómina previa $3,000.00" in nomina
    assert "Semanales hasta la del 26/10/2026 $7,000.00" in nomina
    assert "Cuotas de mano de obra $19,666.76" in nomina
    assert "Total $29,666.76" in nomina


def test_el_excel_lleva_las_cuotas_en_la_nomina_en_la_obra_y_en_las_semanas(client, con_cuotas):
    obra = con_cuotas.obra
    client.force_login(con_cuotas.direccion)

    de_la_obra = _filas(_libro(client.get(_url("reportes:obra_excel", obra, al=SABADO_31))))
    por_semana = _filas(_libro(client.get(_url("reportes:semanas_excel", obra, al=SABADO_31))))

    assert [(f[0], _numero(f[1])) for f in _bloque(de_la_obra, "Nómina", "Importe")[:4]] == [
        ("Nómina previa", D("3000")),
        ("Semanales", D("7000")),
        ("Cuotas de mano de obra", D("19666.76")),
        ("Total", D("29666.76")),
    ]
    (mano_de_obra,) = [f for f in _bloque(de_la_obra, "Tipo de insumo") if f[0] == "Mano de obra"]
    assert _numero(mano_de_obra[3]) == D("29666.76")
    semanas = _bloque(por_semana, "Semana del")
    (antes,) = [f for f in semanas if f[0] == notas.ANTES_DE_LA_APP]
    assert _numero(antes[3]) == D("8205")
    (del_26,) = [f for f in semanas if f[0] == datetime.datetime(2026, 10, 26)]
    assert _numero(del_26[3]) == D("18166.76")
    de_antes = {f[0]: f[1] for f in _bloque(por_semana, notas.ANTES_DE_LA_APP, "Importe")}
    assert _numero(de_antes["Cuotas de mano de obra"]) == D("1500")


# La vista por semana.


def test_al_31_octubre_cae_en_la_semana_de_su_ultimo_dia_y_septiembre_antes_de_la_app(
    con_cuotas,
):
    reporte = costo.por_semana(con_cuotas.obra, SABADO_31, con_bolsa=True)

    antes = reporte.antes_de_la_app
    # Las compras previas, la nómina previa, lo ya estimado y las cuotas de septiembre.
    assert (
        antes.compras_previas - antes.descontado,
        antes.nomina_previa,
        antes.ya_estimado,
        antes.cuotas,
    ) == (D("2705"), D("3000"), D("1000"), D("1500"))
    assert antes.real == D("8205")
    assert reporte.filas[0].real == D("8205")
    assert _semana(reporte, LUNES_26).real == D("18166.76")
    ultima = reporte.filas[-1]
    assert (ultima.semana.inicio, ultima.real_acumulado) == (LUNES_26, D("35041.76"))
    assert reporte.presupuesto == TOTAL
    assert round(ultima.de_costo, 4) == D("65.2647")  # 35,041.76 entre 53,691.7332


def test_al_29_octubre_no_cuenta_aunque_su_ultimo_dia_caiga_en_la_misma_semana(con_cuotas):
    reporte = costo.por_semana(con_cuotas.obra, JUEVES_29, con_bolsa=True)

    assert _semana(reporte, LUNES_26).real == 0
    assert reporte.filas[-1].real_acumulado == D("16875")
    assert reporte.antes_de_la_app.cuotas == D("1500")  # control: septiembre sí


def test_al_15_la_ultima_fila_es_la_del_12_con_septiembre_en_antes_de_la_app(con_cuotas):
    reporte = costo.por_semana(con_cuotas.obra, JUEVES_15, con_bolsa=True)

    ultima = reporte.filas[-1]
    assert (ultima.semana.inicio, ultima.real_acumulado) == (
        datetime.date(2026, 10, 12),
        D("9205"),
    )


@pytest.mark.parametrize("al", [JUEVES_15, JUEVES_29, SABADO_31])
def test_la_ultima_fila_acumula_lo_mismo_que_la_vista_de_la_obra(con_cuotas, al):
    de_la_obra = costo.de_la_obra(con_cuotas.obra, al, con_bolsa=True)

    reporte = costo.por_semana(con_cuotas.obra, al, con_bolsa=True)

    assert reporte.filas[-1].real_acumulado == de_la_obra.total.real
    assert reporte.presupuesto == de_la_obra.total.presupuesto == TOTAL


def test_con_la_fecha_de_corte_en_el_ultimo_dia_del_mes_el_mes_cae_en_su_semana(con_cuotas):
    obra = con_cuotas.obra
    obra.fecha_de_corte = datetime.date(2026, 9, 30)
    obra.save()

    reporte = costo.por_semana(obra, SABADO_31, con_bolsa=True)

    assert reporte.antes_de_la_app.cuotas == 0
    assert _semana(reporte, datetime.date(2026, 9, 28)).real == D("1500")
    assert _semana(reporte, LUNES_26).real == D("18166.76")  # control: octubre, en la suya
    de_la_obra = costo.de_la_obra(obra, SABADO_31, con_bolsa=True)
    assert reporte.filas[-1].real_acumulado == de_la_obra.total.real


def test_la_pantalla_por_semana_nombra_las_cuotas_de_antes_de_la_app(client, con_cuotas):
    client.force_login(con_cuotas.direccion)

    html = client.get(_url("reportes:semanas", con_cuotas.obra, al=SABADO_31)).text

    antes = texto(elemento(html, "[data-antes-de-la-app]"))
    assert "las cuotas de mano de obra de los meses que terminaron antes de la fecha de corte" in (
        antes
    )
    assert "($1,500.00)" in antes
    assert "la nómina previa ($3,000.00)" in antes  # control: lo que ya nombraba
    nota = texto(elemento(html, "[data-nota-de-las-semanas]"))
    assert "las cuotas de mano de obra" in nota


# Lo que no cambia.


def test_las_cuotas_no_entran_a_la_vista_por_partida(armada, rh, time_machine):
    obra = armada.obra
    _el_dia(time_machine, LUNES_2_NOV)
    sin_cuotas = costo.de_la_obra(obra, SABADO_31, con_bolsa=True).total.real

    _capturar_las_cuotas(rh, obra)

    assert costo.por_partida(obra, SABADO_31, con_bolsa=True).total.real == D("3655")
    # Control: el real de la vista de la obra sí sube.
    assert sin_cuotas == D("15375")
    assert costo.de_la_obra(obra, SABADO_31, con_bolsa=True).total.real == D("35041.76")


def test_las_cuotas_no_entran_a_la_comparacion_de_lo_pagado_contra_el_ganado(con_cuotas):
    resultado = comparacion.de_la_obra(con_cuotas.obra, LUNES_2_NOV)

    pagado = {s.semana.inicio: s.total.pagado for s in resultado.semanas}
    assert pagado[datetime.date(2026, 10, 12)] == D("2000")
    assert pagado[datetime.date(2026, 10, 19)] == D("5000")
    assert resultado.total.pagado == D("10000")  # la nómina previa y las dos semanas


# Los textos.


def test_la_nota_de_la_mano_de_obra_dice_que_su_real_es_la_nomina_mas_las_cuotas(
    client, con_cuotas
):
    client.force_login(con_cuotas.direccion)

    html = client.get(_url("reportes:obra", con_cuotas.obra, al=SABADO_31)).text

    (renglon,) = [r for r in elementos(html, "[data-tipo-de-insumo]") if "Mano de obra" in r]
    nota = texto(renglon)
    assert "el real es la nómina más las cuotas de mano de obra" in nota
    assert "la nómina no" not in nota
    assert "a salario real" not in nota  # el real no va a salario real: faltan las prestaciones
    assert "trae factor de salario real" in nota  # control: lo de Opus sigue


def test_las_notas_por_partida_dicen_que_las_cuotas_son_de_la_obra(con_cuotas):
    for con_bolsa in (True, False):
        reporte = costo.por_partida(con_cuotas.obra, SABADO_31, con_bolsa=con_bolsa)

        de_la_vista = notas.por_partida(reporte)

        assert "las cuotas de mano de obra" in de_la_vista.real
        assert "son de la obra: están en su vista" in de_la_vista.real
    assert "su costo real está en la nómina y las cuotas de la obra" in de_la_vista.mano_de_obra


def _url(vista, obra, **parametros):
    url = reverse(vista, args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v.isoformat()}" for k, v in parametros.items())
    return url
