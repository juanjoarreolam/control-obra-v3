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
    clave_en_el_pedido_nuevo,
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


def test_al_volver_con_atras_el_total_y_el_aviso_dicen_lo_escrito(navegador):
    """Al volver con «Atrás», el navegador pide otra vez la página y le devuelve lo escrito después
    de que corrieron los scripts y sin avisar: el total, la lista y el aviso se rehacen."""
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
    campo = pagina.locator(f"input[name={cantidad_en_el_pedido_nuevo(renglon)}]")
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    campo.fill("2")
    expect(total).to_have_text("$46,400.00")

    pagina.goto(reverse("compras:requisiciones", args=[g.obra.pk]))
    expect(total).to_have_count(0)
    pagina.go_back()

    # Control: lo escrito sí volvió; sin él, $116,000.00 con su aviso sería lo correcto.
    expect(campo).to_have_value("2")
    expect(total).to_have_text("$46,400.00")
    expect(pagina.locator("[data-insumos] [data-cantidad-del-insumo]")).to_have_text("2")
    expect(aviso).to_be_hidden()
    assert not motivo.evaluate("campo => campo.required")


def test_con_iva_de_0_el_total_baja_y_el_aviso_sigue_con_el_16(navegador):
    """El umbral cuenta el IVA a 16 % (ADR 0036). 15 bultos a $3,315.65 son $57,692.31 con IVA de
    16 %: al ponerles IVA de 0 % el total baja a $49,734.75, bajo el umbral, pero para el umbral
    siguen contando $57,692.31: el aviso sigue y el motivo sigue obligatorio. Con 13 bultos cuentan
    $50,000.00, el umbral justo: el aviso se apaga."""
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    constructora_robledo()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisitar(g, (g.muros(1), "MAT-CEM", "15"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("3315.65"))])
    (renglon,) = RenglonDeRequisicion.objects.all()
    ruta = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    aviso = pagina.locator("[data-rebasa-el-umbral]")
    con_que_cuenta = aviso.locator("[data-valor-del-umbral]")
    motivo = pagina.locator("[name=motivo_de_autorizacion]")
    total = pagina.locator("[data-total-del-pedido] [data-total]")
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    campo = pagina.locator(f"input[name={cantidad_en_el_pedido_nuevo(renglon)}]")
    iva = pagina.locator(f"select[name=iva-{clave_en_el_pedido_nuevo(renglon.insumo)}]")

    expect(total).to_have_text("$57,692.31")
    expect(aviso).to_be_visible()
    expect(con_que_cuenta).to_be_hidden()

    iva.select_option("0")

    expect(total).to_have_text("$49,734.75")
    expect(aviso).to_be_visible()
    expect(con_que_cuenta).to_have_text(
        "Para el umbral cuenta $57,692.31, con IVA de 16 % y sin restar ajustes."
    )
    assert motivo.evaluate("campo => campo.required")

    campo.fill("13")

    expect(total).to_have_text("$43,103.45")
    expect(aviso).to_be_hidden()
    assert not motivo.evaluate("campo => campo.required")
