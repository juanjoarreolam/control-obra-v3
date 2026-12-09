"""El reporte de pagos de Pagos (#49): de una semana (de lunes a domingo, la misma para todas las
obras) o una quincena (del 1 al 15, o del 16 al fin de mes), por empresa y obra, lo pagado en el
periodo, lo programado para él con su saldo al cierre y el pasivo al cierre, dividido en vencido y
por vencer, con lo retenido a contratistas aparte. Se recalcula con lo que la app sabe hoy. La
función recibe al usuario, el tipo de periodo y un día de él, con los filtros de lo por pagar.

Los datos están en `pagos.tests.casos_del_reporte`; el reporte se consulta el 20 nov.
"""

from collections import Counter
from decimal import Decimal as D

import pytest

from pagos import fechas, reporte
from pagos.filtro import SIN_EMPRESA
from pagos.reporte import QUINCENA, SEMANA
from pagos.tests.casos_del_reporte import Reporte, dia
from subcontratos.models import (
    AnticipoDelContrato,
    ContratoConContratista,
    DevolucionDeRetencion,
    RetencionDelContrato,
)
from subcontratos.tests.utiles import FONDO, VICIOS, autorizada_a_mano

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    return Reporte(archivos_en_memoria, time_machine)


def _pagado(c, lectura) -> list[tuple[str, D]]:
    """Lo pagado de cada grupo, en el orden del reporte."""
    return [(c.grupo(g), g.pagado) for g in lectura.grupos]


def _documentos(c, renglones) -> list[tuple[str, D]]:
    """Cada documento como lo nombran los casos, con su saldo al cierre."""
    return [(c.nombre(r), r.saldo) for r in renglones]


def _programado(c, lectura) -> dict[str, list[tuple[str, D]]]:
    """Lo programado de cada grupo, en su orden."""
    return {c.grupo(g): _documentos(c, g.de_lo_programado) for g in lectura.grupos}


def _iguales(renglones, esperados) -> bool:
    """Los mismos documentos, cada uno las mismas veces, sin importar el orden."""
    return Counter(renglones) == Counter(esperados)


def _del_grupo(c, lectura, nombre: str):
    (suyo,) = [g for g in lectura.grupos if c.grupo(g) == nombre]
    return suyo


def _todos(c, lectura) -> list[str]:
    """Los documentos de todo el pasivo al cierre, de todos los grupos."""
    return [c.nombre(r) for g in lectura.grupos for r in (*g.de_lo_vencido, *g.de_lo_por_vencer)]


# Lo pagado del periodo suma los pagos con fecha dentro de él, por empresa y obra.


def test_lo_pagado_de_la_semana_del_2_al_8_nov_deja_fuera_el_domingo_1_y_el_10(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 4))

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (dia(11, 2), dia(11, 8))
    # Arboleda-Robledo: $1,590.00 de CA-1, $2,000.00 del anticipo y $2,000.00 de la estimación 1.
    assert _pagado(c, lectura) == [
        ("Arboleda-Robledo", D("5590.00")),
        ("Arboleda-CIMA", D("0.00")),
        ("Cumbres-CIMA", D("500.00")),
    ]


def test_lo_pagado_de_la_semana_del_26_oct_al_1_nov_lleva_el_domingo_y_no_el_lunes_2(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(10, 26))

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (dia(10, 26), dia(11, 1))
    # Cumbres-CIMA: el pago del lunes 2 nov no entra, aunque la semana de la obra (de jueves a
    # miércoles) lo juntaría con el 29 oct.
    assert _pagado(c, lectura) == [
        ("Arboleda-Robledo", D("3000.00")),
        ("Arboleda-CIMA", D("0.00")),
        ("Cumbres-CIMA", D("0.00")),
    ]


def test_lo_pagado_de_la_quincena_del_1_al_15_nov_deja_fuera_el_pago_del_16(c):
    lectura = reporte.de(c.contabilidad, QUINCENA, dia(11, 15))

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (dia(11, 1), dia(11, 15))
    assert _pagado(c, lectura) == [
        ("Arboleda-Robledo", D("10590.00")),
        ("Arboleda-CIMA", D("0.00")),
        ("Cumbres-CIMA", D("500.00")),
    ]


