"""Registrar un pago a un proveedor (spec #172, ticket #177): una transferencia de la empresa al
proveedor, con su fecha, su referencia, su monto y sus renglones, cada uno una factura ligada o un
pedido sin factura (`compras.pagos.registrar_transferencia`). Es todo o nada: un renglón
rechazado no deja ninguno, ni la transferencia.

Valida, en este orden: lo que todo pago lleva; el permiso de registrar pagos en la obra de cada
pedido que toca (y que una factura por ligar sea de esa empresa y ese proveedor, sin decir nada de
la que no lo es); el monto de cada renglón; que cada documento sea de esa empresa y ese proveedor,
una vez cada uno; que cada factura esté ligada y cuente, y cada pedido admita pagos; el tope de
cada renglón (el saldo de su factura en la lectura de lo por pagar, menos lo que de ella espera
autorización, o lo que le queda por facturar a su pedido) y el de cada pedido (su saldo menos lo
que espera, entre todos los renglones que le tocan); y que los renglones sumen el monto. Los
rechazos nombran el documento y, solo a quien ve costos, su saldo.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. El reloj se queda el 12 Dic
2026 a mediodía: «hoy» es ese día.
"""

import copy
import datetime
import uuid
from decimal import Decimal as D

import pytest
from django.db import transaction

from compras import facturas, pagos, pedidos, por_pagar
from compras.models import Comprobante, RenglonDeTransferencia, Transferencia
from cuentas import doble_envio
from cuentas.models import FormularioEnviado
from tests.consultas import altas_de, anotar_consultas
from tests.pagos_por_factura import DatosComunes, en_el_sat, saldos_de, transferencia

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 12, 12)


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 12, 18, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


def _registrar(c, quien, monto: str, *renglones, fecha=HOY, referencia="SPEI-881", **datos):
    """La transferencia de Encinal a Materiales del Bajío que registra `quien`, con cada renglón
    `(folio del documento, monto)`: el de un pedido es un pago sin factura; el de una factura,
    uno que la nombra."""
    return pagos.registrar_transferencia(
        quien,
        datos.pop("empresa", c.encinal),
        datos.pop("proveedor", c.bajio),
        fecha=fecha,
        referencia=referencia,
        monto=D(monto),
        renglones=[(c[folio], D(cuanto)) for folio, cuanto in renglones],
        **datos,
    )


def _rechazo(c, quien, monto: str, *renglones, **datos) -> str:
    """El rechazo de esa transferencia, y que no quedó nada de ella: ni la transferencia ni
    ninguno de sus renglones."""
    antes = _cuantos()
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _registrar(c, quien, monto, *renglones, **datos)
    assert _cuantos() == antes
    return str(rechazo.value)


def _cuantos() -> tuple[int, int]:
    """Cuántas transferencias y cuántos renglones hay."""
    return Transferencia.objects.count(), RenglonDeTransferencia.objects.count()


def _renglones(hecha: Transferencia) -> list[tuple[str, D]]:
    """Cada renglón de la transferencia: el folio de su factura o de su pedido, y su monto."""
    return [
        (r.factura.folio_mostrado if r.factura_id else r.pedido.folio, r.monto)
        for r in hecha.renglones.order_by("pk")
    ]


# Registra una factura, varias de dos obras, o facturas con anticipos.


def test_rosa_paga_4000_a_f102_y_la_deja_en_cero_con_f101_en_6000(c):
    hecha = _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"))

    assert (hecha.empresa, hecha.proveedor, hecha.fecha) == (c.encinal, c.bajio, HOY)
    assert (hecha.referencia, hecha.monto, hecha.registrado_por) == (
        "SPEI-881",
        D("4000.00"),
        c.rosa,
    )
    assert _renglones(hecha) == [("F-102", D("4000.00"))]
    saldos = saldos_de(c["PE-10"])
    assert (saldos["F-102"], saldos["F-101"]) == (D("0.00"), D("6000.00"))


