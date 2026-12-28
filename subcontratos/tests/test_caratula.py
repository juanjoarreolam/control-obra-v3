"""La carátula de la estimación de subcontrato (#227, ADR 0012): importe, amortización del
anticipo, IVA, retención, deducciones y líquido, derivados del contrato y de sus tres saldos a la
fecha de alta, con sobrescrituras con motivo."""

import datetime
from decimal import Decimal as D

import pytest
from django.template import Context, Template

from avance.tests.utiles import el_maistro
from subcontratos import caratula, contratos, estimaciones
from subcontratos.models import RetencionDelContrato
from subcontratos.tests.utiles import (
    FONDO,
    HERRERIA,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    contrato,
    del_c2,
    del_caso_base,
    en_lotes,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _de_100_000(obra, control, direccion, muros, *, anticipo=D("30000"), **datos):
    """Un contrato de 100 000: «Muro PB» a 40 000 y «Muro N1» a 60 000 en el edificio 1, con IVA
    de 16 % y retención de 5 % salvo que `datos` diga otra cosa, autorizado."""
    elegido = contrato(obra, control, **datos)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("60000"), 1)
    if anticipo:
        contratos.editar(
            elegido.creado_por, elegido, contratos.Anticipo(anticipo, datetime.date(2026, 10, 5))
        )
    return autorizado(elegido, control, direccion)


def _a(archivos_en_memoria, obra, residente, muros, paso):
    """«Muro PB» del edificio 1 al paso, con foto: cada 25 % son 10 000 del contrato."""
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        obra,
        en_lotes(muros["Muro PB"], 1),
        paso,
        maistro=el_maistro(obra),
    )


def test_los_calculos_puros():
    assert caratula.amortizar(D("10000"), D("30000"), D("100000"), saldo=D("30000")) == D("3000")
    assert caratula.amortizar(D("10000"), D("30000"), D("100000"), saldo=D("500")) == D("500")
    assert caratula.retener(D("10000"), D("5")) == D("500")
    assert caratula.iva(D("7000"), D("16")) == D("1120")


