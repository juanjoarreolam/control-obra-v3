"""En «Registrar pago» la suma de lo marcado y su diferencia con el monto se actualizan al marcar
un documento o cambiar un monto (spec #172, ticket #176), en Chromium (fixture `navegador`):
marcar un documento le propone lo que se puede pagar ya de él, y la diferencia dice cuánto falta por
aplicar.

Los datos son los comunes de la spec (`tests.pagos_por_factura`): F-101 debe $6,000.00, F-201
$3,000.00 y a PE-12 le quedan $2,500.00 por facturar.
"""

import datetime
from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from compras import pagos
from compras.tests.facturado_de_mas import Caso, dic
from compras.tests.lo_por_pagar import DIA_DE_PAGO
from obras.models import Obra
from pagos import registrar_pago
from tests.navegador import ESCRITORIO, abrir
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _renglon(pagina, documento):
    return pagina.locator(f'[data-documento="{registrar_pago.clave(documento)}"]')


def _marcar(pagina, documento):
    _renglon(pagina, documento).locator("input[name=documento]").check()


def _monto(pagina, documento):
    return _renglon(pagina, documento).locator("input[data-monto-del-documento]")


def test_rosa_marca_f101_y_f201_y_la_diferencia_sigue_al_monto(navegador, archivos_en_memoria):
    c = DatosComunes(archivos_en_memoria)
    url = registrar_pago.direccion(c.encinal, c.bajio)
    pagina = abrir(navegador, c.rosa, url, ESCRITORIO)
    suma = pagina.locator("[data-suma]")
    diferencia = pagina.locator("[data-diferencia]")
    expect(suma).to_have_text("—")  # sin nada marcado, como la pinta el servidor
    expect(diferencia).to_have_text("—")

    _marcar(pagina, c["F-101"])
    _marcar(pagina, c["F-201"])

    expect(_monto(pagina, c["F-101"])).to_have_value("6000.00")
    expect(_monto(pagina, c["F-201"])).to_have_value("3000.00")
    expect(suma).to_have_text("$9,000.00")

    pagina.locator("input[data-monto-de-la-transferencia]").fill("10000.00")

    expect(diferencia).to_have_text("Faltan $1,000.00 por aplicar")

    _marcar(pagina, c["PE-12"])
    expect(suma).to_have_text("$11,500.00")
    expect(diferencia).to_have_text("Lo marcado pasa del monto por $1,500.00")
    _monto(pagina, c["PE-12"]).fill("1000.00")

    expect(suma).to_have_text("$10,000.00")
    expect(diferencia).to_have_text("$0.00")


def test_desmarcar_quita_su_monto_de_la_suma_y_escribir_un_monto_lo_marca(
    navegador, archivos_en_memoria
):
    c = DatosComunes(archivos_en_memoria)
    url = registrar_pago.direccion(c.encinal, c.bajio, c["F-102"], c["F-101"])
    pagina = abrir(navegador, c.rosa, url, ESCRITORIO)
    suma = pagina.locator("[data-suma]")
    expect(suma).to_have_text("$10,000.00")  # las dos llegan marcadas, con su saldo

    _renglon(pagina, c["F-101"]).locator("input[name=documento]").uncheck()

    expect(_monto(pagina, c["F-101"])).to_have_value("")
    expect(suma).to_have_text("$4,000.00")

    _monto(pagina, c["F-501"]).fill("250.50")

    expect(_renglon(pagina, c["F-501"]).locator("input[name=documento]")).to_be_checked()
    expect(suma).to_have_text("$4,250.50")

    for folio in ("F-102", "F-501"):
        _renglon(pagina, c[folio]).locator("input[name=documento]").uncheck()

    expect(suma).to_have_text("—")  # otra vez sin nada marcado


def test_al_volver_con_atras_la_suma_y_la_diferencia_cuentan_lo_que_devolvio_el_navegador(
    navegador, archivos_en_memoria
):
    """Al volver con «Atrás», el navegador pide otra vez la página y le devuelve las casillas y los
    montos que tenía, después de que corrió el script y sin avisar: la cuenta se rehace."""
    c = DatosComunes(archivos_en_memoria)
    pagina = abrir(navegador, c.rosa, registrar_pago.direccion(c.encinal, c.bajio), ESCRITORIO)
    _marcar(pagina, c["F-101"])
    _marcar(pagina, c["F-201"])
    _monto(pagina, c["F-201"]).fill("1500.50")
    pagina.locator("input[data-monto-de-la-transferencia]").fill("10000.00")
    expect(pagina.locator("[data-suma]")).to_have_text("$7,500.50")

    pagina.locator("[data-migas] a").click()
    expect(pagina.locator("form[data-registrar-pago]")).to_have_count(0)
    pagina.go_back()

    # Control: lo marcado y los montos sí volvieron; sin ellos, «—» sería lo correcto.
    expect(_renglon(pagina, c["F-101"]).locator("input[name=documento]")).to_be_checked()
    expect(_monto(pagina, c["F-101"])).to_have_value("6000.00")
    expect(_monto(pagina, c["F-201"])).to_have_value("1500.50")
    expect(pagina.locator("[data-suma]")).to_have_text("$7,500.50")
    expect(pagina.locator("[data-diferencia]")).to_have_text("Faltan $2,499.50 por aplicar")