def test_13000_a_f101_f102_y_f201_es_una_transferencia_de_tres_renglones_en_dos_obras(c):
    hecha = _registrar(
        c,
        c.rosa,
        "13000.00",
        ("F-101", "6000.00"),
        ("F-102", "4000.00"),
        ("F-201", "3000.00"),
    )

    assert Transferencia.objects.get() == hecha
    assert _renglones(hecha) == [
        ("F-101", D("6000.00")),
        ("F-102", D("4000.00")),
        ("F-201", D("3000.00")),
    ]
    assert pagos.pagado(c["PE-10"]) == D("10000.00")
    assert pagos.pagado(c["PE-11"]) == D("3000.00")


def test_5500_a_f201_y_a_pe12_sin_factura_dejan_a_pe12_sin_nada_por_pagar_y_f201_en_cero(c):
    hecha = _registrar(c, c.rosa, "5500.00", ("F-201", "3000.00"), ("PE-12", "2500.00"))

    assert _renglones(hecha) == [("F-201", D("3000.00")), ("PE-12", D("2500.00"))]
    assert por_pagar.de(c["PE-12"]).saldo == D("0.00")
    assert pagos.pagado(c["PE-12"]) == D("2500.00")
    assert saldos_de(c["PE-11"])["F-201"] == D("0.00")


# Los renglones suman el monto.


def test_10000_con_f101_y_f201_que_suman_9000_dice_que_faltan_1000_por_aplicar(c):
    porque = _rechazo(c, c.rosa, "10000.00", ("F-101", "6000.00"), ("F-201", "3000.00"))

    assert porque == (
        "Faltan $1,000.00 por aplicar: los renglones deben sumar el monto de la transferencia."
    )


def test_9000_con_f101_y_f201_se_registra(c):
    hecha = _registrar(c, c.rosa, "9000.00", ("F-101", "6000.00"), ("F-201", "3000.00"))

    assert hecha.monto == D("9000.00")
    assert _renglones(hecha) == [("F-101", D("6000.00")), ("F-201", D("3000.00"))]


def test_8999_99_con_f101_y_f201_dice_que_sobra_un_centavo(c):
    porque = _rechazo(c, c.rosa, "8999.99", ("F-101", "6000.00"), ("F-201", "3000.00"))

    assert porque == "Sobra $0.01: los renglones pasan del monto de la transferencia."


# Lo que todo pago lleva.


def test_con_fecha_de_manana_se_rechaza_y_con_la_de_hoy_se_registra(c):
    manana = HOY + datetime.timedelta(days=1)

    porque = _rechazo(c, c.rosa, "4000.00", ("F-102", "4000.00"), fecha=manana)

    assert porque == "La fecha del pago no puede ser futura."
    hecha = _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"), fecha=HOY)
    assert hecha.fecha == HOY


@pytest.mark.parametrize("referencia", ["", "   "], ids=["vacia", "espacios"])
def test_sin_referencia_se_rechaza(c, referencia):
    porque = _rechazo(c, c.rosa, "4000.00", ("F-102", "4000.00"), referencia=referencia)

    assert porque == "Escribe la referencia del pago (transferencia, cheque…)."


def test_con_monto_de_cero_se_rechaza(c):
    porque = _rechazo(c, c.rosa, "0.00", ("F-102", "0.00"))

    assert porque == "El monto debe ser mayor que cero."


def test_un_monto_con_medio_centavo_se_rechaza(c):
    porque = _rechazo(c, c.rosa, "4000.005", ("F-102", "4000.005"))

    assert porque == "El monto va en pesos y centavos."


def test_sin_renglones_se_rechaza(c):
    porque = _rechazo(c, c.rosa, "4000.00")

    assert porque == "Marca lo que paga la transferencia: alguna factura o algún pedido."


@pytest.mark.parametrize(
    ("monto", "cuanto", "porque"),
    [
        ("4000.00", "0.00", "El monto de la factura F-101 debe ser mayor que cero."),
        ("3999.00", "-1.00", "El monto de la factura F-101 debe ser mayor que cero."),
        ("4001.01", "1.005", "El monto de la factura F-101 va en pesos y centavos."),
    ],
    ids=["cero", "negativo", "medio-centavo"],
)
def test_cada_renglon_lleva_un_monto_mayor_que_cero_y_a_centavos(c, monto, cuanto, porque):
    assert _rechazo(c, c.rosa, monto, ("F-102", "4000.00"), ("F-101", cuanto)) == porque