def test_lo_pagado_de_la_quincena_del_16_al_30_nov_es_el_pago_de_160_a_ca3(c):
    lectura = reporte.de(c.contabilidad, QUINCENA, dia(11, 16))

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (dia(11, 16), dia(11, 30))
    assert _pagado(c, lectura) == [
        ("Arboleda-Robledo", D("160.00")),
        ("Arboleda-CIMA", D("0.00")),
        ("Cumbres-CIMA", D("0.00")),
    ]


# Lo programado junta los documentos con fecha programada en el periodo y saldo al cierre, con ese
# saldo.


def test_lo_programado_de_la_semana_del_2_al_8_nov_va_del_lunes_al_domingo_y_deja_fuera_a_f1(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 8))

    # G1, programada el domingo 8 nov, el último día; H1, el lunes 2 nov, el primero. F1,
    # programada el 4 nov, no sale: al domingo 8 ya está pagada.
    assert _programado(c, lectura) == {
        "Arboleda-Robledo": [("G1", D("2320.00"))],
        "Arboleda-CIMA": [("H1", D("1160.00"))],
        "Cumbres-CIMA": [],
    }
    assert [r.programada for r in lectura.de_lo_programado] == [dia(11, 8), dia(11, 2)]
    # Control: F1 sí está programada en la semana, el 4 nov, su vencimiento.
    assert fechas.programada(c.f1) == dia(11, 4)


def test_lo_programado_de_la_quincena_del_1_al_15_nov_suma_9_587_50_y_deja_fuera_a_a2(c):
    lectura = reporte.de(c.contabilidad, QUINCENA, dia(11, 1))

    assert _programado(c, lectura) == {
        "Arboleda-Robledo": [
            ("G1", D("2320.00")),
            ("Estimación 1", D("6120.00")),
            ("J1", D("1147.50")),
        ],
        "Arboleda-CIMA": [("H1", D("1160.00"))],
        "Cumbres-CIMA": [],
    }
    assert _del_grupo(c, lectura, "Arboleda-Robledo").programado == D("9587.50")
    # A2, programada el 16 nov, no sale; control: sí está en el pasivo al cierre.
    assert "A2" in _todos(c, lectura)


def test_lo_programado_de_la_semana_del_26_oct_al_1_nov_esta_vacio_aunque_g1_vencia_el_28(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(10, 28))

    assert _programado(c, lectura) == {
        "Arboleda-Robledo": [],
        "Arboleda-CIMA": [],
        "Cumbres-CIMA": [],
    }
    # Control: G1 sí está en el pasivo de esa semana, vencido; su programada es el 8 nov.
    assert ("G1", D("2320.00")) in _documentos(
        c, _del_grupo(c, lectura, "Arboleda-Robledo").de_lo_vencido
    )


# El pasivo al cierre se divide en vencido y por vencer contra el último día del periodo, con lo
# retenido aparte, por empresa y obra.


def _pasivo(c, lectura, nombre: str) -> dict:
    del_grupo = _del_grupo(c, lectura, nombre)
    return {
        "vencido": del_grupo.vencido,
        "por vencer": del_grupo.por_vencer,
        "retenido": del_grupo.retenido,
    }


def test_el_pasivo_al_8_nov_de_arboleda_robledo(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 2))
    del_grupo = _del_grupo(c, lectura, "Arboleda-Robledo")

    assert _pasivo(c, lectura, "Arboleda-Robledo") == {
        "vencido": D("6120.00"),
        "por vencer": D("13042.50"),
        "retenido": D("406.00"),
    }
    assert _iguales(
        _documentos(c, del_grupo.de_lo_vencido), [("G1", D("2320.00")), ("A1", D("3800.00"))]
    )
    assert _iguales(
        _documentos(c, del_grupo.de_lo_por_vencer),
        [
            ("F2", D("3442.50")),
            ("Por facturar CA-1", D("3480.00")),
            ("Estimación 1", D("6120.00")),
        ],
    )


