"""La unidad de cada insumo en el paso de cantidades de «Agregar por insumo», en Chromium (fixture
`navegador`, #642): cambiar el selector de su encabezado convierte lo escrito en sus celdas con una
sola petición al almacén (static/js/convertir-cantidades.js) y pone en la unidad nueva las
sugerencias y lo que falta, sin volver a abrir el paso (static/js/agregar-por-insumo-unidad.js).
Mientras convierte, la pantalla dice «Convirtiendo las cantidades…» y no se agrega nada; una
conversión que falla o que llega tarde deja el selector, las celdas, la unidad del envío y la espera
en lo último que se eligió; lo escrito que no llega a 0.0001 de la unidad nueva detiene el cambio y
lo dice. Sin JavaScript: `test_agregar_por_insumo_unidad.py`.

En la obra sintética, el cemento gris va en bulto, con sus unidades de compra «kilo» (1 kilo = 0.02
bulto) y «caja» (1 caja = 7 bulto). «Muros» pide 4 bulto por lote (su sugerencia, 4) y
«Cimentación» 61.20204 (su sugerencia se escribe 61.202); al cemento le faltan 195.6061 bulto
(9,780.306 kilo). El paso de las cantidades lleva el cemento y la arena en los tres lotes."""

import datetime
from decimal import Decimal as D
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import previas, requisiciones
from compras.tests.utiles import arboleda, requisitar
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento, kilo):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


@pytest.fixture
def pedidas() -> list:
    """Las peticiones de conversión que la pantalla le hace al almacén (las dos rutas)."""
    return []


def _abrir(navegador, g, borrador, pedidas, insumos, **mas):
    """El paso de cantidades con `insumos` en los tres lotes, abierto por el residente."""
    ruta = reverse("compras:agregar_por_insumo", args=[borrador.pk])
    consulta = {
        "insumo": [i.pk for i in insumos],
        "lote": [g.muros(n).lote.pk for n in (1, 2, 3)],
        "cantidades": "1",
        **mas,
    }
    pagina = abrir(navegador, g.residente, f"{ruta}?{urlencode(consulta, doseq=True)}", LAPTOP)
    pagina.on(
        "request",
        lambda pedido: pedidas.append(pedido) if "/unidades/convertir/" in pedido.url else None,
    )
    expect(pagina.locator("[data-captura-por-insumo]")).to_be_visible()
    pagina.evaluate("window.sinRecargar = true")
    return pagina


@pytest.fixture
def paso(navegador, g, borrador, pedidas, cemento, arena, caja):
    """El paso de cantidades con el cemento y la arena en los tres lotes, el cemento a la vista en
    el Edificio 1."""
    return _abrir(
        navegador, g, borrador, pedidas, [cemento, arena], ver=cemento.pk, en=g.muros(1).lote.pk
    )


def _seccion(pagina, insumo):
    return pagina.locator(f'[data-de-insumo="{insumo.pk}"]')


def _celda(pagina, insumo, partida):
    return pagina.locator(f'[data-celda="q-{insumo.pk}-{partida.pk}"] input')


def _rotulo(pagina, insumo, partida):
    """El nombre de la unidad junto a la celda."""
    return pagina.locator(f'[data-celda="q-{insumo.pk}-{partida.pk}"] [data-unidad-del-campo]')


def _selector(pagina, insumo):
    return pagina.locator(f'[data-selector-de-unidad="{insumo.pk}"] select')


def _en_la_lista(pagina, insumo):
    """Lo que le falta al insumo, en su renglón de la lista de insumos."""
    return pagina.locator(f'[data-insumos] [data-insumo="{insumo.pk}"] [data-total]')


def _convirtiendo(pagina, insumo):
    """«Convirtiendo las cantidades…», junto al selector del insumo."""
    return pagina.locator(f'[data-selector-de-unidad="{insumo.pk}"] [data-convirtiendo]')


def _no_llega(pagina, insumo):
    """El aviso de lo escrito que no llega a 0.0001 de la unidad elegida, junto a su selector."""
    return _seccion(pagina, insumo).locator("[data-no-llega]")


def _escondido(pagina, insumo):
    return _seccion(pagina, insumo).locator("[data-unidad-de-las-celdas]")


