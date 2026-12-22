"""La empresa que propone el alta de un contrato con contratista, en Chromium (fixture
`navegador`): al elegir el contratista, el campo pasa a la última empresa usada con él, en cualquier
obra, o a «Elige la empresa» si no tiene ninguna (static/js/empresa-del-contratista.js); control de
obra puede elegir otra y se guarda la que elige (spec #35, ticket #39). Sin JavaScript el campo se
queda con lo que muestra (`test_empresa_y_dias_de_credito`)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from obras.tests.utiles import asignar, crear_obra
from subcontratos import contratos
from subcontratos.models import ContratoConContratista
from subcontratos.tests.utiles import CIMA, ROBLEDO, contratista, empresa

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ELECTRICOS, PISOS = "Eléctricos Sur", "Pisos del Norte"


def _alta(obra, quien, de: str, nombre_de_la_empresa: str):
    return contratos.dar_de_alta(
        quien,
        obra,
        tipo="subcontrato",
        contratista=contratista(de),
        empresa=empresa(nombre_de_la_empresa),
        dias_de_credito=30,
        iva=D("16"),
    )


def test_al_elegir_el_contratista_la_empresa_pasa_a_la_ultima_suya_y_se_guarda_la_elegida(
    navegador, obra, control
):
    cumbres = crear_obra("Cumbres")
    _alta(cumbres, control, ELECTRICOS, CIMA)  # la de antes
    _alta(obra, control, ELECTRICOS, ROBLEDO)  # la última
    contratista(PISOS)  # sin contratos
    asignar(control, "control-de-obra", cumbres)
    pagina = navegador(control)
    pagina.goto(reverse("subcontratos:contratos", args=[cumbres.pk]))
    elegido, campo = pagina.locator("#id_contratista"), pagina.locator("#id_empresa")
    expect(campo).to_have_value("")

    elegido.select_option(str(contratista(ELECTRICOS).pk))
    expect(campo).to_have_value(str(empresa(ROBLEDO).pk))
    elegido.select_option(str(contratista(PISOS).pk))
    expect(campo).to_have_value("")
    elegido.select_option(str(contratista(ELECTRICOS).pk))
    expect(campo).to_have_value(str(empresa(ROBLEDO).pk))
    campo.select_option(str(empresa(CIMA).pk))  # control de obra elige otra
    pagina.locator("#id_dias_de_credito").fill("15")
    pagina.locator("#id_iva").fill("16")
    pagina.get_by_role("button", name="Dar de alta").click()

    expect(pagina.locator("[data-empresa-del-contrato]")).to_have_text("Inmobiliaria Zafiro")
    nuevo = ContratoConContratista.objects.get(obra=cumbres, numero=2)
    assert (nuevo.empresa, nuevo.dias_de_credito) == (empresa(CIMA), 15)