def test_el_pasivo_al_8_nov_de_cima_en_las_dos_obras(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 2))

    assert _pasivo(c, lectura, "Arboleda-CIMA") == {
        "vencido": D("1160.00"),
        "por vencer": D("0.00"),
        "retenido": D("0.00"),
    }
    assert _documentos(c, _del_grupo(c, lectura, "Arboleda-CIMA").de_lo_vencido) == [
        ("H1", D("1160.00"))
    ]
    assert _pasivo(c, lectura, "Cumbres-CIMA") == {
        "vencido": D("0.00"),
        "por vencer": D("1820.00"),
        "retenido": D("0.00"),
    }
    assert _documentos(c, _del_grupo(c, lectura, "Cumbres-CIMA").de_lo_por_vencer) == [
        ("Por facturar CI-1", D("1820.00"))
    ]


def test_el_pasivo_al_15_nov_lleva_vencida_la_estimacion_1_y_por_vencer_j1_que_vence_ese_dia(c):
    lectura = reporte.de(c.contabilidad, QUINCENA, dia(11, 15))
    del_grupo = _del_grupo(c, lectura, "Arboleda-Robledo")

    assert _pasivo(c, lectura, "Arboleda-Robledo") == {
        "vencido": D("12240.00"),
        "por vencer": D("7230.00"),
        "retenido": D("406.00"),
    }
    # La estimación 1 venció el 14 nov.
    assert _iguales(
        _documentos(c, del_grupo.de_lo_vencido),
        [("G1", D("2320.00")), ("A1", D("3800.00")), ("Estimación 1", D("6120.00"))],
    )
    # J1 vence el 15 nov, el día del cierre.
    assert _iguales(
        _documentos(c, del_grupo.de_lo_por_vencer),
        [
            ("F2", D("1442.50")),
            ("Por facturar CA-1", D("3480.00")),
            ("J1", D("1147.50")),
            ("A2", D("1160.00")),
        ],
    )
    assert _pasivo(c, lectura, "Arboleda-CIMA")["vencido"] == D("1160.00")
    assert _pasivo(c, lectura, "Cumbres-CIMA")["por vencer"] == D("1820.00")


# El pasivo de un periodo pasado se recalcula con lo que la app sabe hoy: cada documento entra por
# su fecha, y cuentan los pagos hasta el cierre.


def test_al_1_nov_f1_lleva_solo_el_primer_pago_y_aun_no_existen_f2_ni_el_pago_de_la_estimacion(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(10, 26))
    del_grupo = _del_grupo(c, lectura, "Arboleda-Robledo")

    assert _iguales(
        _documentos(c, del_grupo.de_lo_por_vencer),
        [
            ("F1", D("1590.00")),
            ("Por facturar CA-1", D("6960.00")),
            ("Estimación 1", D("8120.00")),
        ],
    )
    # El pago del anticipo del 3 nov aún no.
    assert _iguales(
        _documentos(c, del_grupo.de_lo_vencido), [("G1", D("2320.00")), ("A1", D("5800.00"))]
    )
    assert (del_grupo.vencido, del_grupo.por_vencer) == (D("8120.00"), D("16670.00"))


def test_al_1_nov_arboleda_cima_lleva_lo_por_facturar_de_ci2_porque_h1_aun_no_existia(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(10, 26))

    assert _documentos(c, _del_grupo(c, lectura, "Arboleda-CIMA").de_lo_por_vencer) == [
        ("Por facturar CI-2", D("1160.00"))
    ]
    # Control: al 8 nov, ya con H1, lo por facturar de CI-2 se fue.
    al_8 = reporte.de(c.contabilidad, SEMANA, dia(11, 2))
    assert "Por facturar CI-2" not in _todos(c, al_8)
    assert "H1" in _todos(c, al_8)