# Ningún renglón de factura pasa de su saldo.


def test_f102_admite_sus_4000_y_no_4000_01_que_rechaza_con_su_saldo(c):
    porque = _rechazo(c, c.rosa, "4000.01", ("F-102", "4000.01"))

    assert porque == "El pago rebasa el saldo por pagar de la factura F-102: $4,000.00."
    assert _renglones(_registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"))) == [
        ("F-102", D("4000.00"))
    ]


def test_tras_una_parcialidad_de_1500_a_f102_admite_2500_y_no_2500_01(c):
    _registrar(c, c.rosa, "1500.00", ("F-102", "1500.00"), referencia="TR-5")

    porque = _rechazo(c, c.rosa, "2500.01", ("F-102", "2500.01"))

    assert porque == "El pago rebasa el saldo por pagar de la factura F-102: $2,500.00."
    _registrar(c, c.rosa, "2500.00", ("F-102", "2500.00"))
    assert saldos_de(c["PE-10"])["F-102"] == D("0.00")


def test_con_un_pago_sin_factura_previo_de_7000_a_pe10_f102_admite_3000_y_no_3000_01(c):
    transferencia(c.rosa, (c["PE-10"], "7000.00"), fecha=HOY, referencia="TR-1")

    porque = _rechazo(c, c.rosa, "3000.01", ("F-102", "3000.01"))

    assert porque == "El pago rebasa el saldo por pagar de la factura F-102: $3,000.00."
    _registrar(c, c.rosa, "3000.00", ("F-102", "3000.00"))
    saldos = saldos_de(c["PE-10"])
    assert (saldos["F-101"], saldos["F-102"]) == (D("0.00"), D("0.00"))


# Ningún renglón de pedido pasa de lo que le queda por facturar.


def test_pe12_admite_sus_2500_y_no_2500_01_que_rechaza_nombrandolo(c):
    porque = _rechazo(c, c.rosa, "2500.01", ("PE-12", "2500.01"))

    assert porque == "El pago rebasa lo que le queda por facturar al pedido PE-12: $2,500.00."
    assert _renglones(_registrar(c, c.rosa, "2500.00", ("PE-12", "2500.00"))) == [
        ("PE-12", D("2500.00"))
    ]


def test_el_tope_sin_factura_de_pe10_es_lo_que_le_queda_por_facturar_y_no_todo_su_saldo(c):
    # PE-10 debe $19,940.00: F-101 $6,000.00, F-102 $4,000.00 y $9,940.00 por facturar.
    porque = _rechazo(c, c.rosa, "9940.01", ("PE-10", "9940.01"))

    assert porque == "El pago rebasa lo que le queda por facturar al pedido PE-10: $9,940.00."
    _registrar(c, c.rosa, "9940.00", ("PE-10", "9940.00"))


def test_pe15_sin_nada_por_facturar_no_admite_un_pago_sin_factura(c):
    porque = _rechazo(c, c.rosa, "0.01", ("PE-15", "0.01"))

    assert porque == "El pago rebasa lo que le queda por facturar al pedido PE-15: $0.00."
    _registrar(c, c.rosa, "3000.00", ("F-501", "3000.00"))  # control: su factura sí


# Es todo o nada.


def test_13000_01_con_f102_en_4000_01_no_deja_ningun_renglon_ni_la_transferencia(c):
    porque = _rechazo(
        c,
        c.rosa,
        "13000.01",
        ("F-101", "6000.00"),
        ("F-102", "4000.01"),
        ("F-201", "3000.00"),
    )

    assert porque == "El pago rebasa el saldo por pagar de la factura F-102: $4,000.00."
    assert pagos.pagado(c["PE-10"]) == pagos.pagado(c["PE-11"]) == D("0.00")


# Con dos motivos a la vez, dice el que va primero en el orden de las validaciones.


