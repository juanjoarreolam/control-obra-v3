"""Las fechas y los colores de lo por pagar en Pagos (#44): cada renglón vence, se programa (por
ahora, en su vencimiento) y lleva el color de su proximidad, con el día en la hora de la app y
las semanas de lunes a domingo; la lista se ordena por fecha programada.

Los datos están en `pagos.tests.casos_de_las_fechas`.
"""

from decimal import Decimal as D

import pytest

from pagos import lo_por_pagar
from pagos.lo_por_pagar import Color
from pagos.tests.casos_de_las_fechas import HOY, Fechas, dia
from subcontratos.models import AnticipoDelContrato
from tests.a_la_hora import a_las

pytestmark = pytest.mark.django_db

VENCIDO, ESTA_SEMANA, LA_PROXIMA, DESPUES = (
    Color.VENCIDO,
    Color.ESTA_SEMANA,
    Color.LA_PROXIMA,
    Color.DESPUES,
)


@pytest.fixture
def c(archivos_en_memoria):
    return Fechas(archivos_en_memoria)


def _por_nombre(c, lectura) -> dict:
    renglones = {c.nombre(r): r for r in lectura.renglones}
    assert len(renglones) == len(lectura.renglones)
    return renglones


def _el_dia(c, hoy=HOY) -> dict:
    """Los renglones de lo por pagar de contabilidad, el día `hoy`, por su nombre."""
    return _por_nombre(c, lo_por_pagar.de(c.contabilidad, hoy))


def _vencen(c, *nombres) -> dict:
    renglones = _el_dia(c)
    return {nombre: renglones[nombre].vence for nombre in nombres}


def _colores(c, *nombres, hoy=HOY) -> dict:
    renglones = _el_dia(c, hoy)
    return {nombre: renglones[nombre].color for nombre in nombres}


# La factura vence en su fecha, en la hora de la app, más los días de crédito de su pedido.


def test_fa_fc_y_fd_vencen_a_los_30_dias_de_ca1(c):
    assert _vencen(c, "Fa", "Fc", "Fd") == {
        "Fa": dia(10, 31),
        "Fc": dia(11, 11),
        "Fd": dia(11, 19),
    }


def test_fb_de_las_23_30_vence_el_4_nov_no_el_5_que_daria_su_hora_en_utc(c):
    assert _vencen(c, "Fb") == {"Fb": dia(11, 4)}


def test_la_fecha_de_fb_de_las_23_30_es_el_5_oct_no_el_6_que_daria_su_hora_en_utc(c):
    renglones = _el_dia(c)

    assert renglones["Fb"].fecha == dia(10, 5)
    assert renglones["Fa"].fecha == dia(10, 1)  # control: la de mediodía, su día


def test_ga_y_gb_vencen_en_su_fecha_porque_ca2_es_de_contado(c):
    assert c.ca2.dias_de_credito == 0
    assert _vencen(c, "Ga", "Gb") == {"Ga": dia(11, 3), "Gb": dia(11, 4)}


# La estimación vence el día de su autorización, en la hora de la app, más los días que congeló;
# el anticipo, en su fecha; lo por facturar no vence.


def test_la_estimacion_1_de_las_23_30_vence_el_4_nov_no_el_5_que_daria_el_dia_en_utc(c):
    assert _vencen(c, "Estimación 1") == {"Estimación 1": dia(11, 4)}


def test_la_estimacion_2_de_antes_de_pagos_vence_el_dia_en_que_se_autorizo(c):
    assert _vencen(c, "Estimación 2") == {"Estimación 2": dia(10, 1)}


def test_cada_anticipo_vence_en_su_fecha(c):
    assert _vencen(c, "A1", "A2") == {"A1": dia(9, 1), "A2": dia(11, 10)}


def test_lo_por_facturar_de_ca1_no_tiene_vencimiento_ni_programada(c):
    por_facturar = _el_dia(c)["Por facturar CA-1"]

    assert (por_facturar.vence, por_facturar.programada) == (None, None)
    assert por_facturar.saldo > 0  # control: sí está por pagar


def test_mientras_nadie_la_mueve_la_programada_de_cada_renglon_es_su_vencimiento(c):
    renglones = _el_dia(c)

    assert {n: r.programada for n, r in renglones.items()} == {
        n: r.vence for n, r in renglones.items()
    }
    # Control: los renglones con fecha son de los cuatro documentos.
    assert {"Fa", "Ga", "Estimación 1", "A1"} <= set(renglones)


# El color: vencido si vence antes de hoy; si no, lo da la programada.


def test_vencidos_fa_ga_la_estimacion_2_y_a1(c):
    assert _colores(c, "Fa", "Ga", "Estimación 2", "A1") == {
        "Fa": VENCIDO,
        "Ga": VENCIDO,
        "Estimación 2": VENCIDO,
        "A1": VENCIDO,
    }


def test_fb_que_vence_hoy_no_esta_vencida_sale_esta_semana(c):
    assert _colores(c, "Fb") == {"Fb": ESTA_SEMANA}


def test_gb_y_la_estimacion_1_salen_esta_semana(c):
    assert _colores(c, "Gb", "Estimación 1") == {"Gb": ESTA_SEMANA, "Estimación 1": ESTA_SEMANA}


def test_fc_y_a2_salen_la_proxima(c):
    assert _colores(c, "Fc", "A2") == {"Fc": LA_PROXIMA, "A2": LA_PROXIMA}


def test_fd_sale_despues(c):
    assert _colores(c, "Fd") == {"Fd": DESPUES}