def _al_lote(pagina, insumo, partida) -> None:
    """Muestra el lote de `partida` en la sección del insumo, en la página."""
    seccion = _seccion(pagina, insumo)
    if not seccion.is_visible():
        pagina.locator(f'[data-insumos] [data-insumo="{insumo.pk}"]').click()
    seccion.locator(f'[data-lote="{partida.lote_id}"] a').click()
    expect(_celda(pagina, insumo, partida)).to_be_visible()


def _escribir(pagina, insumo, partida, cifra: str) -> None:
    _al_lote(pagina, insumo, partida)
    _celda(pagina, insumo, partida).fill(cifra)


def _una_peticion(pedidas, entradas: int) -> None:
    """Se le pidió al almacén una sola conversión, la de varias cantidades, con `entradas`."""
    assert [(p.method, p.url.split("/unidades/")[1]) for p in pedidas] == [
        ("POST", "convertir/varias/")
    ]
    assert len(pedidas[0].post_data_json["entradas"]) == entradas
    pedidas.clear()


def _agregar(pagina) -> None:
    pagina.get_by_role("button", name="Agregar a la requisición").click()
    expect(pagina.locator("[data-captura-por-insumo]")).to_have_count(0)


def _renglones(borrador) -> list[tuple]:
    """(partida, cantidad, unidad de compra) de cada renglón del borrador."""
    return sorted(
        ((r.partida_id, r.cantidad, r.unidad_de_compra) for r in borrador.renglones.all()),
        key=lambda renglon: renglon[0],
    )


def _no_se_recargo(pagina) -> bool:
    return pagina.evaluate("window.sinRecargar === true")


# ───── Una sola petición por cambio de unidad ─────


def test_elegir_kilo_convierte_lo_escrito_y_las_sugerencias_y_volver_a_bulto_los_regresa(
    paso, g, cemento, kilo
):
    muros = _celda(paso, cemento, g.muros(1))
    cimentacion = _celda(paso, cemento, g.cimentacion(1))
    seccion = _seccion(paso, cemento)
    # Con JavaScript no hace falta «Ver».
    expect(seccion.locator("[data-ver-en-la-unidad]")).to_be_hidden()
    muros.fill("2")

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(muros).to_have_value("100")
    expect(muros).to_have_attribute("placeholder", "200")
    expect(cimentacion).to_have_value("")
    expect(cimentacion).to_have_attribute("placeholder", "3,060.102")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("kilo")
    expect(seccion.locator(f'[data-lote="{g.muros(1).lote.pk}"] [data-falta]')).to_have_text(
        "3,260.102 kilo"
    )
    lista = _en_la_lista(paso, cemento)
    expect(lista).to_have_text("faltan 9,780.306 kilo")

    _selector(paso, cemento).select_option("")

    expect(muros).to_have_value("2")
    expect(muros).to_have_attribute("placeholder", "4")
    expect(lista).to_have_text("faltan 195.6061 bulto")


# Las seis celdas del cemento: (partida, lo escrito en bulto, en kilo).
_SEIS = [
    ("muros", 1, "2", "100"),
    ("muros", 2, "3", "150"),
    ("muros", 3, "1", "50"),
    ("cimentacion", 1, "10", "500"),
    ("cimentacion", 2, "20", "1000"),
    ("cimentacion", 3, "30", "1500"),
]


def _partida(g, nombre, edificio):
    return getattr(g, nombre)(edificio)


def test_elegir_kilo_convierte_todas_las_celdas_escritas_con_una_peticion(
    paso, g, cemento, arena, kilo, pedidas
):
    for nombre, edificio, en_bulto, _ in _SEIS:
        _escribir(paso, cemento, _partida(g, nombre, edificio), en_bulto)
    _escribir(paso, arena, g.muros(1), "0.3")
    paso.locator(f'[data-insumos] [data-insumo="{cemento.pk}"]').click()

    _selector(paso, cemento).select_option(str(kilo.pk))

    for nombre, edificio, _, en_kilo in _SEIS:
        partida = _partida(g, nombre, edificio)
        expect(_celda(paso, cemento, partida)).to_have_value(en_kilo)
        expect(_rotulo(paso, cemento, partida)).to_have_text("kilo")
    expect(_en_la_lista(paso, cemento)).to_have_text("faltan 9,780.306 kilo")
    _una_peticion(pedidas, 6)
    # Lo capturado se suma en kilo y nada rebasa su sugerencia en kilo: sin motivo.
    capturado = paso.locator(f'[data-insumos] [data-insumo="{cemento.pk}"] [data-capturado]')
    expect(capturado).to_have_text("3,300 kilo capturado")
    expect(_seccion(paso, cemento).locator("[data-motivo-de]")).to_be_hidden()
    # La arena es de otro selector: sigue como se escribió.
    expect(_celda(paso, arena, g.muros(1))).to_have_value("0.3")