@pytest.mark.parametrize(
    ("quien", "monto", "renglones", "datos", "porque"),
    [
        pytest.param(
            "lupe",
            "3000.00",
            [("F-201", "3000.00")],
            {"referencia": ""},
            "Escribe la referencia del pago (transferencia, cheque…).",
            id="lo-que-todo-pago-lleva-antes-que-el-permiso",
        ),
        pytest.param(
            "lupe",
            "4000.00",
            [("F-301", "1000.00"), ("F-201", "3000.00")],
            {},
            "No puedes registrar pagos en la obra de la factura F-201.",
            id="el-permiso-antes-que-ser-de-esa-empresa",
        ),
        pytest.param(
            "rosa",
            "3700.00",
            [("F-501", "3000.00"), ("F-401", "700.00")],
            {},
            "La factura F-401 la emitió otro RFC (AMA0907223T8), no Materiales del Bajío.",
            id="ser-de-ese-proveedor-antes-que-admitir-pagos",
        ),
        pytest.param(
            "rosa",
            "9000.01",
            [("F-101", "6000.01"), ("F-501", "3000.00")],
            {},
            "La factura F-501 está cancelada en el SAT: ya no se paga.",
            id="admitir-pagos-antes-que-los-topes",
        ),
        pytest.param(
            "rosa",
            "13000.00",
            [("F-101", "6000.00"), ("F-102", "4000.01"), ("F-201", "3000.00")],
            {},
            "El pago rebasa el saldo por pagar de la factura F-102: $4,000.00.",
            id="los-topes-antes-que-la-suma",
        ),
    ],
)
def test_con_dos_motivos_dice_el_primero_en_orden(c, quien, monto, renglones, datos, porque):
    """F-501 está cancelada en el SAT: en los casos donde va, es uno de los dos motivos."""
    en_el_sat(c["F-501"])

    assert _rechazo(c, getattr(c, quien), monto, *renglones, **datos) == porque


# Hace falta registrar pagos en la obra de cada pedido.


def test_lupe_no_registra_f101_y_f201_porque_no_registra_pagos_en_bosque_sur(c):
    porque = _rechazo(c, c.lupe, "9000.00", ("F-101", "6000.00"), ("F-201", "3000.00"))

    assert porque == "No puedes registrar pagos en la obra de la factura F-201."
    assert pagos.pagado(c["PE-10"]) == D("0.00")


def test_lupe_registra_solo_f101(c):
    hecha = _registrar(c, c.lupe, "6000.00", ("F-101", "6000.00"))

    assert (hecha.registrado_por, _renglones(hecha)) == (c.lupe, [("F-101", D("6000.00"))])


def test_lupe_no_registra_un_pago_sin_factura_de_pe12(c):
    porque = _rechazo(c, c.lupe, "2500.00", ("PE-12", "2500.00"))

    assert porque == "No puedes registrar pagos en la obra del pedido PE-12."


def test_tomas_que_liga_facturas_y_no_registra_pagos_no_registra_f101(c):
    porque = _rechazo(c, c.tomas, "6000.00", ("F-101", "6000.00"))

    assert porque == "No puedes registrar pagos en la obra de la factura F-101."


# Solo documentos de esa empresa y ese proveedor, una vez cada uno.


@pytest.mark.parametrize(
    ("folio", "cuanto", "porque"),
    [
        (
            "F-301",
            "1000.00",
            "La factura F-301 se le emitió a Inmobiliaria Roble, no a Constructora Encinal.",
        ),
        (
            "F-401",
            "700.00",
            "La factura F-401 la emitió otro RFC (AMA0907223T8), no Materiales del Bajío.",
        ),
        ("IR-5", "1000.00", "El pedido IR-5 es de Inmobiliaria Roble, no de Constructora Encinal."),
        ("PE-13", "700.00", "El pedido PE-13 es a Aceros del Norte, no a Materiales del Bajío."),
    ],
    ids=[
        "factura-de-otra-empresa",
        "factura-de-otro-proveedor",
        "pedido-de-otra-empresa",
        "pedido-de-otro-proveedor",
    ],
)
def test_un_documento_de_otra_empresa_o_de_otro_proveedor_se_rechaza(c, folio, cuanto, porque):
    monto = str(D("4000.00") + D(cuanto))

    assert _rechazo(c, c.rosa, monto, ("F-102", "4000.00"), (folio, cuanto)) == porque