def test_lo_por_facturar_de_ca1_sale_despues_y_nunca_vencido(c):
    assert _colores(c, "Por facturar CA-1") == {"Por facturar CA-1": DESPUES}
    # Aunque pase mucho tiempo: sin vencimiento no vence.
    assert _colores(c, "Por facturar CA-1", hoy=dia(12, 31)) == {"Por facturar CA-1": DESPUES}


def test_lo_a_favor_de_ca5_no_lleva_color(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)

    (ca5,) = lectura.a_favor
    assert (ca5.pedido, ca5.monto) == (c.ca5, 1160)
    assert getattr(ca5, "color", None) is None
    assert all(r.color is not None for r in lectura.renglones)  # control: los renglones sí


# Las semanas van de lunes a domingo.


def test_hoy_miercoles_4_nov_he_sale_esta_semana_hf_y_hg_la_proxima_y_hh_despues(c):
    assert _colores(c, "He", "Hf", "Hg", "Hh") == {
        "He": ESTA_SEMANA,
        "Hf": LA_PROXIMA,
        "Hg": LA_PROXIMA,
        "Hh": DESPUES,
    }


def test_hoy_jueves_5_nov_fb_la_estimacion_1_y_ga_salen_vencidos(c):
    assert _colores(c, "Fb", "Estimación 1", "Ga", hoy=dia(11, 5)) == {
        "Fb": VENCIDO,
        "Estimación 1": VENCIDO,
        "Ga": VENCIDO,
    }


def test_hoy_domingo_8_nov_he_sale_esta_semana_y_hf_la_proxima(c):
    assert _colores(c, "He", "Hf", hoy=dia(11, 8)) == {"He": ESTA_SEMANA, "Hf": LA_PROXIMA}


def test_en_cumbres_cuya_semana_empieza_en_jueves_k1_sale_esta_semana_y_k2_la_proxima(c):
    assert c.cumbres.inicio_de_semana == 3  # jueves
    assert _vencen(c, "K1", "K2") == {"K1": dia(11, 8), "K2": dia(11, 9)}
    assert _colores(c, "K1", "K2") == {"K1": ESTA_SEMANA, "K2": LA_PROXIMA}


def test_hoy_lunes_9_nov_he_sale_vencido_hf_esta_semana_y_hh_la_proxima(c):
    assert _colores(c, "He", "Hf", "Hh", hoy=dia(11, 9)) == {
        "He": VENCIDO,
        "Hf": ESTA_SEMANA,
        "Hh": LA_PROXIMA,
    }


# Hoy es el día en la hora de la app, no en UTC: sin día, la consulta lee el reloj.


def test_el_miercoles_4_nov_a_las_23_30_fb_sale_esta_semana_y_no_vencida(c, time_machine):
    a_las(time_machine, dia(11, 4), 23, 30)

    lectura = lo_por_pagar.de(c.contabilidad)

    assert lectura.dia == dia(11, 4)
    assert _por_nombre(c, lectura)["Fb"].color == ESTA_SEMANA


def test_el_domingo_8_nov_a_las_23_30_he_sigue_esta_semana_y_no_vencida(c, time_machine):
    a_las(time_machine, dia(11, 8), 23, 30)

    renglones = _por_nombre(c, lo_por_pagar.de(c.contabilidad))

    assert (renglones["He"].color, renglones["Hf"].color) == (ESTA_SEMANA, LA_PROXIMA)


# La lista se ordena por fecha programada, y lo que no tiene va al final.


def test_la_lista_va_por_fecha_programada_y_al_final_lo_por_facturar(c):
    lectura = lo_por_pagar.de(c.contabilidad, HOY)
    nombres = [c.nombre(r) for r in lectura.renglones]

    elegidos = {"Fa", "Fc", "A2", "Estimación 2", "Por facturar CA-1"}
    assert [n for n in nombres if n in elegidos] == [
        "Estimación 2",
        "Fa",
        "A2",
        "Fc",
        "Por facturar CA-1",
    ]


def test_toda_la_lista_va_por_fecha_programada_con_lo_que_no_tiene_al_final(c):
    renglones = lo_por_pagar.de(c.contabilidad, HOY).renglones
    programadas = [r.programada for r in renglones]

    con_fecha = [p for p in programadas if p is not None]
    assert programadas == [*sorted(con_fecha), None, None]
    assert len(con_fecha) == 16  # control: 12 facturas, 2 estimaciones y 2 anticipos


def test_en_un_empate_de_programada_los_contratos_van_por_obra_contrato_y_documento(c):
    """El 4 nov vence la estimación 1 del C-1 de Arboleda; ese día se ponen un anticipo del C-2
    de Arboleda, otro del C-1 de Cumbres y, vencida ese día, la estimación 2 del C-1 de
    Arboleda."""
    for obra, numero in ((c.cumbres, 1), (c.arboleda, 2)):
        AnticipoDelContrato.objects.create(
            contrato=c.otro_contrato(obra, numero), monto=D("1000"), fecha=dia(11, 4)
        )
    c.e2.vencimiento_puesto = dia(11, 4)
    c.e2.save(update_fields=["vencimiento_puesto"])

    renglones = lo_por_pagar.de(c.contabilidad, HOY).renglones

    assert [
        (r.obra.nombre, r.contrato.folio, r.tipo, getattr(r.estimacion, "numero", None))
        for r in renglones
        if r.contrato is not None and r.programada == dia(11, 4)
    ] == [
        ("Arboleda", "C-1", "estimacion", 1),
        ("Arboleda", "C-1", "estimacion", 2),
        ("Arboleda", "C-2", "anticipo", None),
        ("Cumbres", "C-1", "anticipo", None),
    ]
