"""En «Registrar pago» la suma de lo marcado y su diferencia con el monto se actualizan al marcar
un documento o cambiar un monto (spec #172, ticket #176), en Chromium (fixture `navegador`):
marcar un documento le propone su saldo, y la diferencia dice cuánto falta por aplicar.

Los datos son los comunes de la spec (`tests.pagos_por_factura`): F-101 debe $6,000.00, F-201
$3,000.00 y a PE-12 le quedan $2,500.00 por facturar.
"""

import pytest
from playwright.sync_api import expect

from pagos import registrar_pago
from tests.navegador import ESCRITORIO, abrir
from tests.pagos_por_factura import DatosComunes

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
    expect(suma).to_have_text("$0.00")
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

    # Control: lo marcado y los montos sí volvieron; sin ellos, «$0.00» sería lo correcto.
    expect(_renglon(pagina, c["F-101"]).locator("input[name=documento]")).to_be_checked()
    expect(_monto(pagina, c["F-101"])).to_have_value("6000.00")
    expect(_monto(pagina, c["F-201"])).to_have_value("1500.50")
    expect(pagina.locator("[data-suma]")).to_have_text("$7,500.50")
    expect(pagina.locator("[data-diferencia]")).to_have_text("Faltan $2,499.50 por aplicar")
