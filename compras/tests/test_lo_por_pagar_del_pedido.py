"""Lo por pagar de un pedido sale de sus facturas y de lo por facturar (#40), y lo pagado se
aplica a las facturas de la más antigua a la más nueva y después a lo por facturar.

Los datos comunes y lo que dan están en `compras.tests.lo_por_pagar`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import cuadre, facturas, pagos, por_pagar
from compras.models import Pedido
from compras.tests.lo_por_pagar import DE_F1, DE_F2, Arboleda, en_el_sat

pytestmark = pytest.mark.django_db


@pytest.fixture
def a(archivos_en_memoria):
    return Arboleda(archivos_en_memoria)


def _saldos(pedido) -> list[tuple]:
    """Cada documento del pedido, en el orden en que se le aplica lo pagado (la factura, o None
    para lo por facturar), con su saldo; y el por pagar del pedido."""
    lectura = por_pagar.de(pedido)
    return [(d.factura, d.saldo) for d in lectura.documentos], lectura.por_pagar


def _comunes(a, *, pago: str | None = "6000.00"):
    """CA-1 con F1 y F2 y, si se pide, el pago."""
    ca1 = a.pedido(1, "11600.00")
    f1 = a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    f2 = a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F2)
    if pago:
        a.pagar(ca1, pago)
    return ca1, f1, f2


# Lo pagado se aplica a las facturas de la más antigua a la más nueva y después a lo por facturar.


def test_con_los_datos_comunes_f1_queda_pagada_y_f2_en_2032_50(a):
    ca1, f1, f2 = _comunes(a)

    assert _saldos(ca1) == (
        [(f1, D("0.00")), (f2, D("2032.50")), (None, D("3480.00"))],
        D("5512.50"),  # no $5,600.00
    )


def test_sin_pagos_cada_documento_queda_completo(a):
    ca1, f1, f2 = _comunes(a, pago=None)

    assert _saldos(ca1) == (
        [(f1, D("4590.00")), (f2, D("3442.50")), (None, D("3480.00"))],
        D("11512.50"),
    )


def test_lo_que_sobra_de_las_facturas_se_aplica_a_lo_por_facturar(a):
    ca1, f1, f2 = _comunes(a, pago="6000.00")
    a.pagar(ca1, "4000.00")

    lectura = por_pagar.de(ca1)

    assert _saldos(ca1) == (
        [(f1, D("0.00")), (f2, D("0.00")), (None, D("1512.50"))],
        D("1512.50"),
    )
    assert lectura.por_facturar.pagado == D("1967.50")


@pytest.mark.parametrize("primero", ["F1", "F2"])
def test_en_un_empate_de_fecha_va_primero_la_que_se_subio_primero(a, primero):
    ca1 = a.pedido(1, "11600.00")
    # F2 con la misma fecha y hora que F1.
    subir = {
        "F1": lambda: a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1),
        "F2": lambda: a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F1),
    }
    subidas = {nombre: subir[nombre]() for nombre in (primero, *(set(subir) - {primero}))}
    a.pagar(ca1, "6000.00")

    f1, f2 = subidas["F1"], subidas["F2"]
    if primero == "F1":
        assert _saldos(ca1)[0][:2] == [(f1, D("0.00")), (f2, D("2032.50"))]
    else:
        assert _saldos(ca1)[0][:2] == [(f2, D("0.00")), (f1, D("2032.50"))]


def test_en_un_empate_de_fecha_manda_cuando_se_subio_cada_una_no_su_orden_en_la_base(
    a, time_machine
):
    """F1 entra antes a la base, pero con el reloj un día después que F2: F2 se subió primero."""
    ca1 = a.pedido(1, "11600.00")
    time_machine.move_to(datetime.datetime(2026, 10, 29, 18, tzinfo=datetime.UTC), tick=False)
    f1 = a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    time_machine.move_to(datetime.datetime(2026, 10, 28, 18, tzinfo=datetime.UTC), tick=False)
    f2 = a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F1)
    time_machine.move_to(datetime.datetime(2026, 11, 4, 18, tzinfo=datetime.UTC), tick=False)
    a.pagar(ca1, "6000.00")
    assert f1.pk < f2.pk
    assert f2.subido_en < f1.subido_en

    assert _saldos(ca1)[0][:2] == [(f2, D("0.00")), (f1, D("2032.50"))]


def test_el_mismo_dia_va_primero_la_de_menor_hora_aunque_se_haya_subido_despues(a):
    ca1 = a.pedido(1, "11600.00")
    f1 = a.factura(ca1, 1, "4640.00", retenido="50.00", fecha="2026-10-20T18:00:00")
    f2 = a.factura(ca1, 2, "3480.00", retenido="37.50", fecha="2026-10-20T09:00:00")
    a.pagar(ca1, "6000.00")

    assert _saldos(ca1)[0][:2] == [(f2, D("0.00")), (f1, D("2032.50"))]


# Un egreso que resta baja las facturas que acredita, de la más antigua a la más nueva, sin dejar
# ninguna bajo cero y sin tocar lo por facturar.


def test_el_egreso_baja_f1_y_lo_pagado_que_le_sobra_pasa_a_f2(a):
    ca1, f1, f2 = _comunes(a)
    a.egreso(88, "1160.00", f1)

    lectura = por_pagar.de(ca1)

    f1_cobra, f2_lleva = lectura.documentos[0], lectura.documentos[1]
    assert (f1_cobra.cobra, f1_cobra.pagado, f1_cobra.saldo) == (
        D("3430.00"),
        D("3430.00"),
        D("0.00"),
    )
    assert (f2_lleva.factura, f2_lleva.pagado, f2_lleva.saldo) == (
        f2,
        D("2570.00"),
        D("872.50"),
    )
    assert _saldos(ca1) == (
        [(f1, D("0.00")), (f2, D("872.50")), (None, D("3480.00"))],
        D("4352.50"),
    )


def test_el_egreso_que_acredita_dos_facturas_baja_primero_la_mas_antigua(a):
    ca1, f1, f2 = _comunes(a, pago=None)
    a.egreso(88, "5000.00", f1, f2)

    assert _saldos(ca1) == (
        [(f1, D("0.00")), (f2, D("3032.50")), (None, D("3480.00"))],
        D("6512.50"),
    )


def test_lo_que_le_sobra_al_egreso_no_baja_lo_por_facturar(a):
    ca1, f1, f2 = _comunes(a, pago=None)
    a.egreso(88, "9000.00", f1, f2)  # le sobran $967.50

    assert _saldos(ca1) == (
        [(f1, D("0.00")), (f2, D("0.00")), (None, D("3480.00"))],
        D("3480.00"),
    )


def test_el_egreso_con_retencion_baja_su_total_de_lo_que_cobra_la_factura(a):
    """De lo que cobra la factura resta su total, $530.00; de lo facturado del cuadre, lo que
    consumiría si fuera factura, $580.00 (ADR 0029)."""
    ca1 = a.pedido(1, "11600.00")
    f1 = a.factura(ca1, 1, "1160.00", retenido="100.00")
    assert _saldos(ca1)[0] == [(f1, D("1060.00")), (None, D("10440.00"))]  # control: sin egreso

    nota = a.egreso(88, "500.00", f1, iva="80.00", retenido="50.00")

    assert (nota.importe_con_iva, nota.total) == (D("580.00"), D("530.00"))
    assert _saldos(ca1) == (
        [(f1, D("530.00")), (None, D("10440.00"))],  # no $480.00
        D("10970.00"),
    )
    assert cuadre.de(ca1).facturado == D("580.00")


def test_el_egreso_que_acredita_facturas_de_dos_pedidos_no_resta_de_ninguno(a):
    ca1, f1, _ = _comunes(a, pago=None)
    ca2 = a.pedido(2, "2320.00")
    de_ca2 = a.factura(ca2, 3, "2320.00", fecha=DE_F2)
    a.egreso(88, "1160.00", f1, de_ca2)

    assert _saldos(ca1)[0][0] == (f1, D("4590.00"))
    assert _saldos(ca2) == ([(de_ca2, D("2320.00"))], D("2320.00"))


def test_el_egreso_cancelado_en_el_sat_no_resta(a):
    ca1, f1, _ = _comunes(a, pago=None)
    en_el_sat(a.egreso(88, "1160.00", f1))

    assert _saldos(ca1)[0][0] == (f1, D("4590.00"))


def test_el_egreso_resta_solo_de_las_facturas_que_cuentan(a):
    ca1, f1, f2 = _comunes(a, pago=None)
    en_el_sat(f1)
    a.egreso(88, "1160.00", f1, f2)

    assert _saldos(ca1) == ([(f2, D("2282.50")), (None, D("8120.00"))], D("10402.50"))


def test_el_egreso_que_acredita_solo_una_factura_cancelada_no_resta(a):
    ca1, f1, f2 = _comunes(a, pago=None)
    en_el_sat(f1)
    a.egreso(88, "1160.00", f1)

    assert _saldos(ca1) == ([(f2, D("3442.50")), (None, D("8120.00"))], D("11562.50"))


def test_el_egreso_que_acredita_una_factura_en_dolares_no_baja_nada(a):
    a.pedido(1, "11600.00")
    ca3 = a.pedido(3, "2320.00")
    en_dolares = a.factura(ca3, 3, "2320.00", fecha=DE_F2, moneda="USD")
    a.egreso(88, "500.00", en_dolares)

    assert _saldos(ca3) == ([(None, D("2320.00"))], D("2320.00"))


# Lo pagado se vuelve a aplicar cuando una factura deja de contar, se sustituye, se desliga o llega
# después del pago.


def test_si_f1_se_cancela_lo_pagado_pasa_a_f2_y_a_lo_por_facturar(a):
    ca1, f1, f2 = _comunes(a)

    en_el_sat(f1)

    lectura = por_pagar.de(ca1)
    assert _saldos(ca1) == ([(f2, D("0.00")), (None, D("5562.50"))], D("5562.50"))
    assert (lectura.por_facturar.cobra, lectura.por_facturar.pagado) == (
        D("8120.00"),
        D("2557.50"),
    )


def test_si_f1_se_desliga_queda_como_si_se_cancelara(a):
    ca1, f1, f2 = _comunes(a)

    facturas.desligar(a.g.compras, f1, ca1)

    assert _saldos(ca1) == ([(f2, D("0.00")), (None, D("5562.50"))], D("5562.50"))


def test_si_f1_se_sustituye_la_sustituta_entra_por_su_fecha(a):
    ca1, f1, f2 = _comunes(a)

    f1b = a.factura(
        ca1,
        11,
        "4640.00",
        retenido="50.00",
        fecha="2026-10-25T12:00:00",
        relaciona=(("04", f1.uuid),),
    )

    assert f1b.pedido == ca1  # se ligó sola
    assert _saldos(ca1) == (
        [(f2, D("0.00")), (f1b, D("2032.50")), (None, D("3480.00"))],
        D("5512.50"),
    )


def test_la_factura_que_llega_despues_del_pago_toma_lo_pagado_a_lo_por_facturar(a):
    a.pedido(1, "11600.00")
    ca3 = a.pedido(3, "2320.00")
    a.pagar(ca3, "1000.00")
    assert _saldos(ca3) == ([(None, D("1320.00"))], D("1320.00"))

    f3 = a.factura(ca3, 3, "2320.00", fecha="2026-10-28T12:00:00")

    assert _saldos(ca3) == ([(f3, D("1320.00"))], D("1320.00"))
    assert por_pagar.de(ca3).por_facturar is None  # lo por facturar, en $0.00


def test_la_factura_en_dolares_no_cuenta_y_lo_por_facturar_sigue_igual(a):
    a.pedido(1, "11600.00")
    ca3 = a.pedido(3, "2320.00")
    a.factura(ca3, 3, "2320.00", fecha="2026-10-28T12:00:00", moneda="USD")
    a.pagar(ca3, "1000.00")

    assert _saldos(ca3) == ([(None, D("1320.00"))], D("1320.00"))


# Una factura que rebasa lo que sigue pedido se debe completa, y lo por facturar no baja de cero.


def test_la_factura_que_rebasa_lo_que_sigue_pedido_se_debe_completa(a):
    ca4 = a.pedido(4, "5800.00")
    a.cerrar_con_faltante(ca4, "1160.00")
    assert ca4.total == D("4640.00")  # lo que sigue pedido

    f4 = a.factura(ca4, 4, "5800.00", fecha=DE_F2)

    assert _saldos(ca4) == ([(f4, D("5800.00"))], D("5800.00"))
    assert por_pagar.de(ca4).por_facturar is None  # $0.00, no menos $1,160.00


# Cada factura consume del pedido su importe con IVA o, si es más, su total más lo retenido
# (`Comprobante.consume_del_pedido`): los impuestos locales no se guardan aparte, pero van en su
# total. La lectura y la base dan lo mismo.


def _deben_en_la_base() -> set:
    return set(por_pagar.con_saldo(Pedido.objects.all()))


def test_la_factura_con_todo_su_total_en_impuestos_locales_consume_su_total_del_pedido(a):
    ca1 = a.pedido(1, "11600.00")
    f1 = a.factura(ca1, 1, "0.00", locales=("11600.00", "0.00"))
    assert (f1.importe_con_iva, f1.total) == (D("0.00"), D("11600.00"))

    assert _saldos(ca1) == ([(f1, D("11600.00"))], D("11600.00"))  # no $23,200.00
    assert por_pagar.de(ca1).por_facturar is None
    with pytest.raises(pagos.PagoRechazado, match=r"rebasa el saldo .* \$11,600\.00"):
        a.pagar(ca1, "11600.01")

    a.pagar(ca1, "11600.00")
    ca2 = a.pedido(2, "1160.00")  # control: el que sí debe

    assert por_pagar.de(ca1).por_pagar == D("0.00")
    assert _deben_en_la_base() == {ca2}


@pytest.mark.parametrize(
    ("retenido", "locales", "cobra", "por_facturar"),
    [
        # Factura de $5,000.00 + IVA $800.00 = $5,800.00. Con ISR (10 %) e IVA (dos tercios)
        # retenidos, cobra menos y consume su importe con IVA.
        ("1033.33", None, "4766.67", "5800.00"),
        # Cinco al millar, retención local: lo mismo.
        ("0.00", ("0.00", "25.00"), "5775.00", "5800.00"),
        # Hospedaje de 3 %, traslado local: lo cobra y lo consume del pedido.
        ("0.00", ("150.00", "0.00"), "5950.00", "5650.00"),
        # Los dos locales y retención de ISR de 1.25 %: consume $5,800.00 + $150.00 - $25.00.
        ("62.50", ("150.00", "25.00"), "5862.50", "5675.00"),
        # El complemento admite totales negativos: ninguno sube lo por pagar sobre lo pedido.
        ("0.00", ("-100.00", "0.00"), "5700.00", "5800.00"),
        ("0.00", ("0.00", "-100.00"), "5900.00", "5700.00"),
    ],
)
def test_con_retenciones_o_impuestos_locales_la_factura_consume_lo_que_cobra_antes_de_retener(
    a, retenido, locales, cobra, por_facturar
):
    ca1 = a.pedido(1, "11600.00")
    f1 = a.factura(ca1, 1, "5800.00", retenido=retenido, locales=locales)
    debe = D(cobra) + D(por_facturar)

    assert _saldos(ca1) == ([(f1, D(cobra)), (None, D(por_facturar))], debe)
    assert debe <= D("11600.00")

    # La base decide igual, al centavo: debe hasta que se paga justo eso.
    a.pagar(ca1, str(debe - D("0.01")))
    assert _deben_en_la_base() == {ca1}
    a.pagar(ca1, "0.01")
    assert _deben_en_la_base() == set()
    assert por_pagar.de(ca1).saldo == D("0.00")


# Lo pagado de más queda a favor del pedido, aparte.


def test_lo_pagado_de_mas_queda_a_favor_del_pedido(a):
    ca5 = a.pedido(5, "2320.00")
    a.pagar(ca5, "2320.00")

    a.cerrar_con_faltante(ca5, "1160.00")

    lectura = por_pagar.de(ca5)
    assert _saldos(ca5) == ([(None, D("0.00"))], D("0.00"))
    assert (lectura.por_facturar.cobra, lectura.a_favor, lectura.saldo) == (
        D("1160.00"),
        D("1160.00"),
        D("-1160.00"),
    )


# La misma cuenta en la base: la bandeja de pendientes filtra con ella.


def test_con_saldo_son_los_pedidos_con_algo_por_pagar_tambien_con_egresos(a):
    ca1, f1, _ = _comunes(a)
    a.egreso(88, "1160.00", f1)  # CA-1, con un egreso: aún debe $4,352.50
    ca3 = a.pedido(3, "2320.00")  # sin facturas: debe $1,320.00
    a.pagar(ca3, "1000.00")
    ca5 = a.pedido(5, "2320.00")  # pagado completo y cerrado con faltante: $1,160.00 a favor
    a.pagar(ca5, "2320.00")
    a.cerrar_con_faltante(ca5, "1160.00")
    ca6 = a.pedido(6, "1160.00")  # su factura, sin la retención, pagada: ya no debe
    a.factura(ca6, 6, "1160.00", retenido="12.50", fecha=DE_F2)
    a.pagar(ca6, "1147.50")
    ca7 = a.pedido(7, "1160.00")  # su factura, acreditada completa por un egreso: ya no debe
    f7 = a.factura(ca7, 7, "1160.00", fecha=DE_F2)
    a.egreso(89, "1160.00", f7)

    lecturas = por_pagar.de_varios(Pedido.objects.all())
    debe = {
        lecturas[p.pk].pedido.folio: lecturas[p.pk].por_pagar for p in (ca1, ca3, ca5, ca6, ca7)
    }
    assert debe == {
        "CA-1": D("4352.50"),
        "CA-3": D("1320.00"),
        "CA-5": D("0.00"),
        "CA-6": D("0.00"),
        "CA-7": D("0.00"),
    }
    assert set(por_pagar.con_saldo(Pedido.objects.all())) == {ca1, ca3}


def _con_saldo_y_sus_consultas() -> tuple[set, int]:
    with CaptureQueriesContext(connection) as hechas:
        con_saldo = set(por_pagar.con_saldo(Pedido.objects.all()))
    return con_saldo, len(hechas)


def test_al_pedido_que_debe_mas_de_lo_que_cobran_sus_facturas_acreditadas_lo_decide_la_base(a):
    ca1, f1, _ = _comunes(a)
    sin_egreso = _con_saldo_y_sus_consultas()

    # El egreso acredita F1 ($4,590.00); sin ella, F2 y lo por facturar ($6,922.50) ya rebasan lo
    # pagado ($6,000.00): CA-1 debe, reste lo que reste el egreso.
    a.egreso(88, "1160.00", f1)

    # Dos consultas: la de los que habría que leer, que no trae ninguno, y la de los que deben.
    # Decisión del dueño (P1, ADR 0029): este pedido lo decide la base, sin consultas de más.
    assert _con_saldo_y_sus_consultas() == sin_egreso == ({ca1}, 2)
    assert por_pagar.de(ca1).por_pagar == D("4352.50")  # control: el egreso sí resta


def test_al_pedido_cuyo_saldo_depende_de_sus_egresos_lo_decide_la_lectura_sean_cuantos_sean(a):
    ca1 = a.pedido(1, "1160.00")  # su factura, acreditada a medias: debe $660.00
    a.egreso(81, "500.00", a.factura(ca1, 1, "1160.00", fecha=DE_F2))
    ca2 = a.pedido(2, "1160.00")  # su factura, acreditada completa: ya no debe
    a.egreso(82, "1160.00", a.factura(ca2, 2, "1160.00", fecha=DE_F2))
    con_dos = _con_saldo_y_sus_consultas()

    ca3 = a.pedido(3, "2320.00")  # pagada a medias y acreditada por lo demás: ya no debe
    a.egreso(83, "1160.00", a.factura(ca3, 3, "2320.00", fecha=DE_F2))
    a.pagar(ca3, "1160.00")
    ca4 = a.pedido(4, "2320.00")  # el pago y el egreso no la cubren: debe $160.00
    a.egreso(84, "1160.00", a.factura(ca4, 4, "2320.00", fecha=DE_F2))
    a.pagar(ca4, "1000.00")
    ca5 = a.pedido(5, "2320.00")  # la factura, acreditada completa, y lo por facturar, pagado
    a.egreso(85, "1160.00", a.factura(ca5, 5, "1160.00", fecha=DE_F2))
    a.pagar(ca5, "1160.00")
    ca6 = a.pedido(6, "2320.00")  # la factura, acreditada completa; debe lo por facturar
    a.egreso(86, "1160.00", a.factura(ca6, 6, "1160.00", fecha=DE_F2))

    lecturas = por_pagar.de_varios(Pedido.objects.all())
    assert {
        lecturas[p.pk].pedido.folio: lecturas[p.pk].por_pagar
        for p in (ca1, ca2, ca3, ca4, ca5, ca6)
    } == {
        "CA-1": D("660.00"),
        "CA-2": D("0.00"),
        "CA-3": D("0.00"),
        "CA-4": D("160.00"),
        "CA-5": D("0.00"),
        "CA-6": D("1160.00"),
    }
    con_saldo, consultas = _con_saldo_y_sus_consultas()
    assert con_saldo == {ca1, ca4, ca6}
    # A los que lee los lee juntos: con cinco hace las mismas consultas que con dos.
    # Decisión del dueño (P1, ADR 0029): el costo es fijo, no crece con los pedidos; copiar el
    # cuadre en SQL o guardar el por pagar irían contra el ADR.
    assert (con_dos[0], consultas) == ({ca1}, con_dos[1])
    assert consultas > 2  # control: sí leyó