def test_lo_que_falta_en_todos_sus_lotes_pasa_a_caja_con_una_peticion_sin_pasar_de_la_sugerencia(
    paso, g, cemento, caja, pedidas
):
    _seccion(paso, cemento).locator("[data-llenar-insumo]").click()
    expect(_celda(paso, cemento, g.cimentacion(3))).to_have_value("61.202")

    _selector(paso, cemento).select_option(str(caja.pk))

    for edificio in (1, 2, 3):
        # 4 bulto ÷ 7 = 0.571428…: hacia abajo, sin pasar de su sugerencia en caja.
        expect(_celda(paso, cemento, g.muros(edificio))).to_have_value("0.5714")
        expect(_celda(paso, cemento, g.cimentacion(edificio))).to_have_value("8.7431")
    _una_peticion(pedidas, 6)


def test_la_sugerencia_de_3_bulto_pasa_a_caja_hacia_abajo(
    navegador, g, borrador, cemento, caja, pedidas
):
    """Con 1 bulto en el borrador, a los Muros del Edificio 1 les faltan 3: 0.428571… caja. Escrita
    la sugerencia en bulto, en caja no pasa de la sugerencia en caja: 0.4285 y no 0.4286, que
    rebasaría."""
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    paso = _abrir(navegador, g, borrador, pedidas, [cemento], ver=cemento.pk, en=g.muros(1).lote.pk)
    muros = _celda(paso, cemento, g.muros(1))
    expect(muros).to_have_attribute("placeholder", "3")
    muros.fill("3")
    # Control: en «Cimentación», que sugiere 61.202, 3 no es su sugerencia.
    _celda(paso, cemento, g.cimentacion(1)).fill("3")

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(muros).to_have_value("0.4285")
    expect(_celda(paso, cemento, g.cimentacion(1))).to_have_value("0.4286")
    _una_peticion(pedidas, 2)


def test_a_cada_lote_tambien_pasa_a_la_unidad_elegida_sin_pisar_sus_celdas(
    navegador, g, borrador, cemento, kilo, pedidas
):
    """2 «a cada lote» en «Muros» y, después, 3 en la del Edificio 2: al pasar a kilo, «a cada
    lote» dice 100 y cada celda lo suyo (100, 150 y 100), con una sola petición."""
    paso = _abrir(navegador, g, borrador, pedidas, [cemento])
    seccion = _seccion(paso, cemento)
    muros = seccion.locator('tbody[data-si-lote="todos"] tr[data-partida]', has_text="Muros")
    a_cada_lote = muros.locator("input[data-a-cada-lote]")
    a_cada_lote.fill("2")
    expect(muros.locator("[data-por-lote]")).to_have_text("2 × 3 lotes = 6 bulto")
    _escribir(paso, cemento, g.muros(2), "3")
    seccion.locator('[data-lote="todos"] a').click()
    expect(a_cada_lote).to_be_visible()

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(a_cada_lote).to_have_value("100")
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("100")
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("150")
    expect(_celda(paso, cemento, g.muros(3))).to_have_value("100")
    # «a cada lote» y las tres celdas de «Muros».
    _una_peticion(pedidas, 4)
    # La cuenta, en la unidad elegida.
    a_cada_lote.fill("120")
    expect(muros.locator("[data-por-lote]")).to_have_text("120 × 3 lotes = 360 kilo")


def test_sin_nada_escrito_elegir_kilo_no_pide_nada_ni_espera(paso, g, cemento, kilo, pedidas):
    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(_en_la_lista(paso, cemento)).to_have_text("faltan 9,780.306 kilo")
    expect(_celda(paso, cemento, g.muros(1))).to_have_attribute("placeholder", "200")
    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    assert pedidas == []


