"""El total del insumo en el pedido nuevo, en Chromium (fixture `navegador`, ticket #670): al
escribirlo rellena en vivo los lotes con el reparto en orden y el total con IVA; al ajustar un lote,
el total dice la suma; su «Máx» pide todo lo por pedir.

El caso base de la spec #667 (`cemento_en_tres_lotes`): cemento gris 4, 6 y 5 bultos en el orden
del reparto (R-1 E1, R-1 E2, R-2 E3) a $195, y arena 0.8 m3 a $380, con Cemex."""

import re
from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from compras.models import Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_nuevo_por_insumo_en_navegador as nuevo
from compras.tests.utiles import cantidad_en_el_pedido_nuevo
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# La de `test_pedido_nuevo_por_insumo_en_navegador`: Arboleda con el caso base y la dirección de su
# pedido nuevo a Cemex.
caso = nuevo.caso


def _lotes(pagina, g):
    """Los campos de los tres lotes del cemento, en el orden del reparto."""
    seccion = pagina.locator("[data-de-insumo]").filter(has_text="Cemento gris")
    return [
        seccion.locator(f"input[name={cantidad_en_el_pedido_nuevo(r)}]")
        for r in (
            RenglonDeRequisicion.objects.get(
                requisicion__numero=folio, partida=g.muros(edificio), insumo=g.insumo("MAT-CEM")
            )
            for folio, edificio in ((1, 1), (1, 2), (2, 3))
        )
    ]


def _al_cemento(pagina):
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    return pagina.locator("[data-de-insumo]").filter(has_text="Cemento gris")


def test_escribir_el_total_rellena_los_lotes_en_orden_y_el_total_con_iva(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    total = cemento.locator("[data-total-a-pedir] input")
    expect(total).to_have_value("15")
    e1, e2, e3 = _lotes(pagina, g)

    total.fill("7")

    expect(e1).to_have_value("4")
    expect(e2).to_have_value("3")
    expect(e3).to_have_value("0")
    # 7 × 195 = 1,365 y la arena, 304, ambos al 16 %.
    expect(pagina.locator("[data-total-del-pedido] [data-total]")).to_have_text("$1,936.04")
    en_la_lista = pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris")
    expect(en_la_lista.locator("[data-cantidad-del-insumo]")).to_have_text("7")

    pagina.get_by_role("button", name="Crear pedido").click()

    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert sorted(
        (r.renglon_de_requisicion.partida_id, r.descripcion, r.cantidad)
        for r in Pedido.objects.get().renglones.all()
    ) == sorted(
        [
            (g.muros(1).pk, "Cemento gris", D("4")),
            (g.muros(2).pk, "Cemento gris", D("3")),
            (g.muros(1).pk, "Arena", D("0.8")),
        ]
    )


def test_ajustar_un_lote_cambia_el_total_y_su_maximo_pide_todo(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    total = cemento.locator("[data-total-a-pedir] input")
    e1, e2, e3 = _lotes(pagina, g)

    e1.fill("2")
    expect(total).to_have_value("13")

    # Por encima de su «Máx», el total no avisa que rebasa: no tiene tope, y lo de más es el
    # excedente del pedido, que pide su motivo (spec #78).
    total.fill("16")
    motivo = cemento.locator("[data-motivo-del-excedente]")
    expect(motivo).to_be_visible()
    expect(cemento.locator("[data-total-a-pedir]")).not_to_contain_text("Rebasa lo por pedir")

    cemento.locator("[data-total-a-pedir]").get_by_role("button", name="Máx").click()
    expect(total).to_have_value("15")
    expect(e1).to_have_value("4")
    expect(e2).to_have_value("6")
    expect(e3).to_have_value("5")
    expect(motivo).to_be_hidden()
