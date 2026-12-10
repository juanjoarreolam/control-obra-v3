"""El pedido nuevo por lote y partida en Chromium (fixture `navegador`, spec #745, ticket #748):
elegir un lote en la tabla de lotes, que deja solo sus partidas sin perder lo escrito en los demás;
la cantidad de cada lote y la de «Todos los lotes», que siguen lo escrito; el «Total», que rellena
las partidas en el orden del reparto; el campo rechazado en un lote escondido; y el ancho en el
celular. Y, del ticket #768, que lo escrito se lee como el servidor («1e1» vale 10), que el importe
y el «Total con IVA» en vivo redondean cada renglón de pedido al centavo exacto y que escribir el
«Total» recalcula la lista y la barra a lo más dos veces.

El caso base es `cemento_en_dos_requisiciones`: R-1, la más antigua, pide cemento 4 bultos en Muros
E1 y 6 en Muros E2; R-2 pide cemento 2 en Cimentación E1, 1 en Muros E1, 2 en Muros E2 y 3 en Muros
E3. Los lotes suman 7, 8 y 3; todo, 18. El orden del reparto es R-1 Muros E1 (4), R-1 Muros E2 (6),
R-2 Cimentación E1 (2), R-2 Muros E1 (1), R-2 Muros E2 (2) y R-2 Muros E3 (3). Cemex cotiza el
cemento a $195 el bulto. La lista va por clave: la arena primero."""

import re
from decimal import Decimal as D
from urllib.parse import parse_qs, parse_qsl

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import cotizaciones, empresas, proveedores
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import (
    arboleda,
    cantidad_en_el_pedido_nuevo,
    cemento_en_dos_requisiciones,
    clave_en_el_pedido_nuevo,
    requisitar,
)
from obras.tests.utiles import crear_administrador
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

E1, E2, E3 = "Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"


@pytest.fixture
def caso():
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_dos_requisiciones(g, cemex)
    ruta = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    return g, ruta


def _al_cemento(pagina):
    """Abre el cemento en la lista y da su detalle."""
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    return pagina.locator("[data-de-insumo]").filter(has_text="Cemento gris")


def _del_campo(g, partida) -> str:
    """El selector del campo del cemento en `partida`, por su lugar."""
    return f"input[name={cantidad_en_el_pedido_nuevo(g.insumo('MAT-CEM'), partida)}]"


def _campo(g, cemento, partida):
    return cemento.locator(_del_campo(g, partida))


def _lote(cemento, nombre: str):
    """El renglón de la tabla de lotes del cemento que se llama `nombre`."""
    return cemento.locator("[data-lotes] tr[data-lote]").filter(
        has=cemento.page.get_by_role("link", name=nombre, exact=True)
    )


def _partidas_a_la_vista(cemento) -> list[str]:
    """Las partidas de la tabla de partidas que se ven, cada una como «partida · lote» (su campo
    lo dice para el lector de pantalla)."""
    return [
        campo.get_attribute("aria-label")
        for campo in cemento.locator("[data-partidas] input[name^=cantidad]:visible").all()
    ]


# Elegir un lote.


def test_el_insumo_abre_en_todos_los_lotes_con_sus_partidas_agrupadas(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)

    cemento = _al_cemento(pagina)

    assert _partidas_a_la_vista(cemento) == [
        f"Cimentación · {E1} (bulto)",
        f"Muros · {E1} (bulto)",
        f"Muros · {E2} (bulto)",
        f"Muros · {E3} (bulto)",
    ]
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(3)
    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    expect(cemento.locator('[data-lotes] tr[aria-current="true"]')).to_have_count(1)


def _elegir(cemento, nombre: str) -> None:
    cemento.locator("[data-lotes]").get_by_role("link", name=nombre, exact=True).click()


def _crear(pagina) -> None:
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    pagina.get_by_role("button", name="Crear pedido").click()
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))


def _cemento_pedido(g) -> list[tuple[str, str, D]]:
    """Lo que el pedido guardó del cemento, renglón por renglón: (requisición, partida,
    cantidad)."""
    return sorted(
        (
            f"R-{r.renglon_de_requisicion.requisicion.numero}",
            str(r.renglon_de_requisicion.partida),
            r.cantidad,
        )
        for r in Pedido.objects.get().renglones.filter(
            renglon_de_requisicion__insumo=g.insumo("MAT-CEM")
        )
    )