def test_ca3_emitido_el_10_nov_no_entra_a_la_semana_del_2_al_8_y_si_a_la_quincena(c):
    semana = reporte.de(c.contabilidad, SEMANA, dia(11, 2))
    quincena = reporte.de(c.contabilidad, QUINCENA, dia(11, 1))

    def de_ca3(lectura):
        return [
            c.nombre(r)
            for g in lectura.grupos
            for r in (*g.de_lo_vencido, *g.de_lo_por_vencer)
            if r.pedido == c.ca3
        ]

    assert de_ca3(semana) == []
    assert de_ca3(quincena) == ["J1"]


def test_a2_que_entro_por_el_cambio_del_10_nov_no_entra_a_la_semana_del_2_al_8_y_si_a_la_quincena(
    c,
):
    assert c.a2.cambio is not None
    assert c.a2.cambio.resuelto_en.date() == dia(11, 10)

    assert "A2" not in _todos(c, reporte.de(c.contabilidad, SEMANA, dia(11, 2)))
    quincena = reporte.de(c.contabilidad, QUINCENA, dia(11, 1))
    assert ("A2", D("1160.00")) in _documentos(
        c, _del_grupo(c, quincena, "Arboleda-Robledo").de_lo_por_vencer
    )


def test_j1_de_las_23_30_del_15_nov_entra_a_la_quincena_con_1_147_50_y_no_lo_por_facturar(c):
    lectura = reporte.de(c.contabilidad, QUINCENA, dia(11, 15))
    todos = [
        (c.nombre(r), r.saldo)
        for g in lectura.grupos
        for r in (*g.de_lo_vencido, *g.de_lo_por_vencer)
    ]

    assert ("J1", D("1147.50")) in todos
    # Leída en UTC, J1 sería del 16 nov y la quincena llevaría $1,160.00 por facturar de CA-3.
    assert "Por facturar CA-3" not in [nombre for nombre, _ in todos]


def test_al_25_oct_la_estimacion_1_y_su_retencion_aun_no_entran(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(10, 19))

    assert _del_grupo(c, lectura, "Arboleda-Robledo").retenido == D("0.00")
    assert "Estimación 1" not in _todos(c, lectura)
    # Control: el C-1 ya estaba autorizado, con A1; y a la semana siguiente, ya con la
    # estimación 1, retenido $406.00.
    assert "A1" in _todos(c, lectura)
    siguiente = reporte.de(c.contabilidad, SEMANA, dia(10, 26))
    assert _del_grupo(c, siguiente, "Arboleda-Robledo").retenido == D("406.00")


def test_los_pagos_del_domingo_8_nov_a_la_estimacion_1_y_al_anticipo_cuentan_al_cierre_del_8(c):
    c.pagar_al_contrato("1000.00", dia(11, 8), estimacion=c.e1)
    c.pagar_al_contrato("800.00", dia(11, 8))
    # Los del lunes 9 no cuentan hasta el cierre siguiente.
    c.pagar_al_contrato("500.00", dia(11, 9), estimacion=c.e1)
    c.pagar_al_contrato("300.00", dia(11, 9))

    al_8 = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 2)), "Arboleda-Robledo")
    al_15 = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 9)), "Arboleda-Robledo")

    def del_c1(del_grupo) -> dict:
        del_pasivo = (*del_grupo.de_lo_vencido, *del_grupo.de_lo_por_vencer)
        return {c.nombre(r): r.saldo for r in del_pasivo if r.contrato == c.c1}

    # La estimación 1: $8,120.00 menos $2,000.00 del 5 nov y $1,000.00 del 8. A1: $5,800.00 menos
    # $2,000.00 del 3 nov y $800.00 del 8.
    assert del_c1(al_8) == {"Estimación 1": D("5120.00"), "A1": D("3000.00")}
    assert del_c1(al_15) == {
        "Estimación 1": D("4620.00"),
        "A1": D("2700.00"),
        "A2": D("1160.00"),
    }


# El anticipo del alta entra por la autorización de su contrato, y lo retenido a la fecha de alta,
# también.


