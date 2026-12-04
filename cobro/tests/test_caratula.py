"""La carátula de la estimación al cliente (#204; ADR 0012): importe, amortización de cada
adelanto (su % del monto vigente sobre el importe, hasta agotar su saldo), retención, sus
sobrescrituras con motivo, liberaciones, deducciones, penalizaciones y líquido a pagar."""

import datetime
from decimal import Decimal as D

import pytest

from cobro import borradores, caratula, catalogo, contratos, emision
from cobro.models import EstimacionAlCliente, TipoDeRenglon
from cobro.tests.utiles import contrato, emitir
from obras.tests.utiles import asignar, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def del_valle(obra, control):
    elegido = contrato(obra, quien=control, monto_original=D("1000000"), retencion=D("5"))
    contratos.agregar_anticipo(
        elegido, numero="A-1", fecha=datetime.date(2026, 10, 1), monto=D("300000")
    )
    return elegido


@pytest.fixture
def obra_civil(control, del_valle):
    """Un concepto a mano de P.A. 1: el volumen es el importe."""
    return catalogo.agregar(
        control,
        del_valle,
        clave="9.1",
        grupo="9 Urbanización",
        descripcion="Obra civil",
        unidad="LOTE",
        cantidad=D("100000000"),
        precio_alzado=D("1"),
    )


def estimacion(control, del_valle, concepto, importe):
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, concepto, volumen=importe, renglones=[("Calle Pino", importe)])
    return borrador


def test_calculos_puros():
    assert caratula.amortizar(D("100000"), D("300000"), D("1000000"), saldo=D("300000")) == D(
        "30000.00"
    )
    assert caratula.amortizar(D("100000"), D("300000"), D("1000000"), saldo=D("10000")) == D(
        "10000.00"
    )
    assert caratula.amortizar(D("100"), D("1"), D("3"), saldo=D("50")) == D("33.33")
    assert caratula.retener(D("100000"), D("5")) == D("5000.00")


def test_importe_de_100_mil_amortiza_30_mil_retiene_5_mil_y_paga_65_mil(
    control, del_valle, obra_civil
):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))

    fila = caratula.de(borrador).actual

    assert fila.importe == D("100000.00")
    assert fila.amortizacion_de_anticipos == D("30000.00")
    assert fila.retencion.aplicada == D("5000.00")
    assert fila.liquido == D("65000.00")


def test_con_saldo_por_amortizar_de_10_mil_amortiza_10_mil(control, del_valle, obra_civil):
    # 290 000 es el 30 % de 966 666.67: la primera deja 10 000 por amortizar.
    emitir(estimacion(control, del_valle, obra_civil, D("966666.67")))
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))

    hoja = caratula.de(borrador)

    assert [f.amortizacion_de_anticipos for f in hoja.filas] == [D("290000.00"), D("10000.00")]
    assert hoja.saldo_por_amortizar == D("0.00")
    assert hoja.actual.liquido == D("100000") - D("10000") - D("5000")


def test_el_monto_vigente_suma_los_convenios(control, del_valle, obra_civil):
    contratos.agregar_convenio(
        control,
        del_valle,
        numero="CM-1",
        fecha=datetime.date(2026, 11, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 9, 30),
        monto=D("500000"),
        tipos=["monto"],
        descripcion="Más viviendas",
    )
    borrador = estimacion(control, del_valle, obra_civil, D("150000"))

    # 300 000 / 1 500 000 = 20 %.
    assert caratula.de(borrador).actual.amortizacion_de_anticipos == D("30000.00")


def test_cada_anticipo_y_el_apoyo_amortizan_su_parte_hasta_agotar_su_saldo(
    control, del_valle, obra_civil
):
    contratos.agregar_anticipo(
        del_valle, numero="A-2", fecha=datetime.date(2026, 11, 1), monto=D("100000")
    )
    contratos.cambiar(
        del_valle,
        numero=del_valle.numero,
        empresa=del_valle.empresa,
        inicio=del_valle.inicio,
        fin=del_valle.fin,
        monto_original=del_valle.monto_original,
        viviendas=del_valle.viviendas,
        retencion=del_valle.retencion,
        apoyo_complementario=D("50000"),
        fecha_del_apoyo=datetime.date(2026, 10, 5),
    )
    emitir(estimacion(control, del_valle, obra_civil, D("900000")))
    borrador = estimacion(control, del_valle, obra_civil, D("200000"))

    hoja = caratula.de(borrador)

    # A-1: 270 000 y luego 30 000 (su saldo); A-2: 90 000 y luego 10 000; apoyo: 45 000 y 5 000.
    primera, segunda = hoja.filas
    assert [a.aplicada for a in primera.amortizaciones] == [
        D("270000.00"),
        D("90000.00"),
        D("45000.00"),
    ]
    assert [a.aplicada for a in segunda.amortizaciones] == [
        D("30000.00"),
        D("10000.00"),
        D("5000.00"),
    ]
    assert (segunda.amortizacion_de_anticipos, segunda.amortizacion_del_apoyo) == (
        D("40000.00"),
        D("5000.00"),
    )
    assert (hoja.saldo_por_amortizar, hoja.saldo_del_apoyo) == (D("0.00"), D("0.00"))


