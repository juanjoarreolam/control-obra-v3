"""Lo pagado del reporte de pagos cuenta cada renglón de una transferencia en la obra de su pedido
(spec #172, ticket #180): el renglón sin factura, en la de su pedido; el que nombra una factura, en
la del pedido al que la factura está ligada. Una transferencia de dos obras se reparte entre ellas,
y el renglón de una factura por ligar que sí cuenta no es de ninguna (`cuadre._a_su_pedido`).

Con los datos comunes de la spec (`tests.pagos_por_factura`). La transferencia «TR-3», del sábado
12 Dic 2026, paga $13,000.00: F-101 $6,000.00 y F-102 $4,000.00 (de PE-10, Torre Arce) y F-201
$3,000.00 (de PE-11, Bosque Sur). La semana del reporte va del lunes 7 al domingo 13 Dic. Los
datos se arman el lunes 21 Dic: sus pedidos aún no estaban emitidos en esas semanas, y los grupos
del reporte salen solo por lo pagado.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import facturas
from pagos import reporte
from pagos.reporte import SEMANA
from tests.elementos import elemento, elementos, texto
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db

DIC_6, DIC_10, DIC_12, DIC_13, DIC_14 = (datetime.date(2026, 12, d) for d in (6, 10, 12, 13, 14))


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 21, 15, tzinfo=datetime.UTC), tick=False)
    c = DatosComunes(archivos_en_memoria)
    transferencia(
        c.rosa,
        (c["F-101"], "6000.00"),
        (c["F-102"], "4000.00"),
        (c["F-201"], "3000.00"),
        fecha=DIC_12,
        referencia="TR-3",
    )
    return c


def _pagado(lectura) -> dict[tuple[str, str], D]:
    """Lo pagado de cada grupo, por su obra y su empresa."""
    return {(g.obra.nombre, g.empresa.nombre): g.pagado for g in lectura.grupos}


ENCINAL, ROBLE = "Constructora Encinal", "Inmobiliaria Roble"
TORRE, BOSQUE = "Torre Arce", "Bosque Sur"


# ───── Una transferencia de dos obras se reparte entre ellas ─────


def test_la_transferencia_de_13_000_va_10_000_a_torre_arce_y_3_000_a_bosque_sur(c):
    lectura = reporte.de(c.rosa, SEMANA, DIC_12)

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (datetime.date(2026, 12, 7), DIC_13)
    assert _pagado(lectura) == {(BOSQUE, ENCINAL): D("3000.00"), (TORRE, ENCINAL): D("10000.00")}
    assert lectura.pagado == D("13000.00")


def test_en_la_semana_siguiente_lo_pagado_es_cero(c):
    lectura = reporte.de(c.rosa, SEMANA, DIC_14)

    assert (lectura.periodo.inicio, lectura.pagado, _pagado(lectura)) == (DIC_14, D("0.00"), {})
    # Control: la semana del 7 al 13 sí lo lleva.
    assert reporte.de(c.rosa, SEMANA, DIC_13).pagado == D("13000.00")


def test_con_el_filtro_de_roble_lo_pagado_es_cero(c):
    lectura = reporte.de(c.rosa, SEMANA, DIC_12, empresa=c.roble)

    assert (lectura.pagado, _pagado(lectura)) == (D("0.00"), {})
    # Control: con el filtro de Encinal, la misma semana lo lleva.
    assert reporte.de(c.rosa, SEMANA, DIC_12, empresa=c.encinal).pagado == D("13000.00")


def test_el_pago_de_1_000_que_nombra_f301_sale_solo_en_roble(c):
    transferencia(c.rosa, (c["F-301"], "1000.00"), fecha=DIC_10, referencia="TR-4")

    assert _pagado(reporte.de(c.rosa, SEMANA, DIC_12, empresa=c.roble)) == {
        (TORRE, ROBLE): D("1000.00")
    }
    assert _pagado(reporte.de(c.rosa, SEMANA, DIC_12, empresa=c.encinal)) == {
        (BOSQUE, ENCINAL): D("3000.00"),
        (TORRE, ENCINAL): D("10000.00"),
    }
    assert reporte.de(c.rosa, SEMANA, DIC_12).pagado == D("14000.00")


def test_con_solo_el_pago_que_nombra_f301_el_filtro_ofrece_a_roble_y_su_reporte_lo_lleva(client, c):
    """IR-5 ya no debe nada: los $1,000.00 que nombran a F-301 la cubren, y Roble no tiene más
    por pagar, pagado ni retenido. Ese renglón es lo pagado de Roble en Torre Arce: el filtro de
    empresa la ofrece, y el reporte filtrado por ella se abre con él (con una empresa que el
    filtro no ofrece, la pantalla se abre sin ese filtro, `pagos.views`)."""
    transferencia(c.rosa, (c["F-301"], "1000.00"), fecha=DIC_10, referencia="TR-4")
    client.force_login(c.rosa)

    respuesta = client.get(
        reverse("pagos:reporte"), {"periodo": "semana", "dia": "2026-12-12", "empresa": c.roble.pk}
    )

    assert respuesta.status_code == 200
    html = respuesta.text
    opciones = elementos(elemento(html, "[data-filtro-de-empresa]"), "[data-opcion]")
    elegidas = [texto(o) for o in opciones if " selected" in o.split(">", 1)[0]]
    assert elegidas == [ROBLE]
    grupos = elementos(html, "[data-grupo]")
    assert [texto(elemento(g, "[data-pagado]")) for g in grupos] == ["$1,000.00"]
    # Control: Encinal, con su saldo, también se ofrece.
    assert ENCINAL in [texto(o) for o in opciones]


# ───── El pago de una por ligar que sí cuenta no es de ninguna obra, y cuenta donde se liga ─────


def test_tomas_desliga_f102_y_sus_4_000_no_cuentan_en_ninguna_obra(c):
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    lectura = reporte.de(c.rosa, SEMANA, DIC_12)

    assert _pagado(lectura)[(TORRE, ENCINAL)] == D("6000.00")
    assert _pagado(lectura)[(BOSQUE, ENCINAL)] == D("3000.00")
    assert lectura.pagado == D("9000.00")


def test_la_liga_a_pe11_y_sus_4_000_cuentan_en_bosque_sur(c):
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])

    lectura = reporte.de(c.rosa, SEMANA, DIC_12)

    assert _pagado(lectura)[(TORRE, ENCINAL)] == D("6000.00")
    assert _pagado(lectura)[(BOSQUE, ENCINAL)] == D("7000.00")
    assert lectura.pagado == D("13000.00")


# ───── Los pagos anteriores al cambio cuentan en la obra de su pedido, como hoy ─────


def test_tr1_de_5_000_a_pe10_del_6_dic_cuenta_en_torre_arce_en_su_semana(c):
    transferencia(
        c.rosa, (c["PE-10"], "5000.00"), fecha=DIC_6, referencia="TR-1", folio_de_factura="F-101"
    )

    lectura = reporte.de(c.rosa, SEMANA, DIC_6)

    assert (lectura.periodo.inicio, lectura.periodo.fin) == (datetime.date(2026, 11, 30), DIC_6)
    assert _pagado(lectura)[(TORRE, ENCINAL)] == D("5000.00")
    assert lectura.pagado == D("5000.00")
    # Y no entra a la semana siguiente: ahí Torre Arce lleva solo lo de TR-3.
    assert _pagado(reporte.de(c.rosa, SEMANA, DIC_12))[(TORRE, ENCINAL)] == D("10000.00")
