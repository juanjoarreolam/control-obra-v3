"""El pedido nuevo por insumo en Chromium (fixture `navegador`, ticket #669): el cambio de insumo
en la lista, que muestra uno a la vez sin perder lo escrito; la lista y el total con IVA que siguen
lo escrito; y, en el celular, la lista y el detalle apilados.

El caso base de la spec #667 (`cemento_en_tres_lotes`): arena 0.8 m3 (R-2, Muros E1) y cemento
gris 4, 6 y 5 bultos (R-1 E1, R-1 E2, R-2 E3), a $380 y $195 con Cemex. La lista va por clave: la
arena primero."""

import re
from decimal import Decimal as D
from urllib.parse import parse_qs

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import empresas, proveedores
from compras.models import Pedido, RenglonDeRequisicion
from compras.tests.test_por_insumo_en_navegador import _a_la_vista, _filtrar
from compras.tests.utiles import (
    arboleda,
    cantidad_en_el_pedido_nuevo,
    cemento_en_a_y_b,
    cemento_en_tres_lotes,
    constructora_robledo,
)
from obras.tests.utiles import crear_administrador
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def caso():
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    cemento_en_tres_lotes(g, cemex)
    ruta = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    return g, ruta


def _renglon(g, folio: int, edificio: int, clave: str) -> RenglonDeRequisicion:
    return RenglonDeRequisicion.objects.get(
        requisicion__numero=folio, partida=g.muros(edificio), insumo=g.insumo(clave)
    )


def _seccion(pagina, nombre: str):
    return pagina.locator("[data-de-insumo]").filter(has_text=nombre)


def _en_la_lista(pagina, nombre: str):
    return pagina.locator("[data-insumos] [data-insumo]").filter(has_text=nombre)


