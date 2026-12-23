"""La bolsa del pedido (spec #172, ticket #175): sus pagos sin factura, lo pagado de más de sus
facturas (lo que un renglón pagó por encima de lo que su factura cobra, por un egreso que llegó
después) y los renglones que nombran a una factura suya que ya no cuenta (cancelada o
sustituida). Se aplica a lo que quede de las facturas, de la más antigua a la más nueva, después a
lo por facturar, y lo que sobra queda a favor del pedido. El renglón que nombra una factura por
ligar no es de ningún pedido mientras ella cuente (`cuadre._a_su_pedido`); cuando la factura se
liga, cuenta en ese pedido. Al cierre de un día cuentan las transferencias con fecha hasta ese día.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. Los renglones que nombran una
factura se arman directo en la base, sin pasar por el registro del pago, que tiene sus pruebas en
`test_registrar_una_transferencia.py`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cfdi.estatus import CANCELADO, NO_ENCONTRADO
from compras import cuadre, facturas, por_pagar
from compras.models import Pedido, SituacionDeLaFactura
from tests.pagos_por_factura import (
    DatosComunes,
    deben,
    en_el_sat,
    saldos_de,
    saldos_en,
    transferencia,
)

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)
# El día del egreso que llega después del pago.
DESPUES = 12


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _pagado(pedido) -> D:
    """Lo pagado del pedido, en la lectura y en su cuadre, que dicen lo mismo."""
    lectura, del_cuadre = por_pagar.de(pedido).pagado, cuadre.de(pedido).pagado
    assert lectura == del_cuadre
    return lectura


# Lo pagado de más en una factura pasa a las demás del pedido.


def test_4000_a_f102_y_un_egreso_de_500_que_la_acredita_bajan_f101_a_5500(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    c.egreso(88, "500.00", c["F-102"], dia=DESPUES)

    lectura = por_pagar.de(c["PE-10"])

    f102 = next(d for d in lectura.facturas if d.factura == c["F-102"])
    assert (f102.cobra, f102.saldo) == (D("3500.00"), D("0.00"))
    assert saldos_en(lectura) == {
        "F-101": D("5500.00"),
        "F-102": D("0.00"),
        "por facturar": D("9940.00"),
        "a favor": D("0.00"),
    }


# Si no hay a qué aplicarlo, queda a favor del pedido.


def test_3000_a_f501_y_un_egreso_de_200_que_la_acredita_dejan_200_a_favor_de_pe15(c):
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)
    c.egreso(88, "200.00", c["F-501"], dia=DESPUES)

    lectura = por_pagar.de(c["PE-15"])

    assert (lectura.a_favor, lectura.saldo) == (D("200.00"), D("-200.00"))
    assert saldos_en(lectura) == {"F-501": D("0.00"), "a favor": D("200.00")}


def test_3000_a_f501_sin_el_egreso_no_dejan_nada_a_favor_de_pe15(c):
    """Control del de arriba: sin el egreso, F-501 cobra los $3,000.00 completos."""
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)

    lectura = por_pagar.de(c["PE-15"])

    assert (lectura.a_favor, lectura.saldo) == (D("0.00"), D("0.00"))


# El pago de una factura que el SAT cancela, o que no encuentra, pasa al pedido.


@pytest.mark.parametrize("estado", [CANCELADO, NO_ENCONTRADO])
def test_4000_a_f102_que_el_sat_cancela_bajan_f101_a_2000_y_siguen_en_lo_pagado_de_pe10(c, estado):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    # Control: antes de cancelarla, el pago es de F-102 y F-101 sigue completa.
    assert saldos_de(c["PE-10"])["F-101"] == D("6000.00")

    en_el_sat(c["F-102"], estado)

    assert saldos_de(c["PE-10"]) == {
        "F-101": D("2000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }
    assert _pagado(c["PE-10"]) == D("4000.00")


# El pago de una factura sustituida cubre en orden, también a la sustituta.


def test_3000_a_f201_que_sustituye_f201b_ligada_a_pe11_la_dejan_en_cero(c):
    transferencia(c.rosa, (c["F-201"], "3000.00"), fecha=DIA)

    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])

    assert f201b.pedido == c["PE-11"]  # se ligó sola
    assert saldos_de(c["PE-11"]) == {
        "F-201B": D("0.00"),
        "por facturar": D("5000.00"),
        "a favor": D("0.00"),
    }


def test_con_f201b_aun_por_ligar_los_3000_de_f201_dejan_lo_por_facturar_de_pe11_en_5000(c):
    transferencia(c.rosa, (c["F-201"], "3000.00"), fecha=DIA)
    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    facturas.desligar(c.tomas, f201b, c["PE-11"])
    f201b.refresh_from_db()
    assert f201b.situacion == SituacionDeLaFactura.POR_LIGAR

    lectura = por_pagar.de(c["PE-11"])

    # Mientras F-201B sigue por ligar, F-201, ligada, sigue contando: sus $3,000.00 se quedan en
    # ella y cubren lo que consume del pedido.
    assert (lectura.por_facturar.cobra, lectura.por_facturar.saldo) == (
        D("5000.00"),
        D("5000.00"),
    )
    assert saldos_en(lectura) == {
        "F-201": D("0.00"),
        "por facturar": D("5000.00"),
        "a favor": D("0.00"),
    }


def test_4000_a_f102_que_sustituye_f102b_van_primero_a_f101_y_f102b_no_hereda_el_pago(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)

    f102b = c.otra_factura("102B", "4000.00", dia=7, sustituye=c["F-102"])

    assert f102b.pedido == c["PE-10"]  # se ligó sola
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("2000.00"),
        "F-102B": D("4000.00"),
        "por facturar": D("10000.00"),
        "a favor": D("0.00"),
    }


# El pago de una factura por ligar que sí cuenta no es de ningún pedido y la sigue al ligarla.


def _pagado_de_encinal(c) -> dict[str, D]:
    """Lo pagado de cada pedido de Encinal, en una sola lectura."""
    lecturas = por_pagar.de_varios(Pedido.objects.filter(empresa=c.encinal))
    return {lectura.pedido.folio: lectura.pagado for lectura in lecturas.values()}


def test_4000_a_f102_que_tomas_desliga_no_cuentan_en_ningun_pedido(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    assert _pagado(c["PE-10"]) == D("4000.00")  # control: antes de desligarla

    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    assert _pagado(c["PE-10"]) == D("0.00")
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("6000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }
    assert set(_pagado_de_encinal(c).values()) == {D("0.00")}


def test_f102_desligada_y_ligada_a_pe11_lleva_sus_4000_a_pe11(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])

    assert _pagado(c["PE-11"]) == D("4000.00")
    assert saldos_de(c["PE-11"]) == {
        "F-201": D("3000.00"),
        "F-102": D("0.00"),
        "por facturar": D("940.00"),
        "a favor": D("0.00"),
    }
    assert _pagado(c["PE-10"]) == D("0.00")


def test_f102_vuelta_a_ligar_a_pe10_queda_como_antes_de_desligarla(c):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    antes = saldos_de(c["PE-10"])
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])
    facturas.desligar(c.tomas, c["F-102"], c["PE-11"])

    facturas.ligar(c.tomas, c["F-102"], c["PE-10"])

    assert (
        saldos_de(c["PE-10"])
        == antes
        == {
            "F-101": D("6000.00"),
            "F-102": D("0.00"),
            "por facturar": D("9940.00"),
            "a favor": D("0.00"),
        }
    )
    assert (_pagado(c["PE-10"]), _pagado(c["PE-11"])) == (D("4000.00"), D("0.00"))


# El pasivo al cierre de un día cuenta las transferencias hasta ese día.


@pytest.mark.parametrize(
    ("dia", "debe"),
    [(9, D("4000.00")), (10, D("0.00"))],
    ids=["al-cierre-del-9-dic", "al-cierre-del-10-dic"],
)
def test_4000_a_f102_del_10_dic_cuentan_desde_el_cierre_de_ese_dia(c, dia, debe):
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=datetime.date(2026, 12, 10))
    pe10 = c["PE-10"]

    al_cierre = por_pagar.de_varios([pe10], al=datetime.date(2026, 12, dia))[pe10.pk]

    saldos = saldos_en(al_cierre)
    assert (saldos["F-102"], saldos["F-101"]) == (debe, D("6000.00"))


# El pendiente «Lo por pagar» decide igual que la lectura.


def test_pe15_con_3000_a_f501_y_el_egreso_de_200_no_debe(c):
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)
    c.egreso(88, "200.00", c["F-501"], dia=DESPUES)

    lecturas, con_saldo, de_los_que_deben = deben(c)

    assert lecturas["PE-15"] == D("0.00")
    assert "PE-15" not in con_saldo
    assert "PE-15" not in de_los_que_deben
    # Control: los demás de Encinal sí deben, en las tres.
    deudores = {folio for folio, debe in lecturas.items() if debe > 0}
    assert con_saldo == set(de_los_que_deben) == deudores == {"PE-10", "PE-11", "PE-12", "PE-13"}


def test_pe15_con_2800_a_f501_y_sin_egreso_debe_200(c):
    transferencia(c.rosa, (c["F-501"], "2800.00"), fecha=DIA)

    lecturas, con_saldo, de_los_que_deben = deben(c)

    assert lecturas["PE-15"] == de_los_que_deben["PE-15"] == D("200.00")
    assert "PE-15" in con_saldo


def _que_el_sat_cancela(c) -> None:
    en_el_sat(c["F-501"])


def _que_el_sat_no_encuentra(c) -> None:
    en_el_sat(c["F-501"], NO_ENCONTRADO)


def _que_sustituye_f501b(c) -> None:
    c.otra_factura("501B", "3000.00", dia=6, sustituye=c["F-501"])


@pytest.mark.parametrize(
    "ya_no_cuenta", [_que_el_sat_cancela, _que_el_sat_no_encuentra, _que_sustituye_f501b]
)
@pytest.mark.parametrize(
    ("monto", "debe"), [("3000.00", D("0.00")), ("2999.99", D("0.01"))], ids=["todo", "casi"]
)
def test_lo_pagado_a_f501_cuenta_en_pe15_aunque_f501_ya_no_cuente(c, ya_no_cuenta, monto, debe):
    """El pago de la que el SAT cancela o no encuentra, o de una sustituida, sigue en lo pagado de
    su pedido: con los $3,000.00 PE-15 no debe; con un centavo menos, debe ese centavo. Lo mismo la
    lectura y la base."""
    transferencia(c.rosa, (c["F-501"], monto), fecha=DIA)
    ya_no_cuenta(c)

    lecturas, con_saldo, de_los_que_deben = deben(c)

    assert lecturas["PE-15"] == debe
    assert de_los_que_deben.get("PE-15", D("0.00")) == debe
    assert con_saldo - {"PE-15"} == {"PE-10", "PE-11", "PE-12", "PE-13"}  # control
    assert ("PE-15" in con_saldo) == ("PE-15" in de_los_que_deben) == (debe > 0)


# La lectura de varios pedidos da lo mismo que la de uno, en un número fijo de consultas.


def _con_pagos_que_nombran_sus_facturas(c) -> list[Pedido]:
    """PE-10, PE-11, PE-13, PE-15 e IR-5, cada uno con un pago que nombra una de sus facturas."""
    for factura, monto in (
        ("F-102", "4000.00"),
        ("F-201", "1000.00"),
        ("F-401", "700.00"),
        ("F-501", "2500.00"),
        ("F-301", "300.00"),
    ):
        transferencia(c.rosa, (c[factura], monto), fecha=DIA)
    return [c[folio] for folio in ("PE-10", "PE-11", "PE-13", "PE-15", "IR-5")]


def _lectura_y_sus_consultas(pedidos: list[Pedido]) -> tuple[dict, int]:
    pks = [p.pk for p in pedidos]
    with CaptureQueriesContext(connection) as hechas:
        lecturas = por_pagar.de_varios(Pedido.objects.filter(pk__in=pks))
    return lecturas, len(hechas)


def test_con_1_pedido_y_con_5_con_pagos_que_nombran_facturas_hace_las_mismas_consultas(c):
    pedidos = _con_pagos_que_nombran_sus_facturas(c)

    (de_uno, con_uno), (de_cinco, con_cinco) = (
        _lectura_y_sus_consultas(pedidos[:1]),
        _lectura_y_sus_consultas(pedidos),
    )

    assert con_cinco == con_uno
    # Control: sí leyó, y cada pago fue a su factura.
    assert saldos_en(de_uno[c["PE-10"].pk]) == saldos_en(de_cinco[c["PE-10"].pk])
    assert {
        lectura.pedido.folio: saldos_en(lectura)
        for lectura in de_cinco.values()
        if lectura.pedido.folio != "PE-10"
    } == {
        "PE-11": {"F-201": D("2000.00"), "por facturar": D("5000.00"), "a favor": D("0.00")},
        "PE-13": {"F-401": D("0.00"), "a favor": D("0.00")},
        "PE-15": {"F-501": D("500.00"), "a favor": D("0.00")},
        "IR-5": {"F-301": D("700.00"), "a favor": D("0.00")},
    }


def test_la_lectura_de_varios_y_la_cuenta_en_la_base_dan_lo_mismo_que_la_de_cada_uno(c):
    """Con una bolsa de cada tipo: el pago de una cancelada (PE-10), el de una sustituida (PE-11),
    lo pagado de más por un egreso (PE-15) y un pago sin factura (PE-12)."""
    transferencia(c.rosa, (c["F-102"], "4000.00"), fecha=DIA)
    en_el_sat(c["F-102"])
    transferencia(c.rosa, (c["F-201"], "3000.00"), fecha=DIA)
    c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    transferencia(c.rosa, (c["F-501"], "3000.00"), fecha=DIA)
    c.egreso(88, "200.00", c["F-501"], dia=DESPUES)
    transferencia(c.rosa, (c["PE-12"], "500.00"), fecha=DIA)
    pedidos = Pedido.objects.filter(empresa=c.encinal)

    de_varios = {
        lectura.pedido.folio: saldos_en(lectura)
        for lectura in por_pagar.de_varios(pedidos).values()
    }
    de_cada_uno = {p.folio: saldos_de(p) for p in pedidos}

    assert de_varios == de_cada_uno
    assert de_cada_uno == {
        "PE-10": {"F-101": D("2000.00"), "por facturar": D("14000.00"), "a favor": D("0.00")},
        "PE-11": {"F-201B": D("0.00"), "por facturar": D("5000.00"), "a favor": D("0.00")},
        "PE-12": {"por facturar": D("2000.00"), "a favor": D("0.00")},
        "PE-13": {"F-401": D("700.00"), "a favor": D("0.00")},
        "PE-15": {"F-501": D("0.00"), "a favor": D("200.00")},
    }
    assert {p.folio for p in por_pagar.con_saldo(pedidos)} == {"PE-10", "PE-11", "PE-12", "PE-13"}
