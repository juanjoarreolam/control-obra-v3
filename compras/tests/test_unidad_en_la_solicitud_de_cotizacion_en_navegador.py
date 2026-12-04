"""El selector de unidad de la Solicitud de cotización en Chromium (fixture `navegador`): al
cambiar de unidad el almacén convierte lo escrito a 4 decimales, «Otra unidad…» da de alta una
unidad de compra sin salir y deja el renglón en ella, dejar la unidad que ya no aplica vacía la
cantidad, y cada renglón se ve entero a 1280 × 600 y a 390 px, con el acomodo que promete
`static/css/app.css` (`.tabla--solicitar`): en el escritorio el campo, «Unidad», el selector y «Otra
unidad…» en una línea; en el celular el campo a todo el ancho, la unidad debajo y «Otra unidad…»
bajo ella; un error de la unidad, antes que todo. El PDF se descarga y se lee.

En Arboleda el cemento MAT-CEM está en TON con «1 PZA = 0.00672 TON» (`cemento_en_ton_con_pza`),
la arena MAT-ARE en m3 sin unidades de compra y los guantes de carnaza son un artículo de la bolsa:
12 par."""

from decimal import Decimal as D
from pathlib import Path
from typing import NamedTuple

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from almacen.models import UnidadPorOmision
from compras import bolsa, empresas, requisiciones
from compras.tests.pdf_de_la_solicitud import cantidad_y_unidad, lineas_del_pdf
from compras.tests.utiles import arboleda, cemento_en_ton_con_pza, pza_deja_de_aplicar
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, opciones
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    en_un_renglon,
    se_lee_entero,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pza(g):
    return cemento_en_ton_con_pza(g)


@pytest.fixture
def cemento(g, pza):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def robledo():
    """La única empresa: la solicitud la propone."""
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


def _requisitar(g, insumo, cantidad, unidad=None):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], insumo, D(cantidad), unidad=unidad, motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)


@pytest.fixture
def por_pedir(g, cemento, arena, robledo):
    """2 TON de cemento y 2 m3 de arena por pedir."""
    _requisitar(g, cemento, "2")
    _requisitar(g, arena, "2")


def _url(g):
    return reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])


def _abrir(navegador, g):
    pagina = navegador(g.compras)
    pagina.goto(_url(g))
    return pagina


def _renglon(pagina, insumo):
    return pagina.locator(f"[data-renglon='i{insumo.pk}']")


def _cantidad(renglon):
    return renglon.locator("input[name^=cantidad]")


def _selector(renglon):
    return renglon.locator("select[name^=unidad]")


def _descargar(pagina) -> list[str]:
    """Llena la fecha límite, descarga el PDF y lo lee: cada celda sale en su línea."""
    pagina.locator("input[name=fecha_limite]").fill("2026-11-26")
    with pagina.expect_download() as descarga:
        pagina.get_by_role("button", name="Descargar PDF").click()
    return lineas_del_pdf(Path(descarga.value.path()).read_bytes())


def _anotadas() -> list[tuple]:
    """Cada unidad por omisión anotada, con cuándo: anotar de nuevo, aun la misma, la cambia."""
    return list(
        UnidadPorOmision.objects.order_by("pk").values_list(
            "insumo", "tipo", "unidad", "anotada_en"
        )
    )


# ───── Al cambiar de unidad, lo escrito se convierte a 4 decimales ─────


def test_al_cambiar_de_unidad_la_cantidad_se_convierte_y_regresa(
    navegador, g, cemento, arena, pza, por_pedir
):
    pagina = _abrir(navegador, g)
    del_cemento = _renglon(pagina, cemento)
    _cantidad(del_cemento).fill("3")

    # 3 ÷ 0.00672 = 446.428571…
    _selector(del_cemento).select_option(str(pza.pk))
    expect(_cantidad(del_cemento)).to_have_value("446.4286")
    _selector(del_cemento).select_option("")
    expect(_cantidad(del_cemento)).to_have_value("3")
    expect(_cantidad(del_cemento)).to_be_editable()