def test_lo_escrito_tras_cambiar_de_unidad_se_agrega_en_ella(paso, g, borrador, cemento, caja):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("4")
    _selector(paso, cemento).select_option(str(caja.pk))
    # 4 bulto, la sugerencia, son 0.5714 caja hacia abajo: no pasa de lo que falta.
    expect(muros).to_have_value("0.5714")

    _agregar(paso)

    assert _renglones(borrador) == [(g.muros(1).pk, D("0.5714"), caja)]


# ───── Mientras convierte, no se agrega ─────


def _detener_las_conversiones(pagina) -> list:
    """Las conversiones que se le piden al almacén se detienen hasta que la prueba las suelte
    (`_soltar`) o las haga fallar."""
    detenidas = []

    def detener(ruta):
        detenidas.append(ruta)

    pagina.route("**/unidades/convertir/varias/", detener)
    return detenidas


def _esperar(pagina, detenidas, cuantas) -> None:
    for _ in range(100):
        if len(detenidas) >= cuantas:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantas} conversiones; llegaron {len(detenidas)}.")


def _soltar(pagina, una) -> None:
    """Suelta una conversión detenida y espera a que llegue su respuesta."""
    with pagina.expect_response(lambda respuesta: "/unidades/convertir/varias/" in respuesta.url):
        una.continue_()


def _un_rato(pagina) -> None:
    pagina.evaluate("() => new Promise((listo) => setTimeout(listo, 200))")


def test_mientras_convierte_no_se_agrega_y_al_llegar_se_agrega_lo_convertido(
    paso, g, borrador, cemento, kilo
):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)

    paso.get_by_role("button", name="Agregar a la requisición").click()

    expect(_convirtiendo(paso, cemento)).to_be_visible()
    expect(_convirtiendo(paso, cemento)).to_have_text("Convirtiendo las cantidades…")
    _soltar(paso, detenidas[0])
    expect(muros).to_have_value("100")
    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    assert _no_se_recargo(paso)
    assert _renglones(borrador) == []  # no se agregó nada

    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("100"), kilo)]


def test_lo_escrito_en_una_celda_vacia_tras_un_envio_detenido_va_en_la_unidad_nueva(
    paso, g, borrador, cemento, kilo
):
    _celda(paso, cemento, g.muros(1)).fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)
    paso.get_by_role("button", name="Agregar a la requisición").click()

    # El envío detenido no apagó las celdas vacías: Muros E2, vacía, se puede escribir.
    _al_lote(paso, cemento, g.muros(2))
    muros_2 = _celda(paso, cemento, g.muros(2))
    expect(muros_2).to_be_editable()
    muros_2.fill("150")

    _soltar(paso, detenidas[0])
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("100")
    expect(muros_2).to_have_value("150")
    expect(_rotulo(paso, cemento, g.muros(2))).to_have_text("kilo")
    assert _renglones(borrador) == []

    _agregar(paso)
    # 150 kilo (3 bulto), no 150 bulto.
    assert _renglones(borrador) == [
        (g.muros(1).pk, D("100"), kilo),
        (g.muros(2).pk, D("150"), kilo),
    ]


def test_mientras_convierte_ni_enter_ni_agregar_otra_partida_envian(
    navegador, g, cemento, kilo, pedidas
):
    """Con una requisición enviada que ya lleva los 4 bulto de Muros E1, al cemento no le queda
    celda ahí y ofrece «Agregar otra partida» con los Muros del Edificio 1."""
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))
    borrador = requisiciones.crear(g.residente, g.obra)
    paso = _abrir(navegador, g, borrador, pedidas, [cemento], ver=cemento.pk, en=g.muros(2).lote.pk)
    seccion = _seccion(paso, cemento)
    expect(_celda(paso, cemento, g.muros(1))).to_have_count(0)
    muros_2 = _celda(paso, cemento, g.muros(2))
    muros_2.fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)

    muros_2.press("Enter")
    seccion.locator(f"#otra-{cemento.pk}").select_option(f"{cemento.pk}-{g.muros(1).pk}")
    seccion.locator('[data-otra-partida] button[name="agregar-otra"]').click()

    _soltar(paso, detenidas[0])
    expect(muros_2).to_have_value("100")
    assert _no_se_recargo(paso)
    expect(_celda(paso, cemento, g.muros(1))).to_have_count(0)
    assert _renglones(borrador) == []

    # Ya convertido, «Agregar» sí: vuelve con la celda de Muros E1, en kilo.
    seccion.locator('[data-otra-partida] button[name="agregar-otra"]').click()
    expect(_celda(paso, cemento, g.muros(1))).to_have_count(1)
    assert not _no_se_recargo(paso)
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("100")
    expect(_rotulo(paso, cemento, g.muros(2))).to_have_text("kilo")
    expect(_selector(paso, cemento)).to_have_value(str(kilo.pk))
    assert _renglones(borrador) == []


