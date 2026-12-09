"""Elegir qué se paga en la página de pagos de un contrato, en Chromium (fixture `navegador`,
#45): la liga «Pagar» de un documento vuelve a pintar el registro con él, su encabezado y su saldo
propuesto, y lo marca en la tabla. En el celular, cada liga se alcanza con el dedo. C-1 es el de
`pagos.tests.casos_de_contratos`: su estimación 1 debe $5,120.00 y la 2, $4,060.00.
"""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from pagos.tests.casos_de_contratos import Base, Contratos
from tests.navegador import ESCRITORIO, abrir, se_alcanza_con_el_dedo

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _pagar(pagina, documento):
    """La liga «Pagar» del renglón de `documento` en la tabla de lo que se le debe."""
    return pagina.locator(f'[data-que-se-le-debe] [data-documento="{documento}"] [data-pagar] a')


def test_pagar_la_estimacion_1_vuelve_a_pintar_el_registro_con_ella_y_5120(navegador):
    c = Contratos(Base())
    url = reverse("subcontratos:pagos", args=[c.c1.pk])
    pagina = abrir(navegador, c.contabilidad, f"{url}?documento={c.e2.pk}", ESCRITORIO)
    expect(pagina.locator("#id_monto")).to_have_value("4060.00")

    _pagar(pagina, c.e1.pk).click(timeout=5000)

    expect(pagina.locator("#registrar")).to_have_text("Registrar pago · Estimación 1")
    expect(pagina.locator("#id_documento")).to_have_value(str(c.e1.pk))
    expect(pagina.locator("#id_monto")).to_have_value("5120.00")
    renglon = pagina.locator(f'[data-que-se-le-debe] [data-documento="{c.e1.pk}"]')
    expect(renglon).to_have_attribute("aria-current", "true")
    # Ella ya no liga; la 2, que dejó de ser la elegida, sí.
    expect(_pagar(pagina, c.e1.pk)).to_have_count(0)
    expect(_pagar(pagina, c.e2.pk)).to_have_count(1)


def test_en_el_celular_cada_liga_pagar_se_alcanza_con_el_dedo(navegador):
    c = Contratos(Base())
    url = reverse("subcontratos:pagos", args=[c.c1.pk])
    pagina = abrir(navegador, c.contabilidad, f"{url}?documento={c.e2.pk}")

    ligas = pagina.locator("[data-que-se-le-debe] [data-pagar] a")
    expect(ligas).to_have_count(2)
    for liga in ligas.all():
        assert se_alcanza_con_el_dedo(liga)
