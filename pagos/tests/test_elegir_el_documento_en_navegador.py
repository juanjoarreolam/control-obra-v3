"""Elegir qué se paga en la página de pagos de un contrato, en Chromium (fixture `navegador`,
#45): el formulario vuelve a pintarse con el documento elegido y su saldo propuesto, sin pulsar
«Ver», que no se ve, y lo que ya se había capturado se queda. C-1 es el de
`pagos.tests.casos_de_contratos`: su estimación 1 debe $5,120.00 y la 2, $4,060.00.
"""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from pagos.tests.casos_de_contratos import Base, Contratos
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import a_la_vista, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

QUE_SE_PAGA = "#documento-elegido"


def test_elegir_la_estimacion_1_vuelve_a_pintar_el_formulario_con_5120(navegador):
    c = Contratos(Base())
    url = reverse("subcontratos:pagos", args=[c.c1.pk])
    pagina = abrir(navegador, c.contabilidad, f"{url}?documento={c.e2.pk}", ESCRITORIO)
    expect(pagina.locator("#id_monto")).to_have_value("4060.00")
    ver = pagina.locator("[data-elegir-documento] button", has_text="Ver")
    assert ver.is_hidden()
    pagina.locator("#id_referencia").fill("SPEI 7")

    elegir(pagina, QUE_SE_PAGA, etiqueta="Estimación 1")

    assert a_la_vista(pagina, QUE_SE_PAGA) == "Estimación 1"
    expect(pagina.locator("#id_documento")).to_have_value(str(c.e1.pk))
    expect(pagina.locator("#id_monto")).to_have_value("5120.00")
    # Lo capturado se queda.
    expect(pagina.locator("#id_referencia")).to_have_value("SPEI 7")