def _de(folio: int, partida, cantidad: str) -> tuple[str, str, D]:
    return (f"R-{folio}", str(partida), D(cantidad))


def test_tocar_un_lote_deja_solo_sus_partidas_y_todos_los_lotes_las_regresa(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    encabezado = cemento.locator("[data-partidas] thead th").first
    expect(encabezado).to_have_text("Partida")

    _elegir(cemento, E1)

    assert _partidas_a_la_vista(cemento) == [f"Cimentación · {E1} (bulto)", f"Muros · {E1} (bulto)"]
    expect(encabezado).to_have_text(f"Partida · {E1}")
    expect(_lote(cemento, E1)).to_have_attribute("aria-current", "true")
    expect(cemento.locator('[data-lotes] tr[aria-current="true"]')).to_have_count(1)
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(0)

    _elegir(cemento, "Todos los lotes")

    assert len(_partidas_a_la_vista(cemento)) == 4
    expect(encabezado).to_have_text("Partida")
    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    expect(cemento.locator("[data-partidas] [data-banda]:visible")).to_have_count(3)


def test_lo_escrito_en_un_lote_escondido_se_conserva_y_viaja(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    muros_e1 = _campo(g, cemento, g.muros(1))
    muros_e1.fill("3")

    _elegir(cemento, E2)
    expect(muros_e1).to_be_hidden()
    _campo(g, cemento, g.muros(2)).fill("7")
    _crear(pagina)

    assert _cemento_pedido(g) == sorted(
        [
            _de(1, g.muros(1), "3"),
            _de(1, g.muros(2), "6"),
            _de(2, g.muros(2), "1"),
            _de(2, g.cimentacion(1), "2"),
            _de(2, g.muros(3), "3"),
        ]
    )
    assert sum(c for _, _, c in _cemento_pedido(g)) == D("15")


# Las sumas en vivo de la tabla de lotes.


def _cantidades(cemento) -> dict[str, str]:
    """Lo que dice la columna «Cantidad» de cada renglón de la tabla de lotes."""
    return {
        lote: _lote(cemento, lote).locator("[data-cantidad]").inner_text()
        for lote in ("Todos los lotes", E1, E2, E3)
    }


def _por_pedir(cemento) -> dict[str, str]:
    return {
        lote: _lote(cemento, lote).locator("[data-por-pedir]").inner_text()
        for lote in ("Todos los lotes", E1, E2, E3)
    }


def test_la_cantidad_de_cada_lote_y_la_de_todos_siguen_lo_escrito(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)

    _campo(g, cemento, g.muros(1)).fill("3")

    expect(_lote(cemento, E1).locator("[data-cantidad]")).to_have_text("5 bulto")
    assert _cantidades(cemento) == {
        "Todos los lotes": "16 bulto",
        E1: "5 bulto",
        E2: "8 bulto",
        E3: "3 bulto",
    }
    assert _por_pedir(cemento) == {
        "Todos los lotes": "18 bulto",
        E1: "7 bulto",
        E2: "8 bulto",
        E3: "3 bulto",
    }


def test_borrar_la_partida_del_lote_elegido_deja_el_lote_en_cero(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _elegir(cemento, E2)

    _campo(g, cemento, g.muros(2)).fill("")

    expect(_lote(cemento, E2).locator("[data-cantidad]")).to_have_text("0 bulto")
    expect(_lote(cemento, "Todos los lotes").locator("[data-cantidad]")).to_have_text("10 bulto")
    expect(_lote(cemento, E1).locator("[data-cantidad]")).to_have_text("7 bulto")


# El «Total», en el orden del reparto.


def _total(cemento):
    return cemento.locator("[data-total-a-pedir] input")


def _valores(g, cemento) -> dict[str, str]:
    """Lo que dicen los campos de las cuatro partidas del cemento."""
    return {
        "Cimentación E1": _campo(g, cemento, g.cimentacion(1)).input_value(),
        "Muros E1": _campo(g, cemento, g.muros(1)).input_value(),
        "Muros E2": _campo(g, cemento, g.muros(2)).input_value(),
        "Muros E3": _campo(g, cemento, g.muros(3)).input_value(),
    }


def test_el_total_rellena_las_partidas_en_el_orden_del_reparto(navegador, caso):
    # En el orden de la pantalla serían Cimentación 2, Muros E1 5 y Muros E2 2.
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)

    _total(cemento).fill("9")

    expect(_campo(g, cemento, g.muros(1))).to_have_value("4")
    assert _valores(g, cemento) == {
        "Cimentación E1": "0",
        "Muros E1": "4",
        "Muros E2": "5",
        "Muros E3": "0",
    }
    assert _cantidades(cemento) == {
        "Todos los lotes": "9 bulto",
        E1: "4 bulto",
        E2: "5 bulto",
        E3: "0 bulto",
    }


def test_el_total_rellenado_crea_lo_mismo_que_sin_javascript(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)

    _total(cemento).fill("11")

    expect(_campo(g, cemento, g.cimentacion(1))).to_have_value("1")
    assert _valores(g, cemento) == {
        "Cimentación E1": "1",
        "Muros E1": "4",
        "Muros E2": "6",
        "Muros E3": "0",
    }
    _crear(pagina)
    assert _cemento_pedido(g) == sorted(
        [
            _de(1, g.muros(1), "4"),
            _de(1, g.muros(2), "6"),
            _de(2, g.cimentacion(1), "1"),
        ]
    )


def test_al_enviar_no_viajan_las_partidas_en_cero_ni_el_total_que_dice_lo_mismo(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _total(cemento).fill("9")
    expect(_campo(g, cemento, g.muros(2))).to_have_value("5")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()

    enviado = parse_qs(peticion.value.post_data)
    del_cemento = {
        nombre: enviado.get(nombre)
        for nombre in (
            _del_campo(g, partida).removeprefix("input[name=").removesuffix("]")
            for partida in (g.cimentacion(1), g.muros(1), g.muros(2), g.muros(3))
        )
    }
    assert list(del_cemento.values()) == [None, ["4"], ["5"], None]
    assert [c for c in enviado if c.startswith("total-")] == []
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))


def test_el_maximo_del_total_pide_todo_lo_de_cada_partida(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _total(cemento).fill("9")
    expect(_campo(g, cemento, g.muros(2))).to_have_value("5")

    cemento.locator("[data-total-a-pedir]").get_by_role("button", name="Máx").click()

    expect(_total(cemento)).to_have_value("18")
    assert _valores(g, cemento) == {
        "Cimentación E1": "2",
        "Muros E1": "5",
        "Muros E2": "8",
        "Muros E3": "3",
    }


def test_cambiar_una_partida_pone_en_el_total_lo_que_suman(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    expect(_total(cemento)).to_have_value("18")

    _campo(g, cemento, g.muros(2)).fill("7")

    expect(_total(cemento)).to_have_value("17")


# Un campo rechazado en un lote escondido.


def test_un_campo_que_no_vale_en_un_lote_escondido_regresa_a_todos_los_lotes(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    cemento = _al_cemento(pagina)
    muros_e1 = _campo(g, cemento, g.muros(1))
    muros_e1.fill("-1")
    _elegir(cemento, E2)
    expect(muros_e1).to_be_hidden()

    pagina.get_by_role("button", name="Crear pedido").click()

    expect(muros_e1).to_be_visible()
    expect(muros_e1).to_be_focused()
    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    assert len(_partidas_a_la_vista(cemento)) == 4
    assert not Pedido.objects.exists()


def test_con_una_cantidad_que_vale_en_el_lote_escondido_el_mismo_envio_crea_el_pedido(
    navegador, caso
):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    muros_e1 = _campo(g, cemento, g.muros(1))
    muros_e1.fill("3")
    _elegir(cemento, E2)
    expect(muros_e1).to_be_hidden()

    _crear(pagina)

    assert _de(1, g.muros(1), "3") in _cemento_pedido(g)


# En el celular.


def _en_la_pantalla(elemento) -> bool:
    """¿La caja del elemento queda dentro del ancho de la pantalla del celular? La tabla de partidas
    se apila de orilla a orilla de la pantalla, más allá del detalle del insumo."""
    caja = elemento.bounding_box()
    return caja is not None and caja["x"] >= -0.5 and caja["x"] + caja["width"] <= CELULAR + 0.5


@pytest.mark.parametrize("lote", ["Todos los lotes", E1])
def test_en_el_celular_las_dos_tablas_caben(navegador, caso, lote):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    cemento = _al_cemento(pagina)
    _elegir(cemento, lote)
    expect(_lote(cemento, lote)).to_have_attribute("aria-current", "true")

    for tabla in ("[data-lotes] table", "[data-partidas] table"):
        assert _en_la_pantalla(cemento.locator(tabla)), tabla
    renglon = cemento.locator("[data-partidas] [data-campo-del-pedido]").filter(
        has=pagina.locator(_del_campo(g, g.muros(1)))
    )
    maximo = renglon.get_by_role("button", name="Máx")
    # Control: con JavaScript, el «Máx» de la partida se ve.
    expect(maximo).to_be_visible()
    assert dentro_de(_campo(g, cemento, g.muros(1)), renglon)
    assert dentro_de(maximo, renglon)
    assert _en_la_pantalla(renglon)
    assert ancho_de_la_pagina(pagina) <= CELULAR


# El importe y el total con IVA en vivo: cada renglón al centavo, como el pedido.


@pytest.fixture
def a_3_33():
    """R-1 y R-2 piden cada una 1.5 bultos de cemento en Muros E1; Cemex lo cotiza a $3.33."""
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    requisitar(g, (g.muros(1), "MAT-CEM", "1.5"))
    requisitar(g, (g.muros(1), "MAT-CEM", "1.5"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("3.33"))])
    return g, reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"


def test_el_importe_y_el_total_en_vivo_redondean_cada_requisicion_como_el_pedido(navegador, a_3_33):
    g, ruta = a_3_33
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    importe = (
        pagina.locator("[data-insumos] [data-insumo]")
        .filter(has_text="Cemento gris")
        .locator("[data-importe]")
    )
    total = pagina.locator("[data-total-del-pedido] [data-total]")
    cemento = _al_cemento(pagina)

    _campo(g, cemento, g.muros(1)).fill("2")

    # 1.5 de la R-1 (4.995: 5.00) y 0.5 de la R-2 (1.665: 1.67), con IVA 0.80 y 0.27. En una sola
    # cuenta serían 2 × 3.33 = 6.66 y 7.73.
    expect(importe).to_have_text("$6.67")
    expect(total).to_have_text("$7.74")
    _crear(pagina)
    assert Pedido.objects.get().total == D("7.74")


# Lo que la revisión halló sin vigilar.


def test_lo_que_el_total_pide_de_mas_no_carga_ninguna_partida(navegador, caso):
    """Spec #78: el total por encima del «Máx» se queda como se escribió y cada partida en lo suyo;
    lo de más, el excedente, lo reparte el servidor en proporción."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _total(cemento).fill("9")
    expect(_campo(g, cemento, g.muros(2))).to_have_value("5")

    _total(cemento).fill("20")

    # 18 por pedir: cada partida en todo lo suyo, y Muros E3 no recibe los 2 de más.
    expect(_campo(g, cemento, g.muros(3))).to_have_value("3")
    expect(_total(cemento)).to_have_value("20")
    expect(cemento.locator("[data-motivo-del-excedente]")).to_be_visible()
    assert _valores(g, cemento) == {
        "Cimentación E1": "2",
        "Muros E1": "5",
        "Muros E2": "8",
        "Muros E3": "3",
    }


def test_tocar_un_lote_con_una_tecla_lo_deja_al_navegador(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)

    cemento.locator("[data-lotes]").get_by_role("link", name=E1, exact=True).click(
        modifiers=["Control"]
    )

    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    assert len(_partidas_a_la_vista(cemento)) == 4
    # Control: el clic simple sí lo elige.
    _elegir(cemento, E1)
    expect(_lote(cemento, E1)).to_have_attribute("aria-current", "true")


def test_el_maximo_de_una_partida_de_dos_requisiciones_pide_lo_de_las_dos(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    muros_e1 = _campo(g, cemento, g.muros(1))
    muros_e1.fill("0")
    expect(_lote(cemento, E1).locator("[data-cantidad]")).to_have_text("2 bulto")
    renglon = cemento.locator("[data-partidas] [data-campo-del-pedido]").filter(
        has=pagina.locator(_del_campo(g, g.muros(1)))
    )

    renglon.get_by_role("button", name="Máx").click()

    # 4 de la R-1 y 1 de la R-2.
    expect(muros_e1).to_have_value("5")
    expect(_lote(cemento, E1).locator("[data-cantidad]")).to_have_text("7 bulto")


def test_un_campo_que_no_vale_en_un_lote_escondido_de_un_insumo_escondido_se_muestra(
    navegador, caso
):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    cemento = _al_cemento(pagina)
    muros_e1 = _campo(g, cemento, g.muros(1))
    muros_e1.fill("-1")
    _elegir(cemento, E2)
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Arena").click()
    expect(cemento).to_be_hidden()

    pagina.get_by_role("button", name="Crear pedido").click()

    expect(muros_e1).to_be_visible()
    expect(muros_e1).to_be_focused()
    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    assert not Pedido.objects.exists()


def test_un_envio_con_error_regresa_en_todos_los_lotes_con_lo_escrito(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    cemento = _al_cemento(pagina)
    # Más de lo por pedir: el navegador lo deja ir y lo rechaza el servidor.
    _campo(g, cemento, g.muros(1)).fill("5.01")
    _elegir(cemento, E2)

    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Crear pedido").click()

    expect(cemento.locator("[data-error-del-campo]")).to_contain_text(
        "Rebasa lo por pedir: 5 bulto."
    )
    expect(_lote(cemento, "Todos los lotes")).to_have_attribute("aria-current", "true")
    assert len(_partidas_a_la_vista(cemento)) == 4
    expect(_campo(g, cemento, g.muros(1))).to_have_value("5.01")
    assert not Pedido.objects.exists()


def _junto_al_nombre(detalle) -> bool:
    """¿Los folios del encabezado del insumo van junto a su nombre, en su misma línea?"""
    nombre = detalle.locator("[data-encabezado-del-insumo] h3").bounding_box()
    folios = detalle.locator("[data-folios-del-insumo]").bounding_box()
    hueco = folios["x"] - (nombre["x"] + nombre["width"])
    return (
        0 <= hueco <= 17
        and abs((folios["y"] + folios["height"] / 2) - (nombre["y"] + nombre["height"] / 2)) < 8
    )


def test_en_el_celular_los_folios_van_junto_al_nombre_del_insumo(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    cemento = _al_cemento(pagina)
    expect(cemento.locator("[data-folios-del-insumo]")).to_have_text("R-1, R-2")

    assert _junto_al_nombre(cemento)


# Lo escrito, leído como el servidor (ticket #768): con punto y exponente, como un `Decimal`.


def _en_la_lista(pagina):
    """La cantidad («17 bulto») y el importe del cemento en la lista de los insumos."""
    renglon = pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris")
    return renglon.locator("[data-total-del-insumo]"), renglon.locator("[data-importe]")


def _barra(pagina):
    """El «Total con IVA» de la barra de envío."""
    return pagina.locator("[data-total-del-pedido] [data-total]")


def test_1e0_en_una_partida_vale_1_en_la_lista_los_lotes_el_total_y_la_barra(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    cantidad, importe = _en_la_lista(pagina)

    _campo(g, cemento, g.cimentacion(1)).fill("1e0")

    # Hoy, «1e0» cuenta como nada: la lista dice 16 y Entrega de Edificio 1, 5.
    expect(cantidad).to_have_text("17 bulto")
    expect(importe).to_have_text("$3,315.00")
    assert _cantidades(cemento) == {
        "Todos los lotes": "17 bulto",
        E1: "6 bulto",
        E2: "8 bulto",
        E3: "3 bulto",
    }
    expect(_total(cemento)).to_have_value("17")
    expect(_barra(pagina)).to_have_text("$4,395.24")


@pytest.mark.parametrize("escrito", ["1e1", "10"])
def test_1e1_en_el_total_rellena_las_partidas_como_10(navegador, caso, escrito):
    """Con «10», el control: lo mismo."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    cantidad, importe = _en_la_lista(pagina)

    _total(cemento).fill(escrito)

    # Hoy, con «1e1» las partidas no se rellenan y la lista sigue en 18 bulto y $3,510.00.
    expect(_campo(g, cemento, g.muros(1))).to_have_value("4")
    assert _valores(g, cemento) == {
        "Cimentación E1": "0",
        "Muros E1": "4",
        "Muros E2": "6",
        "Muros E3": "0",
    }
    assert _cantidades(cemento) == {
        "Todos los lotes": "10 bulto",
        E1: "4 bulto",
        E2: "6 bulto",
        E3: "0 bulto",
    }
    expect(cantidad).to_have_text("10 bulto")
    expect(importe).to_have_text("$1,950.00")
    expect(_barra(pagina)).to_have_text("$2,811.84")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()
    # El «Total» dice lo mismo que sus partidas: no viaja.
    assert [c for c in parse_qs(peticion.value.post_data) if c.startswith("total-")] == []
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert _cemento_pedido(g) == sorted([_de(1, g.muros(1), "4"), _de(1, g.muros(2), "6")])


@pytest.mark.parametrize("escrito", ["0e0", ""])
def test_lo_que_vale_cero_no_viaja(navegador, caso, settings, escrito):
    """Con Muros E3 vacío (el control) viajan 18 campos: el del CSRF, el token, la empresa, el uso
    del CFDI, las condiciones, el motivo de autorización y el ajuste de IVA; el IVA y el SKU (spec
    #86, aunque vaya vacío) de los 3 insumos; y las 5 partidas con cantidad (3 del cemento, la
    arena y los guantes). Los «Total» que dicen lo mismo que sus partidas y el motivo del excedente
    vacío (spec #78) no viajan. Con el tope en 18, un campo más sería «Bad Request (400)»: hoy
    «0e0» viaja."""
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 18
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _campo(g, cemento, g.muros(3)).fill(escrito)
    expect(_total(cemento)).to_have_value("15")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()

    enviado = parse_qsl(peticion.value.post_data, keep_blank_values=True)
    assert len(enviado) == 18, [nombre for nombre, _ in enviado]
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert _cemento_pedido(g) == sorted(
        [
            _de(1, g.muros(1), "4"),
            _de(1, g.muros(2), "6"),
            _de(2, g.cimentacion(1), "2"),
            _de(2, g.muros(1), "1"),
            _de(2, g.muros(2), "2"),
        ]
    )


def test_el_pedido_nuevo_lee_lo_escrito_como_su_campo_decimal(navegador, caso):
    """`cantidadNoNegativa` (static/js/cantidad-escrita.js), con que leen los tres scripts del
    pedido nuevo, lee como su campo decimal de Django: con punto, signo y exponente; sin la coma de
    miles, que ese campo no quita, y sin lo negativo. Control: `cantidadEscrita`, la regla de
    «Agregar por insumo», sí lee «1,500»."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    textos = ["1e1", "+5", " 2.5 ", "0e0", "1,500", "-1", "abc", ""]

    leidos = pagina.evaluate(
        "(textos) => textos.map((t) => { const c = window.cantidadNoNegativa(t); return c && "
        "c.numero; })",
        textos,
    )

    assert leidos == [10, 5, 2.5, 0, None, None, None, None]
    assert pagina.evaluate("() => window.cantidadEscrita('1,500').numero") == 1500


# El «Total» que dice lo mismo que sus partidas, a la cifra exacta, no viaja.


def _en_decimas(g, cemento) -> None:
    """Deja el cemento en 0.1 en Cimentación E1 y 0.2 en Muros E1, y lo demás en cero: sumadas en
    flotante dan 0.30000000000000004, y el «Total» dice 0.3."""
    for partida, escrito in (
        (g.cimentacion(1), "0.1"),
        (g.muros(1), "0.2"),
        (g.muros(2), "0"),
        (g.muros(3), "0"),
    ):
        _campo(g, cemento, partida).fill(escrito)
    expect(_total(cemento)).to_have_value("0.3")


def _al_crear(pagina):
    """Toca «Crear pedido» y da la petición que viaja."""
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()
    return peticion.value


def _totales(peticion) -> dict[str, list[str]]:
    """Los «Total» que viajaron en la petición."""
    enviado = parse_qs(peticion.post_data)
    return {campo: valor for campo, valor in enviado.items() if campo.startswith("total-")}


def test_el_total_que_dice_lo_que_suman_sus_partidas_no_viaja_aunque_en_flotante_no_cuadren(
    navegador, caso
):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _en_decimas(g, cemento)

    peticion = _al_crear(pagina)

    assert _totales(peticion) == {}
    # Control: las dos partidas sí viajan, con lo escrito.
    enviado = parse_qs(peticion.post_data)
    del_cemento = [
        enviado.get(_del_campo(g, partida).removeprefix("input[name=").removesuffix("]"))
        for partida in (g.cimentacion(1), g.muros(1), g.muros(2), g.muros(3))
    ]
    assert del_cemento == [["0.1"], ["0.2"], None, None]
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert _cemento_pedido(g) == sorted(
        [_de(2, g.cimentacion(1), "0.1"), _de(1, g.muros(1), "0.2")]
    )


def test_el_total_que_difiere_de_sus_partidas_donde_el_flotante_ya_no_distingue_si_viaja(
    navegador, caso
):
    """«A la cifra exacta»: 0.30000000000000001 es en flotante el mismo número que 0.3, y no dice
    lo que suman 0.1 y 0.2. Viaja, y lo juzga el servidor."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    _en_decimas(g, cemento)
    _total(cemento).fill("0.30000000000000001")
    # Para el reparto es el mismo total: no rellena nada.
    assert _valores(g, cemento) == {
        "Cimentación E1": "0.1",
        "Muros E1": "0.2",
        "Muros E2": "0",
        "Muros E3": "0",
    }

    peticion = _al_crear(pagina)

    del_cemento = f"total-{clave_en_el_pedido_nuevo(g.insumo('MAT-CEM'))}"
    assert _totales(peticion) == {del_cemento: ["0.30000000000000001"]}
    assert peticion.response().status == 200  # regresa con el error de su «Total»
    assert not Pedido.objects.exists()


# El importe y el «Total con IVA» en vivo, al centavo exacto (ticket #768).


@pytest.fixture
def en_tarima():
    """Una requisición pide 5 bultos de cemento en Muros E1 y 17 en Muros E2; Cemex lo cotiza en
    tarima de 6 bultos a $2.25 la tarima. El pedido nuevo los propone en 0.8333333333 y
    2.8333333333 tarima: 1.874999999925 y 6.374999999925, al centavo $1.87 y $6.37, con IVA $0.30
    y $1.02."""
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    requisitar(g, (g.muros(1), "MAT-CEM", "5"), (g.muros(2), "MAT-CEM", "17"))
    tarima = unidades.definir(g.compras, g.insumo("MAT-CEM"), "tarima", D("6"))
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("2.25"), tarima)]
    )
    return g, reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"


