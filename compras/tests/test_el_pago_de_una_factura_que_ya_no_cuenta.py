"""El pago que nombra una factura que ya no cuenta (cancelada en el SAT, que el SAT no encuentra o
sustituida) es siempre de un pedido (spec #172, historias 34 y 41): ligada, el de su liga; sin liga,
el último al que estuvo ligada. En los dos casos entra a la bolsa del pedido, como un pago sin
factura, y así el dinero no se pierde de vista ni la sustituta sale por pagar completa. El de una
factura que sí cuenta la sigue: sin liga, no cuenta en ningún pedido hasta que se ligue.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. Lo que dicen de esto el reporte,
lo a favor y «Registrar pago» está en `pagos/tests/test_lo_pagado_de_una_que_ya_no_cuenta.py`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.models import Sum
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cfdi.estatus import CANCELADO, NO_ENCONTRADO, VIGENTE
from compras import cuadre, facturas, pagos, pedidos, por_pagar
from compras.models import Comprobante, Pedido, RenglonDeTransferencia, SituacionDeLaFactura
from compras.tests.cfdis import OTRO_EMISOR
from tests.elementos import elemento, elementos, texto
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


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _pagar(c, *renglones) -> None:
    transferencia(c.rosa, *renglones, fecha=DIA)


def _desligar(c, factura: str, pedido: str) -> None:
    facturas.desligar(c.tomas, c[factura], c[pedido])


def _ligar(c, factura: str, pedido: str) -> None:
    facturas.ligar(c.tomas, c[factura], c[pedido])


def _pagado(c) -> dict[str, D]:
    """Lo pagado de cada pedido que tiene algo pagado, por su folio. Lo dicen igual la lectura de lo
    por pagar, el cuadre, `pagos.pagado` y la lista de pagos de cada pedido."""
    todos = Pedido.objects.all()
    lecturas, cuadres = por_pagar.de_varios(todos), cuadre.de_varios(todos)
    pagado = {}
    for pedido in todos:
        suyo = lecturas[pedido.pk].pagado
        listado = sum((r.monto for r in pagos.de(pedido)), D(0))
        assert suyo == cuadres[pedido.pk].pagado == pagos.pagado(pedido) == listado, pedido.folio
        if suyo:
            pagado[pedido.folio] = suyo
    return pagado


# Caso 1. Sustituida y desligada: su pago sigue cubriendo a la sustituta.


def test_3000_a_f201_sustituida_y_desligada_siguen_en_pe11_y_dejan_f201b_en_cero(c):
    _pagar(c, (c["F-201"], "3000.00"))
    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    assert f201b.pedido == c["PE-11"]  # se ligó sola

    _desligar(c, "F-201", "PE-11")

    assert _pagado(c) == {"PE-11": D("3000.00")}
    assert saldos_de(c["PE-11"]) == {
        "F-201B": D("0.00"),
        "por facturar": D("5000.00"),
        "a favor": D("0.00"),
    }
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        pagos.registrar_transferencia(
            c.rosa,
            c.encinal,
            c.bajio,
            fecha=DIA,
            referencia="SPEI-9",
            monto=D("0.01"),
            renglones=[(f201b, D("0.01"))],
        )
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar de la factura F-201B: $0.00."


# Caso 2. Cancelar el pedido de una cancelada pagada: lo pagado queda a favor, completo.


def test_4000_a_f102_cancelada_y_500_sin_factura_quedan_a_favor_de_pe10_cancelado(client, c):
    _pagar(c, (c["F-102"], "4000.00"))
    _pagar(c, (c["PE-10"], "500.00"))
    en_el_sat(c["F-102"])

    pedidos.cancelar(c.g_torre.compras, c["PE-10"], "Ya no se ocupa")

    assert _pagado(c) == {"PE-10": D("4500.00")}
    assert saldos_de(c["PE-10"]) == {"a favor": D("4500.00")}
    client.force_login(c.rosa)
    pagina = client.get(reverse("compras:pagos_del_pedido", args=[c["PE-10"].pk])).text
    de_la_factura, sin_factura = [texto(f) for f in elementos(pagina, "[data-pago]")]
    assert "F-102" in de_la_factura and "$4,000.00" in de_la_factura
    assert "Sin factura" in sin_factura and "$500.00" in sin_factura
    cuenta = texto(elemento(pagina, "[data-cuenta-del-pedido]"))
    assert "Pagado $4,500.00" in cuenta and "Saldo a favor $4,500.00" in cuenta


# Caso 3. Un cancelado cuyo único pago nombra una factura que ya no cuenta sale en los pagos de la
# obra.


def _cuentas(c) -> dict[str, tuple[D, D]]:
    """Los pedidos de Torre Arce en `pagos.cuenta`: lo pagado y el saldo de cada uno."""
    return {
        cuenta.pedido.folio: (cuenta.pagado, cuenta.saldo) for cuenta in pagos.cuenta(c.torre_arce)
    }


LOS_VIGENTES = {"PE-10", "PE-13", "IR-5"}


def test_pe15_cancelado_con_3000_a_f501_cancelada_sale_en_los_pagos_de_torre_arce(c):
    _pagar(c, (c["F-501"], "3000.00"))
    en_el_sat(c["F-501"])

    pedidos.cancelar(c.g_torre.compras, c["PE-15"], "Ya no se ocupa")

    cuentas = _cuentas(c)
    assert cuentas["PE-15"] == (D("3000.00"), D("-3000.00"))
    assert set(cuentas) == LOS_VIGENTES | {"PE-15"}


@pytest.mark.parametrize("con_pago", [False, True], ids=["sin-pagos", "con-f501-vigente"])
def test_pe15_cancelado_no_sale_sin_pagos_ni_con_su_pago_en_f501_vigente(c, con_pago):
    """El pago de F-501, que sí cuenta, se va con ella: PE-15 no tiene ninguno."""
    if con_pago:
        _pagar(c, (c["F-501"], "3000.00"))

    pedidos.cancelar(c.g_torre.compras, c["PE-15"], "Ya no se ocupa")

    assert set(_cuentas(c)) == LOS_VIGENTES


# Caso 4. Desligada, no cuenta en ninguno; si el SAT la cancela después, o deja de encontrarla,
# vuelve a su pedido.

NO_LA_CUENTA_EL_SAT = pytest.mark.parametrize(
    "estado", [CANCELADO, NO_ENCONTRADO], ids=["cancelada", "no-encontrada"]
)


@NO_LA_CUENTA_EL_SAT
def test_4000_a_f102_desligada_que_el_sat_deja_de_contar_despues_vuelven_a_pe10(c, estado):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    assert _pagado(c) == {}

    en_el_sat(c["F-102"], estado)

    assert _pagado(c) == {"PE-10": D("4000.00")}
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("2000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }


# Caso 5. La sustituta que llega con la otra ya desligada también queda cubierta al ligarla.


def test_3000_a_f201_desligada_cubren_a_f201b_que_llega_despues_y_tomas_liga_a_pe11(c):
    _pagar(c, (c["F-201"], "3000.00"))
    _desligar(c, "F-201", "PE-11")
    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    assert f201b.situacion == SituacionDeLaFactura.POR_LIGAR

    _ligar(c, "F-201B", "PE-11")

    assert _pagado(c) == {"PE-11": D("3000.00")}
    assert saldos_de(c["PE-11"]) == {
        "F-201B": D("0.00"),
        "por facturar": D("5000.00"),
        "a favor": D("0.00"),
    }


@pytest.mark.parametrize("de_otro", ["emisor", "empresa"])
def test_una_de_otro_emisor_o_de_otra_empresa_que_dice_sustituirla_no_regresa_sus_4000_a_pe10(
    c, de_otro
):
    """Solo la sustituye otra de su mismo emisor y de su misma empresa: si no, F-102 sigue contando
    y su pago la sigue."""
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    assert _pagado(c) == {"PE-10": D("4000.00")}  # control: la de su emisor y su empresa sí

    ajeno = {"rfc_emisor": OTRO_EMISOR} if de_otro == "emisor" else {"empresa": c.roble}
    Comprobante.objects.filter(pk=f103.pk).update(**ajeno)

    assert _pagado(c) == {}
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("6000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }


# Caso 6. De los pedidos a los que estuvo ligada, el último.


def test_4000_a_f102_cancelada_tras_pasar_por_pe10_y_pe11_cuentan_solo_en_pe11(c):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    _ligar(c, "F-102", "PE-11")
    _desligar(c, "F-102", "PE-11")

    en_el_sat(c["F-102"])

    assert _pagado(c) == {"PE-11": D("4000.00")}


def test_ligada_a_pe11_y_cancelada_cuenta_en_pe11_y_no_en_pe15_del_que_se_desligo(c):
    """La que ya no cuenta, ligada, es del pedido de su liga: el último del que se desligó no la
    cuenta también, ni en la lectura ni en la base."""
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")
    _ligar(c, "F-501", "PE-11")

    en_el_sat(c["F-501"])

    assert _pagado(c) == {"PE-11": D("3000.00")}
    lecturas, con_saldo, de_los_que_deben = deben(c)
    assert lecturas["PE-15"] == de_los_que_deben["PE-15"] == D("3000.00")
    assert "PE-15" in con_saldo


# Caso 7. Marcada «no es de pedido», igual.


def test_4000_a_f102_marcada_no_es_de_pedido_cuentan_en_pe10_solo_si_el_sat_la_cancela(c):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    facturas.marcar(c.tomas, c["F-102"])
    assert _pagado(c) == {}

    en_el_sat(c["F-102"])

    assert _pagado(c) == {"PE-10": D("4000.00")}


def test_regresarla_a_por_ligar_no_le_quita_su_ultimo_pedido(c):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    facturas.marcar(c.tomas, c["F-102"])
    facturas.regresar(c.tomas, c["F-102"])
    assert _pagado(c) == {}

    en_el_sat(c["F-102"])

    assert _pagado(c) == {"PE-10": D("4000.00")}


# Caso 8. Si el SAT cancela a la sustituta, la otra vuelve a contar y se lleva su pago.


def test_si_el_sat_cancela_f201b_f201_vuelve_a_contar_y_se_liga_otra_vez_con_sus_3000(c):
    _pagar(c, (c["F-201"], "3000.00"))
    _desligar(c, "F-201", "PE-11")
    f201b = c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])
    assert _pagado(c) == {"PE-11": D("3000.00")}

    en_el_sat(f201b)

    assert _pagado(c) == {}
    _ligar(c, "F-201", "PE-11")
    assert _pagado(c) == {"PE-11": D("3000.00")}
    assert saldos_de(c["PE-11"]) == {
        "F-201": D("0.00"),
        "por facturar": D("5000.00"),
        "a favor": D("0.00"),
    }


@NO_LA_CUENTA_EL_SAT
def test_si_el_sat_la_da_otra_vez_por_vigente_su_pago_deja_de_contar_en_pe10(c, estado):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    en_el_sat(c["F-102"], estado)
    assert _pagado(c) == {"PE-10": D("4000.00")}

    en_el_sat(c["F-102"], VIGENTE)

    assert _pagado(c) == {}


# Caso 9. Por obra, en la de su último pedido.


def test_4000_a_f102_desligada_y_cancelada_son_de_torre_arce_y_la_suma_es_la_de_los_renglones(c):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    por_obra = [pagos.pagado_en_la_obra(obra, DIA) for obra in (c.torre_arce, c.bosque_sur)]
    assert por_obra == [D("0.00"), D("0.00")]

    en_el_sat(c["F-102"])

    por_obra = [pagos.pagado_en_la_obra(obra, DIA) for obra in (c.torre_arce, c.bosque_sur)]
    assert por_obra == [D("4000.00"), D("0.00")]
    assert sum(por_obra) == RenglonDeTransferencia.objects.aggregate(suma=Sum("monto"))["suma"]


# Caso 10. Al cierre de un día, desde el de la transferencia.


@pytest.mark.parametrize(
    ("dia", "pagado"),
    [(8, D("0.00")), (9, D("4000.00"))],
    ids=["al-cierre-del-8-dic", "al-cierre-del-9-dic"],
)
def test_4000_a_f102_del_9_dic_cuentan_en_pe10_desde_el_cierre_de_ese_dia(c, dia, pagado):
    _pagar(c, (c["F-102"], "4000.00"))
    _desligar(c, "F-102", "PE-10")
    en_el_sat(c["F-102"])
    pe10 = c["PE-10"]

    al_cierre = por_pagar.de_varios([pe10], al=datetime.date(2026, 12, dia))[pe10.pk]

    assert al_cierre.pagado == pagado
    assert saldos_en(al_cierre)["F-101"] == D("6000.00") - pagado


# Caso 11. La cuenta en la base dice lo mismo que la lectura.


@pytest.mark.parametrize(
    ("monto", "debe"), [("3000.00", D("0.00")), ("2800.00", D("200.00"))], ids=["todo", "parte"]
)
def test_lo_pagado_a_f501_desligada_y_cancelada_cuenta_en_pe15_en_la_lectura_y_en_la_base(
    c, monto, debe
):
    _pagar(c, (c["F-501"], monto))
    _desligar(c, "F-501", "PE-15")
    en_el_sat(c["F-501"])

    lecturas, con_saldo, de_los_que_deben = deben(c)

    assert lecturas["PE-15"] == debe
    assert de_los_que_deben.get("PE-15", D("0.00")) == debe
    assert ("PE-15" in con_saldo) == ("PE-15" in de_los_que_deben) == (debe > 0)
    assert con_saldo - {"PE-15"} == {"PE-10", "PE-11", "PE-12", "PE-13"}  # control


# Las consultas son las mismas, sean cuantos sean los pedidos y las facturas.


def test_con_1_pedido_y_con_3_de_estos_hace_las_mismas_consultas(c):
    folios = (("F-102", "PE-10"), ("F-201", "PE-11"), ("F-501", "PE-15"))
    for factura, pedido in folios:
        _pagar(c, (c[factura], "1000.00"))
        _desligar(c, factura, pedido)
        en_el_sat(c[factura])

    def leer(pks):
        suyos = Pedido.objects.filter(pk__in=pks)
        with CaptureQueriesContext(connection) as hechas:
            lecturas = por_pagar.de_varios(suyos)
            cuadre.de_varios(suyos)
        return [lecturas[pk].pagado for pk in pks], len(hechas)

    pks = [c[pedido].pk for _, pedido in folios]
    (de_uno, con_uno), (de_tres, con_tres) = leer(pks[:1]), leer(pks)

    assert con_tres == con_uno
    assert (de_uno, de_tres) == ([D("1000.00")], [D("1000.00")] * 3)  # control: sí los leyó