def test_sobrescribir_la_amortizacion_sin_motivo_se_rechaza(control, del_valle, obra_civil):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))
    anticipo = del_valle.anticipos.get()

    with pytest.raises(borradores.EstimacionRechazada, match="motivo"):
        borradores.sobrescribir_amortizacion(borrador, anticipo, monto=D("20000"), motivo=" ")


def test_la_amortizacion_sobrescrita_manda_y_conserva_la_calculada(control, del_valle, obra_civil):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))
    anticipo = del_valle.anticipos.get()

    borradores.sobrescribir_amortizacion(
        borrador, anticipo, monto=D("20000"), motivo="Acuerdo con el cliente"
    )

    fila = caratula.de(borrador).actual
    (amortizacion,) = fila.amortizaciones
    assert (amortizacion.calculada, amortizacion.sobrescrita, amortizacion.motivo) == (
        D("30000.00"),
        D("20000.00"),
        "Acuerdo con el cliente",
    )
    assert fila.amortizacion_de_anticipos == D("20000.00")
    assert fila.liquido == D("75000.00")


def test_la_retencion_sobrescrita_manda_y_conserva_la_calculada(control, del_valle, obra_civil):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))

    with pytest.raises(borradores.EstimacionRechazada, match="motivo"):
        borradores.sobrescribir_retencion(borrador, monto=D("0"), motivo="")
    borradores.sobrescribir_retencion(borrador, monto=D("0"), motivo="No aplica esta quincena")

    borrador.refresh_from_db()
    fila = caratula.de(borrador).actual
    retencion = fila.retencion
    assert (retencion.calculada, retencion.sobrescrita, retencion.aplicada) == (
        D("5000.00"),
        D("0.00"),
        D("0.00"),
    )
    # Manda también en lo que se descuenta: 100 000 - 30 000 de amortización - 0 de retención.
    assert fila.retenciones == D("0.00")
    assert fila.liquido == D("70000.00")


def test_la_amortizacion_sobrescrita_de_una_emitida_cuenta_en_el_saldo(
    control, del_valle, obra_civil
):
    primera = estimacion(control, del_valle, obra_civil, D("100000"))
    borradores.sobrescribir_amortizacion(
        primera, del_valle.anticipos.get(), monto=D("295000"), motivo="Adelanto de amortización"
    )
    emitir(primera)

    borrador = estimacion(control, del_valle, obra_civil, D("100000"))

    assert caratula.de(borrador).actual.amortizacion_de_anticipos == D("5000.00")


def test_una_liberacion_es_retencion_negativa_y_una_deduccion_resta_del_liquido(
    control, del_valle, obra_civil
):
    emitir(estimacion(control, del_valle, obra_civil, D("100000")))
    emitir(estimacion(control, del_valle, obra_civil, D("100000")))
    tercera = estimacion(control, del_valle, obra_civil, D("100000"))

    borradores.agregar_renglon(
        tercera, TipoDeRenglon.LIBERACION, texto="Libera la retención de la 1", monto=D("2000")
    )
    borradores.agregar_renglon(tercera, TipoDeRenglon.DEDUCCION, texto="Agua", monto=D("500"))
    with pytest.raises(borradores.EstimacionRechazada, match="nota"):
        borradores.agregar_renglon(tercera, TipoDeRenglon.PENALIZACION, texto="", monto=D("1"))

    fila = caratula.de(tercera).actual
    assert tercera.numero == 3
    assert [(r.texto, r.monto) for r in fila.liberaciones] == [
        ("Libera la retención de la 1", D("-2000.00"))
    ]
    assert fila.retenciones == D("5000.00") - D("2000.00")
    assert fila.deducciones == D("500.00")
    assert [n.texto for n in fila.notas] == ["Libera la retención de la 1", "Agua"]
    # 100 000 - 30 000 - (5 000 - 2 000) - 500.
    assert fila.liquido == D("66500.00")


def test_la_penalizacion_resta_del_liquido(control, del_valle, obra_civil):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))

    borradores.agregar_renglon(
        borrador, TipoDeRenglon.PENALIZACION, texto="Atraso en la entrega", monto=D("1000")
    )

    assert caratula.de(borrador).actual.liquido == D("64000.00")