def test_al_abrir_el_importe_y_la_barra_dicen_lo_que_pinto_el_servidor(navegador, en_tarima):
    g, ruta = en_tarima
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _, importe = _en_la_lista(pagina)
    expect(_campo(g, _al_cemento(pagina), g.muros(2))).to_have_value("2.8333333333")

    # Hoy, $8.26 y $9.58: el épsilon sube cada renglón un centavo.
    expect(importe).to_have_text("$8.24")
    expect(_barra(pagina)).to_have_text("$9.56")


def test_el_importe_y_la_barra_en_vivo_dicen_lo_que_dira_el_pedido(navegador, en_tarima):
    g, ruta = en_tarima
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _, importe = _en_la_lista(pagina)
    cemento = _al_cemento(pagina)

    _campo(g, cemento, g.muros(2)).fill("1.8333333333")

    # 4.124999999925: $4.12, con IVA $0.66. Hoy, $6.01 y $6.97; con una sola cuenta por insumo
    # serían $6.00 y $6.96.
    expect(importe).to_have_text("$5.99")
    expect(_barra(pagina)).to_have_text("$6.95")
    _crear(pagina)
    assert Pedido.objects.get().total == D("6.95")


# Escribir el «Total» recalcula la pantalla a lo más dos veces por tecla (ticket #768).