def test_ya_convertido_se_agrega_al_primer_clic(paso, g, borrador, cemento, kilo):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    _selector(paso, cemento).select_option(str(kilo.pk))
    expect(muros).to_have_value("100")
    expect(_convirtiendo(paso, cemento)).to_be_hidden()

    _agregar(paso)

    assert _renglones(borrador) == [(g.muros(1).pk, D("100"), kilo)]


# ───── La que falla o llega tarde ─────


def test_si_la_conversion_falla_el_selector_regresa_y_se_agrega_en_la_de_antes(
    paso, g, borrador, cemento, kilo
):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)
    expect(_convirtiendo(paso, cemento)).to_be_visible()

    detenidas[0].fulfill(status=500, body="")

    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    expect(_selector(paso, cemento)).to_have_value("")
    expect(muros).to_have_value("2")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("bulto")
    expect(_en_la_lista(paso, cemento)).to_have_text("faltan 195.6061 bulto")
    expect(_escondido(paso, cemento)).to_have_value("")
    # La falla no dice por qué.
    expect(_no_llega(paso, cemento)).to_be_hidden()

    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("2"), None)]


def test_la_ultima_unidad_elegida_manda_y_su_espera_sigue_hasta_que_llega(
    paso, g, borrador, cemento, kilo, caja
):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)
    _selector(paso, cemento).select_option(str(caja.pk))
    _esperar(paso, detenidas, 2)

    _soltar(paso, detenidas[0])
    _un_rato(paso)

    # Llegó la de kilo: la celda no cambia y sigue la espera, la de caja.
    expect(muros).to_have_value("2")
    expect(_convirtiendo(paso, cemento)).to_be_visible()

    _soltar(paso, detenidas[1])

    expect(muros).to_have_value("0.2857")
    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    expect(_escondido(paso, cemento)).to_have_value(str(caja.pk))
    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("0.2857"), caja)]


def test_regresar_a_la_de_las_celdas_no_espera_y_se_agrega_de_inmediato(
    paso, g, borrador, cemento, kilo
):
    _celda(paso, cemento, g.muros(1)).fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)
    expect(_convirtiendo(paso, cemento)).to_be_visible()

    _selector(paso, cemento).select_option("")

    # La de kilo sigue detenida: bulto no pide nada y se agrega al primer clic.
    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("2"), None)]


def _a_donde_regresa_otra_unidad(pagina, insumo) -> dict:
    """La consulta de la dirección a la que regresa «Otra unidad…»."""
    otra = pagina.locator(f'[data-selector-de-unidad="{insumo.pk}"] [data-otra-unidad]')
    siguiente = parse_qs(urlsplit(otra.get_attribute("href")).query)["siguiente"][0]
    return parse_qs(urlsplit(siguiente).query)


def test_mientras_convierte_otra_unidad_regresa_en_la_de_antes_y_al_llegar_en_la_elegida(
    paso, g, cemento, kilo
):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("2")
    detenidas = _detener_las_conversiones(paso)
    _selector(paso, cemento).select_option(str(kilo.pk))
    _esperar(paso, detenidas, 1)

    assert f"unidad-{cemento.pk}" not in _a_donde_regresa_otra_unidad(paso, cemento)

    _soltar(paso, detenidas[0])
    expect(muros).to_have_value("100")
    regreso = _a_donde_regresa_otra_unidad(paso, cemento)
    assert regreso[f"unidad-{cemento.pk}"] == [str(kilo.pk)]


# ───── Lo escrito que no llega a 0.0001 de la unidad nueva ─────

NO_LLEGA = "{} bulto no llega a 0.0001 caja: escribe más o elige otra unidad."