NO_SE_PAGA_AQUI = "Un documento que marcaste no se paga aquí: vuelve a abrir la pantalla."


@pytest.mark.parametrize(
    "cuanto", ["1.00", "0.00", None], ids=["con-monto", "en-cero", "sin-monto"]
)
@pytest.mark.parametrize(
    ("folio", "del_pedido"),
    [("F-401", "PE-13"), ("F-301", "IR-5")],
    ids=["de-otro-proveedor", "de-otra-empresa"],
)
def test_una_por_ligar_de_otros_se_rechaza_sin_decir_nada_de_ella(c, folio, del_pedido, cuanto):
    """Una factura sin pedido no tiene obra que preguntar, y quien envía puede no verla."""
    facturas.desligar(c.tomas, c[folio], c[del_pedido])
    renglones = [(c[folio], None if cuanto is None else D(cuanto))]

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        pagos.registrar_transferencia(
            c.lupe,
            c.encinal,
            c.bajio,
            fecha=HOY,
            referencia="SPEI-881",
            monto=D("1.00"),
            renglones=renglones,
        )

    assert str(rechazo.value) == NO_SE_PAGA_AQUI
    assert _cuantos() == (0, 0)
    # Control: de una que sí es de Encinal a Materiales del Bajío, el rechazo la nombra.
    c.otra_factura("105", "500.00", dia=6)
    assert _rechazo(c, c.lupe, "500.00", ("F-105", "500.00")) == (
        "La factura F-105 no está ligada a un pedido: solo se pagan las ligadas."
    )


def test_f102_en_dos_renglones_de_2000_se_rechaza_y_en_uno_de_4000_se_registra(c):
    porque = _rechazo(c, c.rosa, "4000.00", ("F-102", "2000.00"), ("F-102", "2000.00"))

    assert porque == "La factura F-102 va en más de un renglón: cada documento va una sola vez."
    hecha = _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"))
    assert _renglones(hecha) == [("F-102", D("4000.00"))]


def test_pe12_en_dos_renglones_se_rechaza(c):
    porque = _rechazo(c, c.rosa, "2500.00", ("PE-12", "1000.00"), ("PE-12", "1500.00"))

    assert porque == (
        "Lo por facturar del pedido PE-12 va en más de un renglón: cada documento va una sola vez."
    )


# Lo que cambió entre abrir y enviar rechaza con su motivo.


def test_f102_que_tomas_desligo_antes_del_envio_se_rechaza_diciendolo(c):
    abierta = c["F-102"]  # como se leyó al abrir: ligada a PE-10
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    porque = _rechazo(c, c.rosa, "4000.00", (abierta.folio_mostrado, "4000.00"))

    assert porque == "La factura F-102 no está ligada a un pedido: solo se pagan las ligadas."


def test_una_factura_que_salio_de_la_app_se_rechaza_diciendolo(c):
    abierta = c.otra_factura("107", "500.00", dia=6)
    Comprobante.objects.filter(pk=abierta.pk).delete()

    porque = _rechazo(c, c.rosa, "4500.00", ("F-102", "4000.00"), ("F-107", "500.00"))

    assert porque == "La factura F-107 ya no está en la app."


def test_un_pedido_que_no_esta_en_la_app_se_rechaza_diciendolo(c):
    """Ninguna operación borra un pedido: aquí, uno con un pk que no existe."""
    c.pedidos["PE-99"] = copy.copy(c["PE-12"])
    c.pedidos["PE-99"].pk = 999_999

    porque = _rechazo(c, c.rosa, "2500.00", ("PE-99", "2500.00"))

    assert porque == "Lo por facturar del pedido PE-12 ya no está en la app."