def test_la_cantidad_convertida_se_edita_y_el_pdf_sale_con_lo_escrito(
    navegador, g, cemento, arena, pza, por_pedir
):
    pagina = _abrir(navegador, g)
    del_cemento, de_la_arena = _renglon(pagina, cemento), _renglon(pagina, arena)

    _selector(del_cemento).select_option(str(pza.pk))
    # 2 ÷ 0.00672 = 297.619047…
    expect(_cantidad(del_cemento)).to_have_value("297.619")
    # Su nota sigue en lo por pedir del comparativo, y la arena no cambia.
    expect(del_cemento.locator(".captura__que .tenue")).to_have_text("por pedir 2 TON")
    expect(_cantidad(de_la_arena)).to_have_value("2")
    _cantidad(del_cemento).fill("298")

    lineas = _descargar(pagina)

    assert cantidad_y_unidad(lineas, "Cemento gris") == ("298", "PZA")
    assert cantidad_y_unidad(lineas, "Arena") == ("2", "m3")


# ───── «Otra unidad…» da de alta sin salir ─────


def test_otra_unidad_da_de_alta_en_la_arena_y_deja_el_renglon_en_ella(
    navegador, client, g, cemento, arena, por_pedir
):
    # Las requisiciones ya anotaron la de Opus de cada insumo: el alta no la cambia ni la vuelve
    # a anotar.
    anotadas = _anotadas()
    assert {insumo for insumo, *_ in anotadas} == {cemento.pk, arena.pk}
    pagina = _abrir(navegador, g)
    del_cemento, de_la_arena = _renglon(pagina, cemento), _renglon(pagina, arena)

    de_la_arena.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana.locator("[data-ventana-insumo]")).to_have_text(arena.descripcion)
    ventana.locator("[data-ventana-nombre]").fill("viaje")
    ventana.locator("[data-ventana-factor]").fill("7")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()

    (viaje,) = unidades.de(arena)
    expect(_selector(de_la_arena)).to_have_value(str(viaje.pk))
    expect(_selector(de_la_arena).locator("option:checked")).to_have_text("1 viaje = 7 m3")
    # 2 ÷ 7 = 0.285714…
    expect(_cantidad(de_la_arena)).to_have_value("0.2857")
    # El cemento, como estaba y sin «viaje»: es de otra clave.
    expect(_selector(del_cemento)).to_have_value("")
    expect(_cantidad(del_cemento)).to_have_value("2")
    expect(_selector(del_cemento).locator(f"option[value='{viaje.pk}']")).to_have_count(0)

    # Sin descargar, la captura de la cotización ya la ofrece, y queda por revisar.
    assert not viaje.revisada
    client.force_login(g.compras)
    cotizacion = client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text
    del_renglon = elemento(cotizacion, f"[data-renglon=i{arena.pk}]")
    assert (str(viaje.pk), "1 viaje = 7 m3") in opciones(del_renglon)
    assert _anotadas() == anotadas


# ───── La unidad que ya no aplica ─────


@pytest.fixture
def costal(g, cemento, pza, robledo):
    """El cemento se requisitó en 50 PZA y después pasó a KG: PZA ya no aplica y le aplica «1
    COSTAL = 50 KG»."""
    _requisitar(g, cemento, "50", pza)
    return pza_deja_de_aplicar(g, pza)


def test_dejar_la_que_ya_no_aplica_vacia_la_cantidad_y_entre_las_que_aplican_convierte(
    navegador, g, cemento, pza, costal
):
    pagina = _abrir(navegador, g)
    del_cemento = _renglon(pagina, cemento)
    cantidad, selector = _cantidad(del_cemento), _selector(del_cemento)
    expect(selector.locator("option:checked")).to_have_text("PZA (ya no aplica)")
    expect(cantidad).to_have_value("50")

    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("")
    selector.select_option(str(pza.pk))
    expect(cantidad).to_have_value("")

    # Control: entre las que aplican sí convierte (100 KG son 2 COSTAL).
    selector.select_option("")
    cantidad.fill("100")
    selector.select_option(str(costal.pk))
    expect(cantidad).to_have_value("2")