def test_el_anticipo_del_alta_de_un_contrato_autorizado_el_9_nov_no_entra_al_cierre_del_8(c):
    c2 = c.otro_contrato(c.arboleda, dia(11, 9))
    AnticipoDelContrato.objects.create(contrato=c2, monto=D("2000"), fecha=dia(11, 1))

    al_8 = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 2)), "Arboleda-Robledo")
    al_15 = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 9)), "Arboleda-Robledo")

    def del_c2(del_grupo) -> list[tuple]:
        del_pasivo = (*del_grupo.de_lo_vencido, *del_grupo.de_lo_por_vencer)
        return [(r.anticipo.fecha, r.saldo) for r in del_pasivo if r.contrato == c2]

    # Su anticipo es del 1 nov, antes del cierre del 8, pero el contrato aún no estaba autorizado.
    assert del_c2(al_8) == []
    assert del_c2(al_15) == [(dia(11, 1), D("2320.00"))]
    # Control: al 8 sí está A1, del C-1, autorizado el 20 oct.
    assert ("A1", D("3800.00")) in _documentos(c, al_8.de_lo_vencido)


def test_lo_retenido_al_alta_de_un_contrato_autorizado_el_9_nov_no_entra_al_cierre_del_8(c):
    """El de Cumbres con Robledo no tiene pagos, anticipos ni estimaciones: su grupo solo lleva lo
    retenido a su fecha de alta."""
    c.otro_contrato(c.cumbres, dia(11, 9), retenido_al_alta="1500")

    al_8 = reporte.de(c.contabilidad, SEMANA, dia(11, 2))
    al_15 = reporte.de(c.contabilidad, SEMANA, dia(11, 9))

    assert "Cumbres-Robledo" not in [c.grupo(g) for g in al_8.grupos]
    assert al_8.retenido == D("406.00")  # control: el de la estimación 1 del C-1 de Arboleda
    solo_retenido = _del_grupo(c, al_15, "Cumbres-Robledo")
    assert (
        solo_retenido.pagado,
        solo_retenido.vencido,
        solo_retenido.por_vencer,
        solo_retenido.retenido,
    ) == (D("0.00"), D("0.00"), D("0.00"), D("1500.00"))
    assert al_15.retenido == D("1906.00")


def test_lo_devuelto_de_mas_de_otro_contrato_no_resta_de_lo_retenido_del_grupo(c):
    """Otro contrato de Arboleda con Robledo, de Eléctricos Sur como el C-1 y autorizado el 20
    oct, con «Fondo de garantía» sin nada retenido y una estimación autorizada hoy que devuelve
    $300.00 de él, directo en la base: la app no deja devolver más de lo retenido, pero así deja
    la migración `0012` a un contrato que liberó retención. Lleva además «Vicios ocultos» con
    $200.00 retenidos a la fecha de alta: al contrato le quedan $200.00 por devolver. Otro, de
    Cumbres con Robledo, lleva $1,500.00 de Fondo: lo retenido del grupo no es el del reporte."""
    c.otro_contrato(c.cumbres, dia(10, 20), retenido_al_alta="1500")
    antes = reporte.de(c.contabilidad, SEMANA, dia(11, 16))
    assert (_del_grupo(c, antes, "Arboleda-Robledo").retenido, antes.retenido) == (
        D("406.00"),
        D("1906.00"),
    )
    de_mas = c.otro_contrato(c.arboleda, dia(10, 20), retenido_al_alta="0")
    RetencionDelContrato.objects.create(
        contrato=de_mas, nombre=VICIOS, porcentaje=D("2"), retenido_al_alta=D("200")
    )
    DevolucionDeRetencion.objects.create(
        estimacion=autorizada_a_mano(de_mas, c.control, 1, "300"),
        retencion=de_mas.retenciones.get(nombre=FONDO),
        monto=D("300"),
    )

    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 16))

    # Al grupo entran los $200.00 de Vicios ocultos y no salen los $300.00 de Fondo: restándolos
    # daría $306.00 (y el reporte, $1,806.00); con lo retenido menos lo devuelto del contrato sin
    # bajar de cero, un piso que no es el de cada retención, $406.00 (y $1,906.00).
    assert (_del_grupo(c, lectura, "Arboleda-Robledo").retenido, lectura.retenido) == (
        D("606.00"),
        D("2106.00"),
    )
    # Control: la estimación que devuelve sí entra al reporte, en el pasivo del grupo.
    del_grupo = _del_grupo(c, lectura, "Arboleda-Robledo")
    assert de_mas in [r.contrato for r in (*del_grupo.de_lo_vencido, *del_grupo.de_lo_por_vencer)]