def test_marcar_dos_facturas_no_propone_mas_que_el_tope_de_su_pedido(
    navegador, archivos_en_memoria
):
    """De un pedido de $116,000.00 con N pagada en $100,000.00, y V1 ($12,000.00) y V2 ($11,200.00)
    de fecha anterior, hoy se pueden pagar $16,000.00 entre las dos (ADR 0029)."""
    a = Caso(archivos_en_memoria)
    pedido = a.de("100", "1000")
    n = a.factura(pedido, 1, "116000.00", fecha=dic(10))
    pagos.registrar_transferencia(
        a.contabilidad,
        a.robledo,
        a.cima,
        fecha=DIA_DE_PAGO,
        referencia="SPEI",
        monto=D("100000.00"),
        renglones=[(n, D("100000.00"))],
    )
    v1 = a.factura(pedido, 2, "12000.00", fecha=dic(1))
    v2 = a.factura(pedido, 3, "11200.00", fecha=dic(5))
    pagina = abrir(
        navegador, a.contabilidad, registrar_pago.direccion(a.robledo, a.cima), ESCRITORIO
    )

    _marcar(pagina, v1)
    _marcar(pagina, v2)

    expect(_monto(pagina, v1)).to_have_value("12000.00")
    expect(_monto(pagina, v2)).to_have_value("4000.00")
    expect(pagina.locator("[data-suma]")).to_have_text("$16,000.00")

    # Al revés: V2 completa y a V1 lo que queda.
    for factura in (v1, v2):
        _renglon(pagina, factura).locator("input[name=documento]").uncheck()
    _marcar(pagina, v2)
    _marcar(pagina, v1)

    expect(_monto(pagina, v2)).to_have_value("11200.00")
    expect(_monto(pagina, v1)).to_have_value("4800.00")

    # Con el tope ya puesto en una, la otra se marca sin monto propuesto.
    for factura in (v1, v2):
        _renglon(pagina, factura).locator("input[name=documento]").uncheck()
    _monto(pagina, v1).fill("16000.00")
    _marcar(pagina, v2)

    expect(_monto(pagina, v2)).to_have_value("")


def test_lo_marcado_de_un_pedido_no_baja_lo_que_se_propone_del_otro(navegador, archivos_en_memoria):
    """Con facturado de más por autorizar en dos pedidos, cada uno se mide aparte (ADR 0029). De
    PE-10 ($20,000.00), F-103 ($12,000.00) ya se pagó: de F-101 ($6,000.00) y F-102 ($4,000.00) hoy
    se pueden pagar $7,940.00. De PE-11 ($8,000.00), F-204 ($4,500.00) ya se pagó: de F-201
    ($3,000.00) y F-203 ($2,000.00), $3,500.00."""
    c = DatosComunes(archivos_en_memoria)
    f103 = c.otra_factura("103", "12000.00", dia=10, ligada_a="PE-10")
    c.otra_factura("203", "2000.00", dia=4, ligada_a="PE-11")
    f204 = c.otra_factura("204", "4500.00", dia=10, ligada_a="PE-11")
    transferencia(c.rosa, (f103, "12000.00"), (f204, "4500.00"), fecha=datetime.date(2026, 12, 11))
    Obra.objects.update(umbral_de_autorizacion=D("5000.00"))
    url = registrar_pago.direccion(c.encinal, c.bajio)
    pagina = abrir(navegador, c.rosa, url, ESCRITORIO)

    for folio in ("F-101", "F-201", "F-102", "F-203"):
        _marcar(pagina, c[folio])

    # A la primera de cada pedido, todo su saldo; a la segunda, lo que queda del tope del suyo.
    expect(_monto(pagina, c["F-101"])).to_have_value("6000.00")
    expect(_monto(pagina, c["F-201"])).to_have_value("3000.00")
    expect(_monto(pagina, c["F-102"])).to_have_value("1940.00")
    expect(_monto(pagina, c["F-203"])).to_have_value("500.00")
    expect(pagina.locator("[data-suma]")).to_have_text("$11,440.00")