def test_un_egreso_no_es_una_factura_y_se_rechaza_diciendolo(c):
    c.facturas["E-88"] = c.egreso(88, "200.00", c["F-101"], dia=12)

    porque = _rechazo(c, c.rosa, "4200.00", ("F-102", "4000.00"), ("E-88", "200.00"))

    assert porque == (f"El comprobante {c['E-88'].folio_mostrado} no es una factura: no se paga.")


def test_f102_cancelada_en_el_sat_se_rechaza_diciendolo(c):
    en_el_sat(c["F-102"])

    porque = _rechazo(c, c.rosa, "4000.00", ("F-102", "4000.00"))

    assert porque == "La factura F-102 está cancelada en el SAT: ya no se paga."


def test_pe12_cancelado_se_rechaza_diciendolo(c):
    pedidos.cancelar(c.g_bosque.compras, c["PE-12"], "Ya no se necesita")

    porque = _rechazo(c, c.rosa, "2500.00", ("PE-12", "2500.00"))

    assert porque == "El pedido PE-12 no se puede pagar: está cancelado."


def test_f102_sustituida_se_rechaza_y_su_sustituta_se_paga(c):
    sustituta = c.otra_factura("103", "4060.00", dia=8, sustituye=c["F-102"])
    assert sustituta.pedido == c["PE-10"]

    porque = _rechazo(c, c.rosa, "4000.00", ("F-102", "4000.00"))

    assert porque == "La factura F-102 está sustituida por F-103: ya no se paga."
    assert _renglones(_registrar(c, c.rosa, "4060.00", ("F-103", "4060.00"))) == [
        ("F-103", D("4060.00"))
    ]


def test_una_factura_ligada_en_dolares_se_rechaza(c):
    c.otra_factura("104", "1160.00", dia=6, ligada_a="PE-10", moneda="USD")

    porque = _rechazo(c, c.rosa, "1160.00", ("F-104", "1160.00"))

    assert porque == "La factura F-104 es en USD: solo se pagan las facturas en pesos."


def test_una_factura_por_ligar_o_marcada_no_es_de_pedido_se_rechaza(c):
    c.otra_factura("105", "500.00", dia=6)
    marcada = c.otra_factura("106", "800.00", dia=6)
    facturas.marcar(c.tomas, marcada)

    assert _rechazo(c, c.rosa, "500.00", ("F-105", "500.00")) == (
        "La factura F-105 no está ligada a un pedido: solo se pagan las ligadas."
    )
    assert _rechazo(c, c.rosa, "800.00", ("F-106", "800.00")) == (
        "La factura F-106 no está ligada a un pedido: solo se pagan las ligadas."
    )


# El rechazo no le dice saldos a quien no ve costos.


def test_a_beto_que_no_ve_costos_el_rechazo_de_6000_01_a_f101_la_nombra_sin_su_saldo(c):
    porque = _rechazo(c, c.beto, "6000.01", ("F-101", "6000.01"))

    assert porque == "El pago rebasa el saldo por pagar de la factura F-101."
    # Control: a Lupe, que ve costos en Torre Arce, sí le dice el saldo.
    assert _rechazo(c, c.lupe, "6000.01", ("F-101", "6000.01")) == (
        "El pago rebasa el saldo por pagar de la factura F-101: $6,000.00."
    )


def test_a_beto_el_rechazo_de_lo_por_facturar_de_pe10_tampoco_le_dice_cuanto(c):
    porque = _rechazo(c, c.beto, "9940.01", ("PE-10", "9940.01"))

    assert porque == "El pago rebasa lo que le queda por facturar al pedido PE-10."
    assert _rechazo(c, c.lupe, "9940.01", ("PE-10", "9940.01")) == (
        "El pago rebasa lo que le queda por facturar al pedido PE-10: $9,940.00."
    )


def test_beto_que_no_ve_costos_si_registra_lo_que_cabe(c):
    hecha = _registrar(c, c.beto, "6000.00", ("F-101", "6000.00"))

    assert (hecha.registrado_por, _renglones(hecha)) == (c.beto, [("F-101", D("6000.00"))])


# Los candados y el token del doble envío (ADR 0010 y 0032).