def test_con_la_cantidad_vacia_no_hay_pdf_y_con_ella_sale_en_la_elegida(
    navegador, g, cemento, pza, costal
):
    pagina = _abrir(navegador, g)
    del_cemento = _renglon(pagina, cemento)
    _selector(del_cemento).select_option(str(costal.pk))
    expect(_cantidad(del_cemento)).to_have_value("")

    pagina.locator("input[name=fecha_limite]").fill("2026-11-26")
    pagina.get_by_role("button", name="Descargar PDF").click()
    del_cemento = _renglon(pagina, cemento)
    expect(del_cemento.locator(".errorlist")).to_have_text("Escribe cuánto se cotiza.")
    expect(_selector(del_cemento)).to_have_value(str(costal.pk))
    _cantidad(del_cemento).fill("7")

    assert cantidad_y_unidad(_descargar(pagina), "Cemento gris") == ("7", "COSTAL")


# ───── Cada renglón se ve entero ─────


@pytest.fixture
def cemento_en_pza(g, cemento, pza, por_pedir):
    """Dos requisiciones más del cemento, en PZA, contra la de TON: arranca en «1 PZA = 0.00672
    TON», la opción más larga."""
    _requisitar(g, cemento, "50", pza)
    _requisitar(g, cemento, "30", pza)


@pytest.mark.parametrize(
    ("ancho", "alto"), [(LAPTOP, ALTO_DEL_PISO), (CELULAR, None)], ids=["1280x600", "390"]
)
def test_el_campo_el_selector_y_otra_unidad_se_ven_enteros(
    navegador, g, cemento, arena, pza, cemento_en_pza, ancho, alto
):
    bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    pagina = abrir(navegador, g.compras, _url(g), ancho, alto, barras=ancho == LAPTOP)
    tabla = pagina.locator("[aria-labelledby=que-cotizar] .tabla")
    expect(_selector(_renglon(pagina, cemento))).to_have_value(str(pza.pk))

    for insumo in (cemento, arena):
        renglon = _renglon(pagina, insumo)
        for que in (_cantidad(renglon), _selector(renglon), renglon.locator("[data-otra-unidad]")):
            expect(que).to_be_visible()
            assert dentro_de(que, tabla), (insumo, ancho)
        assert se_lee_entero(_selector(renglon)), (insumo, ancho)
    assert ancho_de_la_pagina(pagina) <= pagina.evaluate("document.documentElement.clientWidth")


# ───── El acomodo de la cantidad con su unidad ─────

# Una unidad de compra con el nombre más largo que cabe en el catálogo (40 letras).
TARIMA = "tarima de cuarenta costales de 50 kilos"

_PIEZAS = (
    "input[name^=cantidad], [data-selector-de-unidad] > label, select[name^=unidad], "
    "[data-otra-unidad]"
)
# Lo que mide de ancho el texto del elemento, sin su caja.
_ANCHO_DEL_TEXTO = """e => {
  const rango = document.createRange();
  rango.selectNodeContents(e);
  return rango.getBoundingClientRect().width;
}"""


class _Caja(NamedTuple):
    """Las orillas de un elemento en la página, en px."""

    izquierda: float
    arriba: float
    derecha: float
    abajo: float


def _caja(localizador) -> _Caja:
    caja = localizador.bounding_box()
    return _Caja(caja["x"], caja["y"], caja["x"] + caja["width"], caja["y"] + caja["height"])


def _casi(px: float):
    """Con medio píxel de holgura: las cajas se miden con decimales."""
    return pytest.approx(px, abs=0.5)


def _piezas(renglon) -> tuple[_Caja, _Caja, _Caja, _Caja]:
    """Las cajas del campo de la cantidad, de «Unidad», del selector y de «Otra unidad…»."""
    assert renglon.locator(_PIEZAS).count() == 4
    return (
        _caja(_cantidad(renglon)),
        _caja(renglon.locator("[data-selector-de-unidad] > label")),
        _caja(_selector(renglon)),
        _caja(renglon.locator("[data-otra-unidad]")),
    )


def _van_en_una_linea(renglon) -> None:
    """El acomodo del escritorio: el campo, «Unidad», el selector y «Otra unidad…», en ese orden y
    en el mismo renglón."""
    campo, rotulo, selector, otra = _piezas(renglon)
    assert en_un_renglon(renglon.locator(_PIEZAS))
    assert campo.derecha <= rotulo.izquierda < rotulo.derecha <= selector.izquierda
    assert selector.derecha <= otra.izquierda