def _vigilar(pagina) -> None:
    """Desde aquí, cuenta cada vez que se escriben la cantidad del cemento en la lista y la cifra
    de la barra."""
    pagina.evaluate(
        """() => {
            const renglon = [...document.querySelectorAll("[data-insumos] [data-insumo]")].find(
                (a) => a.textContent.includes("Cemento gris")
            );
            const vigilados = {
                lista: renglon.querySelector("[data-cantidad-del-insumo]"),
                barra: document.querySelector("[data-total-del-pedido] [data-total]"),
            };
            window.cambios = {};
            window.vigias = [];
            Object.entries(vigilados).forEach(([clave, elemento]) => {
                window.cambios[clave] = 0;
                const vigia = new MutationObserver((registros) => {
                    window.cambios[clave] += registros.length;
                });
                vigia.observe(elemento, { childList: true, characterData: true, subtree: true });
                window.vigias.push([clave, vigia]);
            });
        }"""
    )


def _cambios(pagina) -> dict[str, int]:
    return pagina.evaluate(
        """() => {
            window.vigias.forEach(([clave, vigia]) => {
                window.cambios[clave] += vigia.takeRecords().length;
            });
            return window.cambios;
        }"""
    )


def test_escribir_el_total_recalcula_la_lista_y_la_barra_a_lo_mas_dos_veces(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    cantidad, _ = _en_la_lista(pagina)
    _vigilar(pagina)

    _total(cemento).fill("9")

    expect(_barra(pagina)).to_have_text("$2,585.64")
    expect(cantidad).to_have_text("9 bulto")
    assert _valores(g, cemento) == {
        "Cimentación E1": "0",
        "Muros E1": "4",
        "Muros E2": "5",
        "Muros E3": "0",
    }
    # Hoy, cinco cada una: la tecla y cada partida que se rellena.
    cambios = _cambios(pagina)
    assert 1 <= cambios["lista"] <= 2, cambios
    assert 1 <= cambios["barra"] <= 2, cambios


def test_el_maximo_del_total_recalcula_la_lista_y_la_barra_a_lo_mas_dos_veces(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    cantidad, _ = _en_la_lista(pagina)
    _total(cemento).fill("9")
    expect(_campo(g, cemento, g.muros(2))).to_have_value("5")
    _vigilar(pagina)

    cemento.locator("[data-total-a-pedir]").get_by_role("button", name="Máx").click()

    expect(_total(cemento)).to_have_value("18")
    assert _valores(g, cemento) == {
        "Cimentación E1": "2",
        "Muros E1": "5",
        "Muros E2": "8",
        "Muros E3": "3",
    }
    expect(cantidad).to_have_text("18 bulto")
    cambios = _cambios(pagina)
    assert 1 <= cambios["lista"] <= 2, cambios
    assert 1 <= cambios["barra"] <= 2, cambios


def test_el_total_escribe_y_avisa_solo_las_partidas_que_cambian(navegador, caso):
    """De 18 a 17 el reparto solo le quita a la R-2 en Muros E3, el último renglón: las otras tres
    partidas dicen lo mismo y no avisan."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    pagina.evaluate(
        """() => {
            window.avisados = [];
            document.querySelector("[data-pedido-por-insumo]").closest("form").addEventListener(
                "input", (evento) => window.avisados.push(evento.target.name), true
            );
        }"""
    )

    _total(cemento).fill("17")

    expect(_campo(g, cemento, g.muros(3))).to_have_value("2")
    assert _valores(g, cemento) == {
        "Cimentación E1": "2",
        "Muros E1": "5",
        "Muros E2": "8",
        "Muros E3": "2",
    }
    assert pagina.evaluate("() => window.avisados") == [
        _total(cemento).get_attribute("name"),
        cantidad_en_el_pedido_nuevo(g.insumo("MAT-CEM"), g.muros(3)),
    ]


def test_escribir_una_partida_recalcula_la_lista_a_lo_mas_dos_veces(navegador, caso):
    """El control: como hoy."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    cantidad, _ = _en_la_lista(pagina)
    _vigilar(pagina)

    _campo(g, cemento, g.muros(1)).fill("3")

    expect(cantidad).to_have_text("16 bulto")
    assert 1 <= _cambios(pagina)["lista"] <= 2


def test_justo_al_escribir_el_total_la_tabla_de_lotes_ya_lo_dice(navegador, caso):
    """Sin esperar: las cifras quedan pintadas al terminar la tecla, no en el cuadro siguiente."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)

    _total(cemento).fill("9")

    assert _cantidades(cemento) == {
        "Todos los lotes": "9 bulto",
        E1: "4 bulto",
        E2: "5 bulto",
        E3: "0 bulto",
    }