def test_se_ve_un_insumo_a_la_vez_y_al_cambiar_lo_escrito_se_queda(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    arena, cemento = _seccion(pagina, "Arena"), _seccion(pagina, "Cemento gris")
    expect(arena).to_be_visible()
    expect(cemento).to_be_hidden()
    expect(_en_la_lista(pagina, "Arena")).to_have_attribute("aria-current", "true")

    arena.locator("input[name^=cantidad]").fill("0.5")
    _en_la_lista(pagina, "Cemento gris").click()

    expect(cemento).to_be_visible()
    expect(arena).to_be_hidden()
    expect(_en_la_lista(pagina, "Cemento gris")).to_have_attribute("aria-current", "true")
    expect(cemento.locator("[data-campo-del-pedido]")).to_have_count(3)
    _en_la_lista(pagina, "Arena").click()
    expect(arena.locator("input[name^=cantidad]")).to_have_value("0.5")


def test_la_lista_y_el_total_con_iva_siguen_lo_escrito(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total = pagina.locator("[data-total-del-pedido] [data-total]")
    expect(total).to_have_text("$3,745.64")
    _en_la_lista(pagina, "Cemento gris").click()
    cemento = _seccion(pagina, "Cemento gris")

    cemento.locator("select[name^=iva]").select_option("8")
    expect(total).to_have_text("$3,511.64")

    e2 = _renglon(g, 1, 2, "MAT-CEM")
    cemento.locator(f"input[name={cantidad_en_el_pedido_nuevo(e2)}]").fill("0")
    en_la_lista = _en_la_lista(pagina, "Cemento gris")
    expect(en_la_lista.locator("[data-cantidad-del-insumo]")).to_have_text("9")
    expect(en_la_lista.locator("[data-importe]")).to_have_text("$1,755.00")
    # 9 × 195 = 1,755 al 8 %, más la arena: 304 al 16 %.
    expect(total).to_have_text("$2,248.04")

    _en_la_lista(pagina, "Arena").click()
    _seccion(pagina, "Arena").get_by_label("Quitar del pedido").check()
    expect(_en_la_lista(pagina, "Arena").locator("[data-fuera-del-pedido]")).to_be_visible()
    expect(en_la_lista.locator("[data-fuera-del-pedido]")).to_be_hidden()
    expect(total).to_have_text("$1,895.40")


def test_la_etiqueta_del_sku_va_arriba_a_550_como_la_del_total(navegador, caso):
    """DESIGN.md «Campos»: «Etiqueta arriba a 550». El campo SKU (spec #86) lleva su etiqueta
    arriba, al peso de la del Total del mismo insumo."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    arena = _seccion(pagina, "Arena")
    etiqueta = arena.locator("[data-sku-del-insumo] label")
    campo = arena.locator("[data-sku-del-insumo] input")

    def peso(elemento) -> str:
        return elemento.evaluate("e => getComputedStyle(e).fontWeight")

    assert peso(etiqueta) == "550"
    assert peso(arena.locator("[data-total-a-pedir] .en-linea > label")) == "550"
    de_la_etiqueta, del_campo = etiqueta.bounding_box(), campo.bounding_box()
    assert de_la_etiqueta["y"] + de_la_etiqueta["height"] <= del_campo["y"]


def test_con_javascript_el_lote_en_cero_tampoco_se_pide(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _en_la_lista(pagina, "Cemento gris").click()
    e2 = _renglon(g, 1, 2, "MAT-CEM")
    campo = f"input[name={cantidad_en_el_pedido_nuevo(e2)}]"
    _seccion(pagina, "Cemento gris").locator(campo).fill("0")

    pagina.get_by_role("button", name="Crear pedido").click()

    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    pedido = Pedido.objects.get()
    assert sorted(
        (r.renglon_de_requisicion.partida_id, r.cantidad) for r in pedido.renglones.all()
    ) == sorted([(g.muros(1).pk, D("4")), (g.muros(3).pk, D("5")), (g.muros(1).pk, D("0.8"))])
    e2.refresh_from_db()
    assert e2.por_pedir == D("6")


def test_al_enviar_el_total_que_dice_lo_mismo_que_sus_lotes_no_viaja(navegador, caso):
    # Sin él mandan los lotes, igual que con él: así caben más insumos en un envío.
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()

    enviado = parse_qs(peticion.value.post_data)
    assert [c for c in enviado if c.startswith("total-")] == []
    assert len([c for c in enviado if c.startswith("iva-")]) == 2
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert Pedido.objects.get().renglones.count() == 4


def test_un_campo_que_no_vale_en_un_insumo_oculto_muestra_su_insumo_al_enviar(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    arena = _seccion(pagina, "Arena")
    campo = arena.locator("input[name^=cantidad]")
    campo.fill("-1")
    _en_la_lista(pagina, "Cemento gris").click()
    expect(arena).to_be_hidden()

    pagina.get_by_role("button", name="Crear pedido").click()

    expect(arena).to_be_visible()
    expect(campo).to_be_focused()
    expect(_en_la_lista(pagina, "Arena")).to_have_attribute("aria-current", "true")
    assert not Pedido.objects.exists()


def test_en_el_celular_la_lista_abre_el_detalle_y_insumos_regresa(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    lista = pagina.locator("[data-insumos]")
    cemento = _seccion(pagina, "Cemento gris")
    expect(lista).to_be_visible()
    expect(pagina.locator("[data-de-insumo]:visible")).to_have_count(0)

    _en_la_lista(pagina, "Cemento gris").click()
    expect(cemento).to_be_visible()
    expect(lista).to_be_hidden()

    cemento.get_by_role("link", name="Insumos").click()
    expect(lista).to_be_visible()
    expect(cemento).to_be_hidden()


def test_elegir_un_insumo_con_el_teclado_lleva_a_sus_campos(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    # Control: al abrir la página nadie se lleva el foco.
    assert pagina.evaluate("document.activeElement === document.body")
    _en_la_lista(pagina, "Arena").focus()

    pagina.keyboard.press("Enter")

    arena = _seccion(pagina, "Arena")
    expect(arena.get_by_role("heading", name="Arena")).to_be_focused()
    # El primer Tab ya es de sus campos, sin pasar por el cemento, que sigue en la lista.
    pagina.keyboard.press("Tab")
    expect(arena.locator("select[name^=iva]")).to_be_focused()


def test_en_el_celular_insumos_regresa_al_renglon_del_que_se_venia(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    _en_la_lista(pagina, "Cemento gris").click()
    cemento = _seccion(pagina, "Cemento gris")
    expect(cemento.get_by_role("heading", name="Cemento gris")).to_be_focused()

    cemento.get_by_role("link", name="Insumos").click()

    expect(_en_la_lista(pagina, "Cemento gris")).to_be_focused()


def test_en_el_celular_el_total_del_insumo_cabe_con_su_maximo(navegador, caso):
    """El renglón del total (ticket #670) va sin partirse: su campo no crece como el de un lote, y
    el «Máx» queda dentro del detalle sin ensanchar la página."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    _en_la_lista(pagina, "Cemento gris").click()
    cemento = _seccion(pagina, "Cemento gris")
    maximo = cemento.locator("[data-total-a-pedir]").get_by_role("button", name="Máx")
    # Control: con JavaScript, el «Máx» del total se ve.
    expect(maximo).to_be_visible()

    assert dentro_de(maximo, cemento)
    assert ancho_de_la_pagina(pagina) <= CELULAR


# ───── El filtro, sin acentos ni mayúsculas ─────


@pytest.fixture
def con_acento(caso):
    g, ruta = caso
    arena = g.insumo("MAT-ARE")
    arena.descripcion = "Arena de río"
    arena.save()
    return g, ruta


@pytest.mark.parametrize(("a_la_vista", "escrito"), [("Arena", "grís"), ("Cemento gris", "RIO")])
def test_el_filtro_no_distingue_acentos_ni_mayusculas(navegador, con_acento, a_la_vista, escrito):
    g, ruta = con_acento
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _en_la_lista(pagina, a_la_vista).click()
    expect(_en_la_lista(pagina, a_la_vista)).to_have_attribute("aria-current", "true")

    _filtrar(pagina, escrito)

    assert _a_la_vista(pagina) == ["Arena de río", "Cemento gris"]
    expect(pagina.locator("[data-ninguno-casa]")).to_be_hidden()


def test_si_ninguno_casa_queda_el_que_esta_a_la_vista_y_lo_dice(navegador, con_acento):
    g, ruta = con_acento
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    _en_la_lista(pagina, "Cemento gris").click()

    _filtrar(pagina, "gruesa")

    assert _a_la_vista(pagina) == ["Cemento gris"]
    ninguno = pagina.locator("[data-insumos] [data-ninguno-casa]")
    expect(ninguno).to_be_visible()
    expect(ninguno).to_have_text("Ningún insumo casa con «gruesa».")


# ───── El total por encima del «Máx»: el excedente del pedido (spec #78, ticket #84) ─────


def cemento_en_a_y_b_para_cemex(a: str = "3", b: str = "1", *, en_ton: bool = False):
    """La Arboleda con el cemento en dos requisiciones (`utiles.cemento_en_a_y_b`): **A**, R-1
    (la más antigua), con `a` por pedir en Muros E1, y **B**, R-2, con `b` en Muros E2; en bulto
    o, con `en_ton`, en TON. Cemex lo cotiza a $195. Da la Arboleda y la ruta de su pedido nuevo
    a Cemex."""
    g = arboleda()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    constructora_robledo()
    cemento_en_a_y_b(g, cemex, a, b, en_ton=en_ton)
    return g, reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"


@pytest.fixture
def a_3_y_1():
    """Cemento en dos requisiciones: **A**, R-1 (la más antigua), 3 bultos en Muros E1, y **B**,
    R-2, 1 bulto en Muros E2. El «Máx» del total es 4. Cemex lo cotiza a $195."""
    return cemento_en_a_y_b_para_cemex()


def _del_cemento(g, pagina):
    """El detalle del cemento, su «Total», el campo de A, el de B y su motivo del excedente."""
    cemento = _seccion(pagina, "Cemento gris")
    expect(cemento).to_be_visible()
    a, b = _renglon(g, 1, 1, "MAT-CEM"), _renglon(g, 2, 2, "MAT-CEM")
    return (
        cemento.locator("[data-total-a-pedir] input"),
        cemento.locator(f"input[name={cantidad_en_el_pedido_nuevo(a)}]"),
        cemento.locator(f"input[name={cantidad_en_el_pedido_nuevo(b)}]"),
        cemento.locator("[data-motivo-del-excedente]"),
    )


def test_escribir_5_con_maximo_4_deja_el_5_y_aparece_el_motivo(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = _del_cemento(g, pagina)
    expect(total).to_have_value("4")
    expect(motivo).to_be_hidden()

    total.fill("5")

    expect(motivo).to_be_visible()
    expect(total).to_have_value("5")
    # Las partidas no pasan de lo suyo: lo de más lo reparte el servidor, en proporción.
    expect(a).to_have_value("3")
    expect(b).to_have_value("1")
    # El total no tiene tope: «Rebasa lo por pedir» es solo de la partida que pasa de lo suyo.
    expect(_seccion(pagina, "Cemento gris").locator("[data-total-a-pedir]")).not_to_contain_text(
        "Rebasa lo por pedir"
    )


def test_escribir_4_con_maximo_4_no_aparece_el_motivo(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = _del_cemento(g, pagina)
    total.fill("5")
    # Control: con 5 sí aparece.
    expect(motivo).to_be_visible()

    total.fill("4")

    expect(motivo).to_be_hidden()
    expect(total).to_have_value("4")
    expect(a).to_have_value("3")
    expect(b).to_have_value("1")


def test_el_total_de_mas_con_su_motivo_crea_el_pedido_con_el_excedente(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, _, _, motivo = _del_cemento(g, pagina)
    total.fill("5")
    motivo.get_by_role("textbox").fill("Se completa la tarima.")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_request(lambda r: r.method == "POST") as peticion:
        pagina.get_by_role("button", name="Crear pedido").click()

    # El total difiere de lo que suman sus partidas (4): viaja y manda.
    enviado = parse_qs(peticion.value.post_data)
    assert [v for c, v in enviado.items() if c.startswith("total-")] == [["5"]]
    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    renglones = sorted(
        (r.renglon_de_requisicion.requisicion.numero, r.cantidad, r.excedente)
        for r in Pedido.objects.get().renglones.all()
    )
    # 1 de más, en proporción a 3 y 1.
    assert renglones == [(1, D("3.75"), D("0.75")), (2, D("1.25"), D("0.25"))]
    assert {r.motivo_del_excedente for r in Pedido.objects.get().renglones.all()} == {
        "Se completa la tarima."
    }


def test_una_partida_por_encima_de_lo_suyo_no_pide_el_motivo(navegador, a_3_y_1):
    """A en 4, con 3 por pedir: el total sube a 5, sobre el «Máx», pero dice lo que suman sus
    partidas. No es excedente: es una partida que rebasa lo suyo, y eso lo rechaza el servidor."""
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, _, motivo = _del_cemento(g, pagina)

    a.fill("4")

    expect(total).to_have_value("5")
    # Control: la partida sí avisa que rebasa lo suyo.
    expect(a.locator("xpath=ancestor::tr").locator("p[data-aviso]")).to_have_text(
        "Rebasa lo por pedir: 3 bulto."
    )
    expect(motivo).to_be_hidden()


def test_al_regresar_con_el_motivo_escrito_y_sin_excedente_el_motivo_se_oculta(navegador, a_3_y_1):
    """Se escribe 5 con su motivo y después A sube a 4 a mano: el total, 5, ya dice lo que suman
    sus partidas. El servidor rechaza la partida de A y la página regresa con el motivo escrito, que
    el servidor deja a la vista: al abrir, el script lo oculta, porque ya no hay excedente."""
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, _, motivo = _del_cemento(g, pagina)
    total.fill("5")
    motivo.get_by_role("textbox").fill("Se completa la tarima.")
    a.fill("4")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Crear pedido").click()

    total, a, _, motivo = _del_cemento(g, pagina)
    # Control: la página es la que regresó con el error de la partida y con lo escrito.
    expect(a.locator("xpath=ancestor::tr").locator("[data-error-del-campo]")).to_contain_text(
        "Rebasa lo por pedir: 3 bulto"
    )
    expect(total).to_have_value("5")
    expect(motivo.get_by_role("textbox", include_hidden=True)).to_have_value(
        "Se completa la tarima."
    )
    expect(motivo).to_be_hidden()
    assert not Pedido.objects.exists()


# Las cifras en vivo cuentan el total escrito con excedente, como las pinta el servidor. 5 bultos a
# $195 son $975.00 y $1,131.00 con IVA; los 4 que suman las partidas, $780.00 y $904.80.


def _cifras(pagina):
    """Del cemento: su cantidad y su importe en la lista, las cantidades de su tabla de lotes
    («Todos los lotes», E1 y E2) y, del pedido, el total con IVA y el aviso del umbral."""
    en_la_lista = _en_la_lista(pagina, "Cemento gris")
    return (
        en_la_lista.locator("[data-cantidad-del-insumo]"),
        en_la_lista.locator("[data-importe]"),
        _seccion(pagina, "Cemento gris").locator("[data-lotes] tr[data-lote] [data-cantidad]"),
        pagina.locator("[data-total-del-pedido] [data-total]"),
        pagina.locator("[data-rebasa-el-umbral]"),
    )


def _con_umbral_de_mil(g) -> None:
    g.obra.umbral_de_autorizacion = D("1000.00")
    g.obra.save()


def test_con_excedente_las_cifras_en_vivo_cuentan_el_total_y_avisan_del_umbral(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    _con_umbral_de_mil(g)
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, _, _, _ = _del_cemento(g, pagina)
    cantidad, importe, lotes, con_iva, aviso = _cifras(pagina)
    por_que = pagina.locator("[name=motivo_de_autorizacion]")
    # Control: con lo por pedir, 4 bultos, el pedido no rebasa el umbral de $1,000.00.
    expect(con_iva).to_have_text("$904.80")
    expect(aviso).to_be_hidden()
    assert not por_que.evaluate("campo => campo.required")

    total.fill("5")

    expect(con_iva).to_have_text("$1,131.00")
    expect(cantidad).to_have_text("5")
    expect(importe).to_have_text("$975.00")
    # Cada lote, con su parte del excedente, en proporción a 3 y 1.
    expect(lotes).to_have_text(["5 bulto", "3.75 bulto", "1.25 bulto"])
    expect(aviso).to_be_visible()
    assert por_que.evaluate("campo => campo.required")


def test_al_regresar_con_excedente_las_cifras_son_las_que_pinto_el_servidor(navegador, a_3_y_1):
    """Se envían 5 sin el motivo del excedente: el servidor lo rechaza y pinta 5 bultos, $975.00 y
    $1,131.00. Al abrir, el script no los pisa con lo que suman las partidas, y el aviso del
    umbral sigue a la vista."""
    g, ruta = a_3_y_1
    _con_umbral_de_mil(g)
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, _, _, _ = _del_cemento(g, pagina)
    total.fill("5")
    pagina.locator("[name=motivo_de_autorizacion]").fill("Urgente para el colado")
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")

    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Crear pedido").click()

    total, _, _, motivo = _del_cemento(g, pagina)
    # Control: es la página que regresó con el error del motivo que falta.
    expect(motivo).to_contain_text("Pides más de lo por pedir: escribe por qué.")
    expect(total).to_have_value("5")
    cantidad, importe, lotes, con_iva, aviso = _cifras(pagina)
    expect(con_iva).to_have_text("$1,131.00")
    expect(cantidad).to_have_text("5")
    expect(importe).to_have_text("$975.00")
    expect(lotes).to_have_text(["5 bulto", "3.75 bulto", "1.25 bulto"])
    expect(aviso).to_be_visible()
    assert not Pedido.objects.exists()


# Una partida que se pone en cero a mano queda fuera del pedido: no recibe excedente (ticket #80,
# criterio 3), con JavaScript igual que sin él.


def test_una_partida_en_cero_queda_fuera_y_el_total_de_mas_es_excedente_de_la_otra(
    navegador, a_3_y_1
):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = _del_cemento(g, pagina)
    cantidad, _, lotes, _, _ = _cifras(pagina)
    # Control: con B en el pedido, 3.4 no completa a los dos: B lleva 0.4 y no hay excedente.
    total.fill("3.4")
    expect(b).to_have_value("0.4")
    expect(motivo).to_be_hidden()

    b.fill("0")
    expect(total).to_have_value("3")
    total.fill("3.4")

    expect(a).to_have_value("3")
    expect(b).to_have_value("0")
    expect(total).to_have_value("3.4")
    expect(motivo).to_be_visible()
    expect(cantidad).to_have_text("3.4")
    expect(lotes).to_have_text(["3.4 bulto", "3.4 bulto", "0 bulto"])

    # Sin el motivo, el servidor decide igual: regresa con su error y B sigue fuera del pedido,
    # también para el total que se escriba después.
    pagina.locator("select[name=empresa]").select_option(label="Constructora Robledo SA de CV")
    with pagina.expect_navigation():
        pagina.get_by_role("button", name="Crear pedido").click()
    total, a, b, motivo = _del_cemento(g, pagina)
    expect(motivo).to_contain_text("Pides más de lo por pedir: escribe por qué.")
    assert not Pedido.objects.exists()
    total.fill("3.5")
    expect(a).to_have_value("3")
    expect(b).to_have_value("")
    motivo.get_by_role("textbox").fill("Se completa la tarima.")

    pagina.get_by_role("button", name="Crear pedido").click()

    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert [
        (r.renglon_de_requisicion.requisicion.numero, r.cantidad, r.excedente)
        for r in Pedido.objects.get().renglones.all()
    ] == [(1, D("3.5"), D("0.5"))]
    assert _renglon(g, 2, 2, "MAT-CEM").por_pedir == D("1")


def test_la_partida_que_el_total_deja_en_cero_sigue_en_el_pedido(navegador, a_3_y_1):
    """El control del de arriba: el total 2 deja a B en cero, pero no a mano. Con el siguiente
    total, 5, B vuelve con lo suyo y el excedente es de los dos."""
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = _del_cemento(g, pagina)
    _, _, lotes, _, _ = _cifras(pagina)
    total.fill("2")
    expect(a).to_have_value("2")
    expect(b).to_have_value("0")

    total.fill("5")

    expect(a).to_have_value("3")
    expect(b).to_have_value("1")
    expect(motivo).to_be_visible()
    expect(lotes).to_have_text(["5 bulto", "3.75 bulto", "1.25 bulto"])