def test_toma_los_pedidos_por_pk_luego_las_facturas_y_despues_aparta_el_token(c):
    with anotar_consultas() as consultas:
        _registrar(
            c,
            c.rosa,
            "11500.00",
            ("F-201", "3000.00"),
            ("PE-12", "2500.00"),
            ("F-102", "4000.00"),
            ("F-101", "2000.00"),
            token=uuid.uuid4(),
        )

    candados = [(i, q.sql) for i, q in enumerate(consultas) if "FOR UPDATE" in q.sql]
    assert len(candados) == 2
    (de_pedidos, a_pedidos), (de_facturas, a_facturas) = candados
    assert 'FROM "compras_pedido"' in a_pedidos and 'FOR UPDATE OF "compras_pedido"' in a_pedidos
    assert 'ORDER BY "compras_pedido"."id" ASC' in a_pedidos
    tocados = sorted(c[f].pk for f in ("PE-10", "PE-11", "PE-12"))
    assert f"IN ({', '.join(map(str, tocados))})" in a_pedidos
    assert 'FROM "compras_comprobante"' in a_facturas
    assert 'ORDER BY "compras_comprobante"."id" ASC' in a_facturas
    assert de_pedidos < de_facturas
    assert altas_de(consultas[:de_facturas], FormularioEnviado) == 0
    assert altas_de(consultas[de_facturas:], FormularioEnviado) == 1


def test_sin_token_registra_cada_vez_y_no_aparta_nada(c):
    for _ in range(2):
        _registrar(c, c.rosa, "1000.00", ("F-102", "1000.00"))

    assert Transferencia.objects.count() == 2
    assert not FormularioEnviado.objects.exists()


@pytest.mark.parametrize(
    ("monto", "queda"), [("1000.00", D("3000.00")), ("4000.00", D("0.00"))], ids=["cabe", "no-cabe"]
)
def test_con_el_token_de_una_que_ya_entro_no_registra_otra(c, monto, queda):
    """Aunque el segundo ya no quepa en el saldo de F-102: el token se aparta antes de leer los
    topes, y su rechazo no le gana a «ya se había enviado»."""
    token = uuid.uuid4()
    primera = _registrar(c, c.rosa, monto, ("F-102", monto), token=token)

    with pytest.raises(doble_envio.YaSeEnvio):
        _registrar(c, c.rosa, monto, ("F-102", monto), token=token)

    assert list(Transferencia.objects.all()) == [primera]
    assert saldos_de(c["PE-10"])["F-102"] == queda


def test_una_rechazada_no_gasta_su_token(c):
    token = uuid.uuid4()
    _rechazo(c, c.rosa, "4000.01", ("F-102", "4000.01"), token=token)

    hecha = _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"), token=token)

    assert _renglones(hecha) == [("F-102", D("4000.00"))]


@pytest.mark.parametrize("de", ["otra-empresa", "otro-proveedor"])
def test_el_token_de_registrar_pago_de_otra_empresa_o_de_otro_proveedor_caduca(c, de):
    empresa, proveedor = (c.roble, c.bajio) if de == "otra-empresa" else (c.encinal, c.aceros)
    token = uuid.uuid4()
    with transaction.atomic():
        doble_envio.apartar(token, pagos.formulario_de_registrar(empresa, proveedor), c.rosa)

    with pytest.raises(doble_envio.Caduco):
        _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"), token=token)

    assert not Transferencia.objects.exists()
    # Control: con un token nuevo, se registra.
    _registrar(c, c.rosa, "4000.00", ("F-102", "4000.00"), token=uuid.uuid4())


def test_el_formulario_es_el_de_la_empresa_y_el_proveedor():
    class _Con:
        def __init__(self, pk):
            self.pk = pk

    uno = pagos.formulario_de_registrar(_Con(3), _Con(7))

    assert uno == pagos.formulario_de_registrar(_Con(3), _Con(7))
    assert uno != pagos.formulario_de_registrar(_Con(7), _Con(3))
    assert uno != pagos.formulario_de_registrar(_Con(3), _Con(8))
    assert uno != pagos.formulario_de_registrar(_Con(4), _Con(7))
