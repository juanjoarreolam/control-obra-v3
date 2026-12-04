"""El ajuste de IVA en el pedido nuevo, en Chromium (fixture `navegador`, ticket #683): el total
de la barra sigue el ajuste en vivo.

El caso base de la spec #681 (`test_ajuste_de_iva`): cemento gris 4 bultos en Muros E1 y 6 en Muros
E2 (R-1) y arena 0.8 m3 en Muros E1 (R-2), a $195 y $380 con Cemex. El cemento al 16 % y la arena
al 0 %: $2,566.00 sin ajuste. La lista va por clave: la arena primero. Y la barra de envío, que
lleva la casilla junto al total, en el celular y en la laptop."""

import pytest
from playwright.sync_api import expect

from compras.tests import test_ajuste_de_iva as base
from compras.tests import test_pedido_nuevo_por_insumo as por_insumo
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de, en_un_renglon

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, robledo, cemex = base.g, base.robledo, base.cemex


@pytest.fixture
def caso(g, cemex, robledo):
    base._caso_base(g, cemex)
    return g, por_insumo._url(g, cemex)


def _seccion(pagina, nombre: str):
    return pagina.locator("[data-de-insumo]").filter(has_text=nombre)


def _en_la_lista(pagina, nombre: str):
    return pagina.locator("[data-insumos] [data-insumo]").filter(has_text=nombre)


def _abrir_con_la_arena_al_cero(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _seccion(pagina, "Arena").locator("select[name^=iva]").select_option("0")
    total = pagina.locator("[data-total-del-pedido] [data-total]")
    expect(total).to_have_text("$2,566.00")
    return pagina, total


def test_el_total_sigue_el_ajuste_de_iva_y_lo_quitado(navegador, caso):
    pagina, total = _abrir_con_la_arena_al_cero(navegador, caso)
    ajuste = pagina.get_by_label("Ajuste de IVA")

    ajuste.fill("12.50")
    expect(total).to_have_text("$2,578.50")

    _seccion(pagina, "Arena").get_by_label("Quitar del pedido").check()
    expect(total).to_have_text("$2,274.50")

    ajuste.fill("")
    expect(total).to_have_text("$2,262.00")


def test_el_ajuste_de_iva_suma_sobre_el_iva_de_cada_insumo(navegador, caso):
    pagina, total = _abrir_con_la_arena_al_cero(navegador, caso)
    pagina.get_by_label("Ajuste de IVA").fill("12.50")
    _en_la_lista(pagina, "Cemento gris").click()

    _seccion(pagina, "Cemento gris").locator("select[name^=iva]").select_option("8")

    expect(total).to_have_text("$2,422.50")


def test_un_ajuste_de_iva_negativo_resta_del_total(navegador, caso):
    pagina, total = _abrir_con_la_arena_al_cero(navegador, caso)

    pagina.get_by_label("Ajuste de IVA").fill("-0.40")

    expect(total).to_have_text("$2,565.60")


def test_un_ajuste_de_iva_que_la_casilla_no_admite_no_suma_como_en_el_servidor(navegador, caso):
    pagina, total = _abrir_con_la_arena_al_cero(navegador, caso)
    ajuste = pagina.get_by_label("Ajuste de IVA")
    ajuste.fill("12.50")
    expect(total).to_have_text("$2,578.50")

    # Con tres decimales el servidor lo rechaza y su barra no lo suma (`total_con_iva`).
    ajuste.fill("12.505")

    expect(total).to_have_text("$2,566.00")


# La barra de envío: el total, la casilla con su rótulo y su ayuda, y el botón.


def _barra(pagina):
    barra = pagina.locator("[data-envio]")
    return {
        "barra": barra,
        "total": barra.locator("[data-total-del-pedido]"),
        "rotulo_y_cifra": barra.locator("[data-total-del-pedido] > *"),
        "rotulo": barra.get_by_text("Ajuste de IVA", exact=True),
        "casilla": barra.get_by_label("Ajuste de IVA"),
        "ayuda": barra.locator("#id_ajuste_de_iva_helptext"),
        "boton": barra.get_by_role("button", name="Crear pedido"),
    }


def test_en_la_laptop_la_barra_lleva_todo_en_un_renglon(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    b = _barra(pagina)

    juntos = b["barra"].locator(
        "[data-total-del-pedido], input[name=ajuste_de_iva], #id_ajuste_de_iva_helptext, button"
    )
    assert juntos.count() == 4
    assert en_un_renglon(juntos)


def test_en_el_celular_la_barra_crece_un_renglon_de_controles_y_uno_de_texto(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    b = _barra(pagina)
    expect(b["ayuda"]).to_have_text("Con su signo: + suma, \N{MINUS SIGN} resta.")

    # Arriba, el total en una línea con su rótulo; debajo, el rótulo del ajuste, su casilla y el
    # botón; y al final la ayuda, sola.
    assert en_un_renglon(b["rotulo_y_cifra"])
    assert en_un_renglon(b["rotulo"].or_(b["casilla"]).or_(b["boton"]))
    assert not en_un_renglon(b["total"].or_(b["boton"]))
    assert b["total"].bounding_box()["y"] < b["casilla"].bounding_box()["y"]
    caja_del_boton = b["boton"].bounding_box()
    assert b["ayuda"].bounding_box()["y"] >= caja_del_boton["y"] + caja_del_boton["height"]
    # Nada se sale de la barra ni ensancha la página.
    for nombre in ("total", "casilla", "ayuda", "boton"):
        assert dentro_de(b[nombre], b["barra"]), nombre
    assert ancho_de_la_pagina(pagina) == CELULAR