def _van_apilados(renglon) -> None:
    """El acomodo del celular: el campo al ancho de la celda; debajo, «Unidad» y el selector, que
    llega a la orilla del campo; y bajo el selector, alineada con él, «Otra unidad…», que mide lo
    que su texto."""
    celda = _caja(renglon.locator("td.captura__cantidad"))
    campo, rotulo, selector, otra = _piezas(renglon)
    assert (campo.izquierda, campo.derecha) == (_casi(celda.izquierda), _casi(celda.derecha))
    assert selector.arriba >= campo.abajo
    assert en_un_renglon(renglon.locator("[data-selector-de-unidad] > label, select"))
    assert rotulo.izquierda == _casi(campo.izquierda)
    assert rotulo.derecha <= selector.izquierda
    assert selector.derecha == _casi(campo.derecha)
    assert otra.arriba >= selector.abajo
    assert otra.izquierda == _casi(selector.izquierda)
    de_su_texto = renglon.locator("[data-otra-unidad]").evaluate(_ANCHO_DEL_TEXTO)
    assert otra.derecha - otra.izquierda == _casi(de_su_texto)


def test_en_el_escritorio_el_campo_la_unidad_y_otra_unidad_van_en_una_linea(
    navegador, g, cemento, arena, cemento_en_pza
):
    pagina = abrir(navegador, g.compras, _url(g), LAPTOP, ALTO_DEL_PISO, barras=True)

    for insumo in (cemento, arena):
        _van_en_una_linea(_renglon(pagina, insumo))


def test_en_el_celular_el_campo_va_a_todo_el_ancho_con_la_unidad_debajo_y_otra_unidad_bajo_ella(
    navegador, g, cemento, arena, cemento_en_pza
):
    pagina = abrir(navegador, g.compras, _url(g), CELULAR)

    for insumo in (cemento, arena):
        _van_apilados(_renglon(pagina, insumo))