def test_las_canceladas_no_salen_en_la_caratula(control, del_valle, obra_civil):
    primera = emitir(estimacion(control, del_valle, obra_civil, D("100000")))
    borrador = emision.cancelar(control, primera, "Periodo equivocado")  # trae sus 100 000

    hoja = caratula.de(borrador)

    assert [f.estimacion.pk for f in hoja.filas] == [borrador.pk]
    assert hoja.saldo_por_ejercer == D("900000.00")

    # La cancelada y su reemplazo comparten el número 1: la carátula de la 2 es la que podría
    # traerla entre sus anteriores. El reemplazo se emite por 120 000, no por los 100 000 de ella.
    borradores.a_mano(borrador, obra_civil, volumen=D("120000"), renglones=[("Calle", D("120000"))])
    reemitida = emitir(borrador)
    segunda = estimacion(control, del_valle, obra_civil, D("150000"))

    hoja = caratula.de(segunda)

    assert [f.estimacion.pk for f in hoja.filas] == [reemitida.pk, segunda.pk]
    # 1 000 000 - 120 000 - 150 000; con la cancelada contada serían 630 000.
    assert hoja.saldo_por_ejercer == D("730000.00")
    # 300 000 - 36 000 - 45 000 (el 30 % de cada importe); con la cancelada, 189 000.
    assert hoja.saldo_por_amortizar == D("219000.00")


def test_un_anticipo_con_amortizacion_en_una_estimacion_no_se_quita(control, del_valle, obra_civil):
    borrador = estimacion(control, del_valle, obra_civil, D("100000"))
    anticipo = del_valle.anticipos.get()
    borradores.sobrescribir_amortizacion(borrador, anticipo, monto=D("1"), motivo="Acuerdo")

    with pytest.raises(contratos.ContratoRechazado, match="amortización"):
        contratos.quitar_anticipo(anticipo)


# Lo emitido no cambia (#206: «quedan congelados los montos calculados y sobrescritos»).


def _con_apoyo(contrato, monto, fecha=datetime.date(2026, 10, 5)):
    contratos.cambiar(
        contrato,
        numero=contrato.numero,
        empresa=contrato.empresa,
        inicio=contrato.inicio,
        fin=contrato.fin,
        monto_original=contrato.monto_original,
        viviendas=contrato.viviendas,
        retencion=contrato.retencion,
        apoyo_complementario=monto,
        fecha_del_apoyo=fecha if monto is not None else None,
    )


def test_un_anticipo_nuevo_no_cambia_la_estimacion_emitida_ni_sus_saldos(
    control, del_valle, obra_civil
):
    primera = emitir(estimacion(control, del_valle, obra_civil, D("100000")))

    contratos.agregar_anticipo(
        del_valle, numero="A-2", fecha=datetime.date(2026, 11, 1), monto=D("100000")
    )

    emitida = caratula.de(primera)
    assert emitida.actual.amortizacion_de_anticipos == D("30000.00")
    assert emitida.saldo_por_amortizar == D("270000.00")
    assert emitida.actual.liquido == D("65000.00")
    # En la siguiente, la emitida no amortiza nada del anticipo que no existía al emitirla.
    hoja = caratula.de(estimacion(control, del_valle, obra_civil, D("100000")))
    assert [a.aplicada for a in hoja.filas[0].amortizaciones] == [D("30000.00"), D("0.00")]


def test_cambiar_el_apoyo_no_cambia_la_estimacion_emitida_ni_su_saldo(
    control, del_valle, obra_civil
):
    _con_apoyo(del_valle, D("50000"))
    primera = emitir(estimacion(control, del_valle, obra_civil, D("100000")))

    _con_apoyo(del_valle, D("100000"))

    emitida = caratula.de(EstimacionAlCliente.objects.get(pk=primera.pk))
    assert emitida.actual.amortizacion_del_apoyo == D("5000.00")
    assert emitida.saldo_del_apoyo == D("45000.00")


def test_quitar_el_apoyo_con_amortizacion_registrada_se_rechaza(control, del_valle, obra_civil):
    _con_apoyo(del_valle, D("50000"))
    emitir(estimacion(control, del_valle, obra_civil, D("100000")))

    with pytest.raises(contratos.ContratoRechazado, match="amortización"):
        _con_apoyo(del_valle, None)


def test_un_convenio_posterior_no_cambia_el_porcentaje_ni_el_saldo_de_la_emitida(
    control, del_valle, obra_civil
):
    primera = emitir(estimacion(control, del_valle, obra_civil, D("100000")))

    contratos.agregar_convenio(
        control,
        del_valle,
        numero="CM-1",
        fecha=datetime.date(2026, 11, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 9, 30),
        monto=D("1000000"),
        tipos=["monto"],
        descripcion="Segunda etapa",
    )

    emitida = caratula.de(primera)
    assert (emitida.actual.porcentaje, emitida.saldo_por_ejercer) == (D("10.00"), D("900000.00"))
    # En la carátula del borrador siguiente, la fila emitida conserva su 10 %.
    hoja = caratula.de(estimacion(control, del_valle, obra_civil, D("100000")))
    assert [f.porcentaje for f in hoja.filas] == [D("10.00"), D("5.00")]