def test_con_anticipo_retencion_e_iva(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(obra, control, direccion, muros)
    _a(archivos_en_memoria, obra, residente, muros, 25)

    fila = estimaciones.borrador(elegido).caratula.actual
    assert fila.importe == D("10000.00")
    assert fila.amortizacion.aplicada == D("3000.00")
    assert fila.subtotal == D("7000.00")
    assert fila.iva == D("1120.00")
    assert fila.retenido == D("500.00")
    assert fila.liquido == D("7620.00")

    enviada = estimaciones.enviar(control, elegido)
    assert (enviada.importe, enviada.amortizacion_calculada, enviada.iva) == (
        D("10000.00"),
        D("3000.00"),
        D("1120.00"),
    )
    congelada = estimaciones.de(enviada).caratula.actual
    assert [(r.retencion.nombre, r.calculada) for r in congelada.retenciones] == [
        ("Retención", D("500.00"))
    ]
    assert enviada.liquido == D("7620.00")


def test_sin_iva_anticipo_ni_retencion_el_liquido_es_el_importe(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(
        obra, control, direccion, muros, anticipo=None, iva=D("0"), retencion=D("0")
    )
    _a(archivos_en_memoria, obra, residente, muros, 25)

    fila = estimaciones.borrador(elegido).caratula.actual
    assert (fila.amortizacion.aplicada, fila.iva, fila.retenido) == (0, 0, 0)
    assert fila.liquido == fila.importe == D("10000.00")


def test_los_saldos_arrancan_en_los_de_la_fecha_de_alta(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    # De 100 000: los 40 000 que ya traía estimados, más lo que sigue en su alcance.
    elegido = contrato(
        obra,
        control,
        ya_estimado=D("40000"),
        anticipo_por_amortizar=D("12000"),
        retencion_acumulada=D("2000"),
    )
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("20000"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)

    antes = estimaciones.borrador(elegido).caratula
    assert antes.monto == D("100000")
    assert antes.alta.ya_estimado == D("40000")
    assert antes.alta.por_ejercer == D("60000")
    assert antes.alta.por_amortizar == D("12000")
    assert antes.alta.retenido == D("2000")

    _a(archivos_en_memoria, obra, residente, muros, 25)
    primera = estimaciones.borrador(elegido).caratula
    assert primera.actual.amortizacion.aplicada == D("3000.00")
    assert primera.importe_acumulado == D("50000.00")
    assert primera.saldo_por_ejercer == D("50000.00")
    assert primera.saldo_por_amortizar == D("9000.00")
    assert primera.retenido == D("2500.00")


def test_un_contrato_que_ya_iba_amortiza_su_saldo_a_la_fecha_de_alta_y_los_anticipos_nuevos(
    obra, control, residente, direccion, muros, time_machine
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(
        obra,
        control,
        direccion,
        muros,
        ya_estimado=D("50000"),
        anticipo_por_amortizar=D("12000"),
    )
    # El anticipo del 5 ya iba en el saldo a la fecha de alta: no se suma otra vez.
    assert caratula.por_amortizar_inicial(elegido) == D("12000")
    contratos.autorizar_cambio(
        direccion,
        contratos.proponer_cambio(
            control, elegido, "Otro anticipo", contratos.Anticipo(D("5000"), _el(7))
        ),
    )
    assert caratula.por_amortizar_inicial(elegido) == D("17000")


def _el(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


def test_la_amortizacion_no_pasa_del_saldo_por_amortizar(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(obra, control, direccion, muros, anticipo_por_amortizar=D("2000"))
    _a(archivos_en_memoria, obra, residente, muros, 25)

    # Le tocarían 3,000: el 30 % de los 10,000 que cobra.
    assert estimaciones.borrador(elegido).caratula.actual.amortizacion.aplicada == D("2000.00")


def test_los_saldos_se_acumulan_con_las_autorizadas(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(obra, control, direccion, muros)
    _a(archivos_en_memoria, obra, residente, muros, 25)
    primera = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, primera)

    _hoy(time_machine, 8)
    _a(archivos_en_memoria, obra, residente, muros, 50)
    segunda = estimaciones.borrador(elegido).caratula
    assert [f.estimacion.numero for f in segunda.filas] == [1, 2]
    assert segunda.importe_acumulado == D("20000.00")
    assert segunda.saldo_por_amortizar == D("24000.00")
    assert segunda.retenido == D("1000.00")
    assert segunda.liquido_acumulado == D("15240.00")


def test_las_sobrescrituras_mandan_y_la_devolucion_suma_al_liquido(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = _de_100_000(
        obra,
        control,
        direccion,
        muros,
        anticipo_por_amortizar=D("30000"),
        retencion_acumulada=D("2000"),
    )
    _a(archivos_en_memoria, obra, residente, muros, 25)
    estimaciones.sobrescribir_amortizacion(
        elegido.creado_por, elegido, monto=D("1000"), motivo="Acuerdo de obra"
    )
    suya = elegido.retenciones.get()
    estimaciones.sobrescribir_retencion(
        elegido.creado_por, elegido, suya, monto=D("0"), motivo="Se libera el fondo"
    )
    estimaciones.agregar_devolucion(elegido.creado_por, elegido, suya, monto=D("2000"))
    estimaciones.agregar_deduccion(elegido.creado_por, elegido, texto="Préstamo", monto=D("440"))

    fila = estimaciones.borrador(elegido).caratula.actual
    assert (fila.amortizacion.calculada, fila.amortizacion.aplicada) == (D("3000.00"), D("1000"))
    assert fila.amortizacion.motivo == "Acuerdo de obra"
    assert fila.subtotal == D("9000.00")
    assert fila.iva == D("1440.00")
    (retencion,) = fila.retenciones
    assert (retencion.calculada, retencion.aplicada) == (D("500.00"), D("0"))
    assert fila.devuelto == D("2000.00")
    assert fila.deducciones == D("440")
    assert fila.liquido == D("12000.00")
    (saldo,) = estimaciones.borrador(elegido).caratula.por_retencion
    assert (saldo.retenido, saldo.devuelto, saldo.por_devolver) == (
        D("2000.00"),
        D("2000.00"),
        D("0.00"),
    )

    estimaciones.sobrescribir_amortizacion(elegido.creado_por, elegido, monto=None, motivo="")
    assert estimaciones.borrador(elegido).caratula.actual.amortizacion.aplicada == D("3000.00")


# La carátula no cambia con la spec #805: elige con la regla de Pagos (`ANTICIPOS_QUE_CUENTAN`) los
# mismos anticipos que antes. El C-1 es nuevo; el C-2 ya iba (`el_c1` y `el_c2` de `conftest`).


def test_el_c2_arranca_en_su_saldo_y_el_c1_en_todo_su_anticipo(el_c1, el_c2):
    assert caratula.por_amortizar_inicial(el_c2) == D("12000")
    assert caratula.por_amortizar_inicial(el_c1) == D("30000")


@pytest.mark.parametrize(("dia", "inicial"), [(7, D("17000")), (6, D("12000"))])
def test_un_anticipo_por_cambio_cuenta_si_es_posterior_al_dia_del_alta(
    control, direccion, el_c2, dia, inicial
):
    anticipo_por_cambio(el_c2, control, direccion, 5000, dia)

    assert caratula.por_amortizar_inicial(el_c2) == inicial


def test_con_solo_el_saldo_del_anticipo_por_amortizar_arranca_en_el(
    obra, control, direccion, muros, el_c1
):
    elegido = del_caso_base(
        obra, control, direccion, muros, HERRERIA, 3, anticipo_por_amortizar=D("30000")
    )

    assert caratula.por_amortizar_inicial(elegido) == D("30000")
    assert caratula.por_amortizar_inicial(el_c1) == D("30000")


@pytest.mark.parametrize(("dia", "inicial"), [(7, D("17000")), (6, D("12000"))])
def test_el_dia_del_alta_de_la_caratula_es_el_de_la_app(
    obra, control, direccion, muros, time_machine, dia, inicial
):
    # El 6 oct a las 23:30 en la app son las 05:30 del 7 en UTC.
    time_machine.move_to(datetime.datetime(2026, 10, 7, 5, 30, tzinfo=datetime.UTC), tick=False)
    elegido = del_c2(obra, control, direccion, muros, anticipos=((30000, 5), (5000, dia)))

    assert caratula.por_amortizar_inicial(elegido) == inicial


# Lo por devolver de una retención nunca es menos de cero, y el saldo dice si se le devolvió de más.


@pytest.mark.parametrize(
    ("retenido", "devuelto", "por_devolver", "de_mas"),
    [
        ("487.65", "1250.40", "0.00", True),
        ("3617.28", "1000.00", "2617.28", False),
        ("2000.00", "2000.00", "0.00", False),
        ("0.00", "0.01", "0.00", True),
        ("0.00", "0.00", "0.00", False),
    ],
    ids=["devuelto-de-mas", "con-saldo", "justo-en-cero", "un-centavo-de-mas", "sin-nada"],
)
def test_lo_por_devolver_no_baja_de_cero_y_el_saldo_dice_si_se_devolvio_de_mas(
    retenido, devuelto, por_devolver, de_mas
):
    saldo = caratula.SaldoDeRetencion(RetencionDelContrato(nombre=FONDO), D(retenido), D(devuelto))

    assert (saldo.por_devolver, saldo.devuelto_de_mas) == (D(por_devolver), de_mas)


def test_la_nota_de_lo_devuelto_de_mas_dice_que_se_le_devolvio_mas_de_lo_retenido():
    """El texto exacto, escrito una vez: las pruebas de cada pantalla lo leen de su fuente."""
    plantilla = Template("{% load del_subcontrato %}{% nota_de_lo_devuelto_de_mas %}")

    assert plantilla.render(Context()) == "Se le devolvió más de lo retenido."
    assert caratula.SE_LE_DEVOLVIO_DE_MAS == "Se le devolvió más de lo retenido."