def test_lo_que_no_llega_a_0_0001_de_la_nueva_no_cambia_de_unidad_y_lo_dice(
    paso, g, borrador, cemento, caja, pedidas
):
    """0.0003 bulto ÷ 7 = 0.0000428… caja: en caja quedaría en «0», que no se agrega."""
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("0.0003")

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(_no_llega(paso, cemento)).to_have_text(NO_LLEGA.format("0.0003"))
    expect(_selector(paso, cemento)).to_have_value("")
    expect(muros).to_have_value("0.0003")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("bulto")
    expect(_escondido(paso, cemento)).to_have_value("")
    expect(_convirtiendo(paso, cemento)).to_be_hidden()
    _una_peticion(pedidas, 1)

    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("0.0003"), None)]


def test_lo_que_llega_justo_a_0_0001_si_cambia(paso, g, cemento, caja):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("0.0007")

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(muros).to_have_value("0.0001")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("caja")
    expect(_no_llega(paso, cemento)).to_be_hidden()


def test_lo_que_redondeado_seria_0_0001_pero_no_llega_tampoco_cambia(paso, g, cemento, caja):
    """0.0006 bulto son 0.0000857… caja: redondeado sería 0.0001, pero no llega."""
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("0.0006")

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(_no_llega(paso, cemento)).to_have_text(NO_LLEGA.format("0.0006"))
    expect(_selector(paso, cemento)).to_have_value("")
    expect(muros).to_have_value("0.0006")


def test_si_una_celda_no_llega_no_se_convierte_ninguna(paso, g, cemento, caja, pedidas):
    _celda(paso, cemento, g.muros(1)).fill("2")
    _escribir(paso, cemento, g.muros(2), "0.0003")

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(_no_llega(paso, cemento)).to_have_text(NO_LLEGA.format("0.0003"))
    expect(_selector(paso, cemento)).to_have_value("")
    expect(_celda(paso, cemento, g.muros(1))).to_have_value("2")
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("0.0003")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("bulto")
    _una_peticion(pedidas, 2)


def test_lo_que_si_llega_en_kilo_cambia_sin_aviso(paso, g, cemento, kilo):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("0.0003")

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(muros).to_have_value("0.015")
    expect(_rotulo(paso, cemento, g.muros(1))).to_have_text("kilo")
    expect(_no_llega(paso, cemento)).to_be_hidden()


def test_el_aviso_de_lo_que_no_llega_se_quita_al_elegir_otra(paso, g, cemento, kilo, caja):
    muros = _celda(paso, cemento, g.muros(1))
    muros.fill("0.0003")
    _selector(paso, cemento).select_option(str(caja.pk))
    expect(_no_llega(paso, cemento)).to_be_visible()

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(muros).to_have_value("0.015")
    expect(_no_llega(paso, cemento)).to_be_hidden()


# ───── La unidad elegida al volver ─────


def test_la_unidad_elegida_sigue_al_recargar(paso, g, cemento, kilo):
    _selector(paso, cemento).select_option(str(kilo.pk))
    expect(_celda(paso, cemento, g.muros(1))).to_have_attribute("placeholder", "200")

    paso.reload()

    expect(paso.locator("[data-captura-por-insumo]")).to_be_visible()
    expect(_selector(paso, cemento)).to_have_value(str(kilo.pk))
    expect(_escondido(paso, cemento)).to_have_value(str(kilo.pk))
    expect(_celda(paso, cemento, g.muros(1))).to_have_attribute("placeholder", "200")


def test_la_unidad_elegida_sigue_al_volver_con_atras_y_lo_escrito_va_en_ella(
    paso, g, borrador, cemento, kilo
):
    muros = _celda(paso, cemento, g.muros(1))
    _selector(paso, cemento).select_option(str(kilo.pk))
    expect(muros).to_have_attribute("placeholder", "200")
    paso.goto(reverse("compras:requisicion", args=[borrador.pk]))

    paso.go_back()

    expect(paso.locator("[data-captura-por-insumo]")).to_be_visible()
    expect(_selector(paso, cemento)).to_have_value(str(kilo.pk))
    expect(_escondido(paso, cemento)).to_have_value(str(kilo.pk))
    expect(muros).to_have_attribute("placeholder", "200")
    muros.fill("100")
    _agregar(paso)
    assert _renglones(borrador) == [(g.muros(1).pk, D("100"), kilo)]


def test_otra_unidad_regresa_a_la_captura_en_la_unidad_elegida(paso, cemento, kilo):
    assert f"unidad-{cemento.pk}" not in _a_donde_regresa_otra_unidad(paso, cemento)

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(_escondido(paso, cemento)).to_have_value(str(kilo.pk))
    regreso = _a_donde_regresa_otra_unidad(paso, cemento)
    assert regreso[f"unidad-{cemento.pk}"] == [str(kilo.pk)]
    # Con lo demás de la dirección.
    assert regreso["ver"] == [str(cemento.pk)]


