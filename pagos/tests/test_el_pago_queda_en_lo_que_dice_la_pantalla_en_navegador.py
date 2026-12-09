"""El pago queda en el documento que dice la pantalla (P8 y P10 de la revisión de la spec #35), en
Chromium (fixture `navegador`). Con JavaScript, tocar «Pagar» en otra estimación olvida el monto
ya editado y trae la propuesta de esa estimación, como pide la spec; sin JavaScript, el registro
paga el documento que nombra su encabezado. C-1 es el de `pagos.tests.casos_de_contratos`: su
estimación 1 debe $5,120.00 y la 2, $4,060.00.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from pagos.tests.casos_de_contratos import Base, Contratos
from subcontratos.models import PagoDelContrato
from tests.navegador import ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _pagar(pagina, documento):
    """La liga «Pagar» del renglón de `documento` en la tabla de lo que se le debe."""
    return pagina.locator(f'[data-que-se-le-debe] [data-documento="{documento}"] [data-pagar] a')


def _registrar(pagina, referencia):
    pagina.locator("#id_referencia").fill(referencia)
    pagina.locator("[data-registrar-pago] button[type=submit]").click()
    expect(pagina.locator("[data-mensajes]")).to_contain_text("Pago registrado.")


def _pagos_con(referencia):
    return list(
        PagoDelContrato.objects.filter(referencia=referencia).values_list("estimacion", "monto")
    )


def test_con_javascript_pagar_otra_estimacion_trae_su_propuesta_y_el_pago_queda_en_ella(
    navegador,
):
    c = Contratos(Base())
    url = reverse("subcontratos:pagos", args=[c.c1.pk])
    pagina = abrir(navegador, c.contabilidad, f"{url}?documento={c.e2.pk}", ESCRITORIO)
    monto = pagina.locator("#id_monto")
    expect(monto).to_have_value("4060.00")
    monto.fill("1000.00")

    _pagar(pagina, c.e1.pk).click(timeout=5000)

    expect(pagina.locator("#registrar")).to_have_text("Registrar pago · Estimación 1")
    expect(monto).to_have_value("5120.00")
    _registrar(pagina, "SPEI 8")
    assert _pagos_con("SPEI 8") == [(c.e1.pk, D("5120.00"))]


def test_sin_javascript_el_pago_queda_en_el_documento_que_dice_el_encabezado(navegador):
    c = Contratos(Base())
    url = reverse("subcontratos:pagos", args=[c.c1.pk])
    pagina = abrir(
        navegador, c.contabilidad, f"{url}?documento={c.e2.pk}", ESCRITORIO, javascript=False
    )
    expect(pagina.locator("#registrar")).to_have_text("Registrar pago · Estimación 2")

    _pagar(pagina, c.e1.pk).click(timeout=5000)

    expect(pagina.locator("#registrar")).to_have_text("Registrar pago · Estimación 1")
    _registrar(pagina, "SPEI 9")
    assert _pagos_con("SPEI 9") == [(c.e1.pk, D("5120.00"))]