def test_un_pago_de_hoy_con_fecha_7_nov_cambia_la_semana_del_2_al_8_nov(c):
    antes = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 2)), "Arboleda-Robledo")
    assert antes.pagado == D("5590.00")

    c.pagar(c.ca2, "1000.00", dia(11, 7))

    despues = _del_grupo(c, reporte.de(c.contabilidad, SEMANA, dia(11, 2)), "Arboleda-Robledo")
    assert despues.pagado == D("6590.00")
    assert _documentos(c, despues.de_lo_programado) == [("G1", D("1320.00"))]
    assert ("G1", D("1320.00")) in _documentos(c, despues.de_lo_vencido)
    assert despues.vencido == D("5120.00")  # G1 $1,320.00 y A1 $3,800.00


# Los filtros y el acceso son los de lo por pagar.


def test_con_la_empresa_cima_la_semana_del_2_al_8_nov_no_trae_nada_de_robledo(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 2), empresa=c.cima)

    assert [
        (c.grupo(g), g.pagado, g.programado, g.vencido, g.por_vencer) for g in lectura.grupos
    ] == [
        ("Arboleda-CIMA", D("0.00"), D("1160.00"), D("1160.00"), D("0.00")),
        ("Cumbres-CIMA", D("500.00"), D("0.00"), D("0.00"), D("1820.00")),
    ]


def test_con_la_obra_cumbres_sale_solo_cumbres_cima(c):
    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 2), obra=c.cumbres)

    assert _pagado(c, lectura) == [("Cumbres-CIMA", D("500.00"))]


def test_quien_ve_costos_solo_en_arboleda_no_lleva_cumbres(c):
    lectura = reporte.de(c.repartido, SEMANA, dia(11, 2))

    assert "Cumbres" not in {g.obra.nombre for g in lectura.grupos}
    # Control: sí lleva Arboleda-Robledo, con $5,590.00 pagados en la semana.
    assert ("Arboleda-Robledo", D("5590.00")) in _pagado(c, lectura)
    # Y pedir Cumbres no trae nada.
    assert reporte.de(c.repartido, SEMANA, dia(11, 2), obra=c.cumbres).grupos == []


def test_un_contrato_sin_empresa_sale_en_sin_empresa_al_final_de_su_obra(c):
    ContratoConContratista.objects.filter(pk=c.c1.pk).update(empresa=None)

    lectura = reporte.de(c.contabilidad, SEMANA, dia(11, 2))

    assert [c.grupo(g) for g in lectura.grupos] == [
        "Arboleda-Robledo",
        "Arboleda-CIMA",
        "Arboleda-Sin empresa",
        "Cumbres-CIMA",
    ]
    sin_empresa = _del_grupo(c, lectura, "Arboleda-Sin empresa")
    # Los $2,000.00 del anticipo y los de la estimación 1; A1 vencido, la estimación por vencer.
    assert (sin_empresa.pagado, sin_empresa.vencido, sin_empresa.por_vencer) == (
        D("4000.00"),
        D("3800.00"),
        D("6120.00"),
    )
    assert sin_empresa.retenido == D("406.00")
    # Con «Sin empresa» elegida, solo ese grupo.
    solo = reporte.de(c.contabilidad, SEMANA, dia(11, 2), empresa=SIN_EMPRESA)
    assert [c.grupo(g) for g in solo.grupos] == ["Arboleda-Sin empresa"]
    # Control: Robledo se queda con sus pedidos.
    assert _del_grupo(c, lectura, "Arboleda-Robledo").pagado == D("1590.00")