# ───── El saldo de la obra en la unidad elegida (#723) ─────
# 194 bulto de cemento comprados antes del corte, sin partida de control: quedan 1.60612 bulto en
# la obra, 80.306 kilo o 0.2294 caja.


@pytest.fixture
def previa(g):
    """Como `_compra` de test_pantallas_de_previas."""
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 194,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, 1),
    }
    return previas.guardar(g.compras, g.obra, datos)


def _saldo_de_la_obra(pagina, insumo):
    return _seccion(pagina, insumo).locator("[data-encabezado-del-insumo] [data-saldo-de-la-obra]")


def _aviso_de_la_obra(pagina, insumo):
    return _seccion(pagina, insumo).locator("[data-encabezado-del-insumo] [data-rebasa-la-obra]")


def _motivo(pagina, insumo):
    return _seccion(pagina, insumo).locator("[data-motivo-de]")


def test_el_saldo_de_la_obra_cambia_con_la_unidad_elegida(previa, paso, cemento, kilo, caja):
    expect(_saldo_de_la_obra(paso, cemento)).to_have_text("Saldo de la obra: 1.6061 bulto")

    _selector(paso, cemento).select_option(str(kilo.pk))
    expect(_saldo_de_la_obra(paso, cemento)).to_have_text("Saldo de la obra: 80.306 kilo")

    _selector(paso, cemento).select_option(str(caja.pk))
    expect(_saldo_de_la_obra(paso, cemento)).to_have_text("Saldo de la obra: 0.2294 caja")


def test_al_pasar_a_kilo_el_aviso_del_saldo_de_la_obra_se_revisa_en_kilo(
    previa, paso, g, cemento, kilo
):
    _escribir(paso, cemento, g.muros(1), "1")
    _escribir(paso, cemento, g.muros(2), "1")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("50")
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("50")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_aviso_de_la_obra(paso, cemento)).to_have_text(
        "Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus."
    )
    # 50 no pasa de la sugerencia de los Muros en kilo, 200.
    expect(_motivo(paso, cemento)).to_be_hidden()


def test_al_pasar_a_kilo_lo_que_no_rebasa_no_avisa_ni_pide_motivo(previa, paso, g, cemento, kilo):
    """El motivo compara 50 kilo con la sugerencia en kilo (200), no con la de bulto (4)."""
    _escribir(paso, cemento, g.muros(1), "1")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_hidden()

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("50")
    expect(_saldo_de_la_obra(paso, cemento)).to_have_text("Saldo de la obra: 80.306 kilo")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_hidden()
    expect(_motivo(paso, cemento)).to_be_hidden()


def test_convertir_celda_por_celda_puede_pasar_del_saldo_de_la_obra(previa, paso, g, cemento, caja):
    """0.8 y 0.8061 bulto suman 1.6061; en caja, 0.1143 y 0.1152 suman 0.2295 (1.6065 bulto), que
    pasa de 0.2294."""
    _escribir(paso, cemento, g.muros(1), "0.8")
    _escribir(paso, cemento, g.muros(2), "0.8061")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_hidden()

    _selector(paso, cemento).select_option(str(caja.pk))

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("0.1143")
    expect(_celda(paso, cemento, g.muros(2))).to_have_value("0.1152")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_aviso_de_la_obra(paso, cemento)).to_have_text(
        "Rebasa el saldo de la obra: 0.2294 caja = 1.6061 bulto de Opus."
    )


def test_lo_que_rebasa_su_sugerencia_sigue_avisando_y_pidiendo_motivo_en_kilo(
    previa, paso, g, cemento, kilo
):
    _escribir(paso, cemento, g.muros(1), "5")
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_motivo(paso, cemento)).to_be_visible()

    _selector(paso, cemento).select_option(str(kilo.pk))

    expect(_celda(paso, cemento, g.muros(1))).to_have_value("250")
    expect(_aviso_de_la_obra(paso, cemento)).to_have_text(
        "Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus."
    )
    expect(_aviso_de_la_obra(paso, cemento)).to_be_visible()
    expect(_motivo(paso, cemento)).to_be_visible()
