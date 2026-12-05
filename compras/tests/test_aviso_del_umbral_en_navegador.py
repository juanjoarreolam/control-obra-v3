"""El aviso del motivo en el pedido nuevo, en Chromium (fixture `navegador`, spec #2, historia 4):
static/js/total-del-pedido.js lo sigue con el total en vivo. Sobre el umbral de la obra sale junto
al motivo y el motivo es obligatorio; bajo él se esconde y deja de serlo.

Umbral de $50,000.00. Cemex cotiza el cemento a $20,000.00 el bulto y hay 5 por pedir: abre con
$116,000.00 con IVA. Con 2, $46,400.00; con 3, $69,600.00."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import cotizaciones, proveedores
from compras.cotizaciones import Precio
from compras.models import RenglonDeRequisicion
from compras.tests.utiles import (
    arboleda,
    cantidad_en_el_pedido_nuevo,
    constructora_robledo,
    requisitar,
)
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_el_aviso_sigue_al_total_y_pide_el_motivo_sobre_el_umbral(navegador):
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    constructora_robledo()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisitar(g, (g.muros(1), "MAT-CEM", "5"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("20000"))])
    (renglon,) = RenglonDeRequisicion.objects.all()
    ruta = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    aviso = pagina.locator("[data-rebasa-el-umbral]")
    motivo = pagina.locator("[name=motivo_de_autorizacion]")
    total = pagina.locator("[data-total-del-pedido] [data-total]")
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    campo = pagina.locator(f"input[name={cantidad_en_el_pedido_nuevo(renglon)}]")

    expect(total).to_have_text("$116,000.00")
    expect(aviso).to_be_visible()
    assert motivo.evaluate("campo => campo.required")

    campo.fill("2")

    expect(total).to_have_text("$46,400.00")
    expect(aviso).to_be_hidden()
    assert not motivo.evaluate("campo => campo.required")

    campo.fill("3")

    expect(total).to_have_text("$69,600.00")
    expect(aviso).to_be_visible()
    assert motivo.evaluate("campo => campo.required")