def test_en_el_celular_la_cantidad_lleva_su_etiqueta_y_la_de_la_bolsa_va_al_ancho_de_la_del_insumo(
    navegador, g, cemento, por_pedir
):
    """En el celular, sin la cabecera de la tabla, el campo de la cantidad lleva su etiqueta a la
    vista, sobre él, y va a todo el ancho también en un artículo de la bolsa, con su unidad debajo
    (DESIGN.md, «Tabla de captura»). Control: en el escritorio la dice la cabecera de la columna, y
    la del campo no ocupa lugar."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    pagina = abrir(navegador, g.compras, _url(g), CELULAR)
    del_cemento = _renglon(pagina, cemento)
    de_los_guantes = pagina.locator(f"[data-renglon='a{guantes.pk}']")

    for renglon in (del_cemento, de_los_guantes):
        etiqueta = renglon.get_by_text("Cantidad", exact=True)
        celda, campo = _caja(renglon.locator("td.captura__cantidad")), _caja(_cantidad(renglon))
        de_la_etiqueta = _caja(etiqueta)
        de_su_texto = etiqueta.evaluate(_ANCHO_DEL_TEXTO)
        assert de_la_etiqueta.derecha - de_la_etiqueta.izquierda >= de_su_texto - 0.5
        assert de_la_etiqueta.abajo <= campo.arriba
        assert de_la_etiqueta.izquierda == _casi(campo.izquierda)
        assert (campo.izquierda, campo.derecha) == (_casi(celda.izquierda), _casi(celda.derecha))
    assert (
        _caja(de_los_guantes.get_by_text("par", exact=True)).arriba
        >= _caja(_cantidad(de_los_guantes)).abajo
    )
    assert ancho_de_la_pagina(pagina) == CELULAR

    # Control: a 1280 × 600 la etiqueta la dice la cabecera, y la del campo no ocupa lugar.
    pagina = abrir(navegador, g.compras, _url(g), LAPTOP, ALTO_DEL_PISO, barras=True)
    expect(pagina.locator("[aria-labelledby=que-cotizar] thead")).to_contain_text("Cantidad")
    for renglon in (_renglon(pagina, cemento), pagina.locator(f"[data-renglon='a{guantes.pk}']")):
        oculta = _caja(renglon.get_by_text("Cantidad", exact=True))
        assert oculta.derecha - oculta.izquierda <= 1


@pytest.mark.parametrize(
    ("ancho", "alto"), [(LAPTOP, ALTO_DEL_PISO), (CELULAR, None)], ids=["1280x600", "390"]
)
def test_el_error_de_la_unidad_va_antes_del_campo_y_lo_demas_sigue_en_su_lugar(
    navegador, g, cemento, arena, pza, por_pedir, ancho, alto
):
    """PZA deja de aplicarle al cemento con la solicitud abierta en ella: al descargar no hay PDF,
    y el error sale en su renglón, antes del campo y a todo lo ancho de la cantidad con su
    unidad."""
    pagina = abrir(navegador, g.compras, _url(g), ancho, alto, barras=ancho == LAPTOP)
    _selector(_renglon(pagina, cemento)).select_option(str(pza.pk))
    expect(_cantidad(_renglon(pagina, cemento))).to_have_value("297.619")
    pza_deja_de_aplicar(g, pza)

    pagina.locator("input[name=fecha_limite]").fill("2026-11-26")
    pagina.get_by_role("button", name="Descargar PDF").click()

    del_cemento = _renglon(pagina, cemento)
    error = del_cemento.locator("[data-selector-de-unidad] .errorlist")
    expect(error).to_be_visible()
    con_unidad = _caja(del_cemento.locator(".solicitar__con-unidad"))
    del_error, campo = _caja(error), _caja(_cantidad(del_cemento))
    assert del_error.abajo <= campo.arriba
    assert (del_error.izquierda, del_error.derecha) == (
        _casi(con_unidad.izquierda),
        _casi(con_unidad.derecha),
    )
    # Con el error, las demás piezas siguen acomodadas como sin él.
    (_van_en_una_linea if ancho == LAPTOP else _van_apilados)(del_cemento)
    assert ancho_de_la_pagina(pagina) <= pagina.evaluate("document.documentElement.clientWidth")
    # Control: la arena, sin error, va igual.
    de_la_arena = _renglon(pagina, arena)
    expect(de_la_arena.locator(".errorlist")).to_have_count(0)
    (_van_en_una_linea if ancho == LAPTOP else _van_apilados)(de_la_arena)


def test_en_el_celular_la_unidad_de_nombre_largo_se_corta_en_lugar_de_ensanchar_la_pagina(
    navegador, g, cemento, arena, por_pedir
):
    """«1 tarima de cuarenta costales de 50 kilos = 2 TON» no cabe en 390 px: el selector se queda
    del ancho de su renglón y corta el texto. En el escritorio la misma opción se lee entera."""
    tarima = unidades.definir(g.compras, cemento, TARIMA, D("2"))
    # Dos requisiciones en tarimas contra una en TON: el cemento arranca en ella.
    _requisitar(g, cemento, "3", tarima)
    _requisitar(g, cemento, "1", tarima)

    pagina = abrir(navegador, g.compras, _url(g), CELULAR)

    del_cemento = _renglon(pagina, cemento)
    selector = _selector(del_cemento)
    expect(selector.locator("option:checked")).to_have_text(f"1 {TARIMA} = 2 TON")
    assert not se_lee_entero(selector)
    assert dentro_de(selector, pagina.locator("[aria-labelledby=que-cotizar] .tabla"))
    _van_apilados(del_cemento)
    assert ancho_de_la_pagina(pagina) == CELULAR

    # Control: a 1280 × 600 el selector toma el ancho de su opción, y la página tampoco se mueve.
    pagina = abrir(navegador, g.compras, _url(g), LAPTOP, ALTO_DEL_PISO, barras=True)
    del_cemento = _renglon(pagina, cemento)
    assert se_lee_entero(_selector(del_cemento))
    _van_en_una_linea(del_cemento)
    assert dentro_de(
        del_cemento.locator("[data-otra-unidad]"),
        pagina.locator("[aria-labelledby=que-cotizar] .tabla"),
    )
    assert ancho_de_la_pagina(pagina) <= pagina.evaluate("document.documentElement.clientWidth")
