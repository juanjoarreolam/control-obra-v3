"""La salida del almacén por partida y lote en Chromium (fixture `navegador`; spec #711, ticket
711D): elegir otra unidad, de la lista o con «Otra unidad…», no sale de la página ni borra lo
escrito. Lo escrito en todos los campos se convierte a la elegida con una sola petición al almacén
(static/js/salida-por-concepto.js, con la pieza común static/js/convertir-cantidades.js) sin pasar
de la existencia si no pasaba, y la existencia y «Le toca» se leen en ella. Mientras convierte, la
pantalla dice «Convirtiendo las cantidades…» y «Registrar salidas» no registra; una conversión que
falla, que llega tarde o que no se puede pedir deja todo en la última unidad convertida. Sin
JavaScript: `test_salida_por_concepto.py`.

El caso base de `test_salida_por_concepto.py`: 15 bulto de cemento en existencia, y «Le toca» Muros
E1 4, Muros E2 6 y Muros E3 5 bulto. El cemento tiene «1 kilo = 0.02 bulto» y «1 caja = 7 bulto».
Los campos van a 10 decimales: 15 bulto son 750 kilo o 2.1428571428|57… caja, que se leen
«2.1429 caja»; el máx en caja, hacia abajo, es 2.1428571428 (HALF_UP sería 2.1428571429, que son
15.0000000003 bulto), y en saco («1 saco = 0.0672 bulto») 223.2142857142."""

from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from almacen import libro, salidas, unidades
from almacen.models import Movimiento
from compras.tests import test_recepciones as base
from compras.tests import test_salida_por_concepto as por_concepto
from compras.tests.utiles import tomar_la_unidad_del_archivo

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures del caso base: la obra, el almacenista, Cemex, la empresa, la foto y el cemento
# recibido completo al almacén.
g, almacenista, cemex, robledo, foto, cemento = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    por_concepto.cemento,
)

MUROS = (1, 2, 3)  # los edificios de los tres renglones, en el orden en que se ven


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


@pytest.fixture
def pedidas() -> list:
    """Las peticiones de conversión que la pantalla le hace al almacén."""
    return []


def _abrir(navegador, g, almacenista, cemento, pedidas):
    """«Nueva salida» del cemento abierta por el almacenista, con «Juan Pérez» en «O escribe quién
    recibe»."""
    pagina = navegador(almacenista)
    pagina.on(
        "request",
        lambda pedido: pedidas.append(pedido) if "/unidades/convertir/" in pedido.url else None,
    )
    pagina.goto(por_concepto._nueva(g, insumo=cemento.pk))
    pagina.locator("input[name=otro]").fill("Juan Pérez")
    pagina.evaluate("window.sinRecargar = true")
    return pagina


@pytest.fixture
def salida(navegador, g, almacenista, cemento, kilo, caja, pedidas):
    return _abrir(navegador, g, almacenista, cemento, pedidas)


def _selector(pagina):
    return pagina.locator("[data-salida-por-concepto] select[name=unidad]")


def _renglon(pagina, g, edificio):
    return pagina.locator(f'[data-concepto="{g.muros(edificio).pk}"]')


def _campo(pagina, g, edificio):
    return _renglon(pagina, g, edificio).locator("[data-campo] input")


def _escribir(pagina, g, cantidades: dict) -> None:
    """{edificio: lo que se escribe en su campo}."""
    for edificio, cantidad in cantidades.items():
        _campo(pagina, g, edificio).fill(cantidad)


def _dicen(pagina, g, cifras) -> None:
    """Los campos de Muros E1, E2 y E3 dicen `cifras`."""
    for edificio, cifra in zip(MUROS, cifras, strict=True):
        expect(_campo(pagina, g, edificio)).to_have_value(cifra)


def _le_tocan(pagina, g, textos) -> None:
    """«Le toca» de Muros E1, E2 y E3 dice `textos`."""
    for edificio, texto in zip(MUROS, textos, strict=True):
        expect(_renglon(pagina, g, edificio).locator("[data-referencia]")).to_have_text(texto)


def _hay(pagina, texto, en_opus=None) -> None:
    """El encabezado dice la existencia (`texto`) y, si no es la de Opus, su equivalente."""
    expect(pagina.locator("[data-existencia]")).to_have_text(texto)
    equivalente = pagina.locator("[data-existencia-en-opus]")
    if en_opus is None:
        expect(equivalente).to_be_hidden()
    else:
        expect(equivalente).to_be_visible()
        expect(equivalente).to_have_text(en_opus)


def _aviso(pagina):
    """«Convirtiendo las cantidades…», junto al selector."""
    return pagina.locator("[data-selector-de-unidad] [data-convirtiendo]")


def _una_peticion(pedidas, entradas: int) -> None:
    """Se le pidió al almacén una sola conversión, la de varias cantidades, con `entradas`."""
    assert [(p.method, p.url.split("/unidades/")[1]) for p in pedidas] == [
        ("POST", "convertir/varias/")
    ]
    assert len(pedidas[0].post_data_json["entradas"]) == entradas
    pedidas.clear()


def _ninguna_peticion(pedidas) -> None:
    assert pedidas == []


def _registrar(pagina) -> None:
    pagina.get_by_role("button", name="Registrar salidas").click()
    pagina.wait_for_url(lambda url: "/salidas/nueva/" not in url)


def _registradas(g) -> list:
    """[(partida, cantidad, unidad)] de las salidas de la obra, en el orden en que salieron."""
    return [(s.partida, s.cantidad, s.unidad) for s in salidas.de_la_obra(g.obra).order_by("pk")]


def _rechazado(pagina, mensaje) -> None:
    """El envío volvió con su error, y la página vuelve a abrir."""
    expect(pagina.locator("[data-salida-por-concepto] .nonfield")).to_have_text(mensaje)


# ───── Una sola petición por cambio de unidad ─────


def test_elegir_kilo_convierte_los_campos_escritos_con_una_peticion_y_se_registra_en_kilo(
    salida, g, cemento, kilo, pedidas
):
    _escribir(salida, g, {1: "4", 2: "6"})

    _selector(salida).select_option(str(kilo.pk))

    _dicen(salida, g, ["200", "300", ""])
    _una_peticion(pedidas, 2)
    _hay(salida, "hay 750 kilo", "= 15 bulto de Opus")
    # Las de las demás unidades se quitan (sin JavaScript se ven: `test_salida_por_concepto.py`).
    expect(salida.locator("[data-equivale]")).to_have_count(0)
    _le_tocan(salida, g, ["200 kilo", "300 kilo", "250 kilo"])
    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("200"), "kilo"), (g.muros(2), D("300"), "kilo")]
    assert libro.existencia(cemento) == D("5")


def test_de_vuelta_a_bulto_convierte_con_una_peticion_y_lee_todo_en_bulto(salida, g, kilo, pedidas):
    _escribir(salida, g, {1: "4", 2: "6"})
    _selector(salida).select_option(str(kilo.pk))
    _dicen(salida, g, ["200", "300", ""])
    pedidas.clear()

    _selector(salida).select_option("")

    _dicen(salida, g, ["4", "6", ""])
    _una_peticion(pedidas, 2)
    _hay(salida, "hay 15 bulto")
    _le_tocan(salida, g, ["4 bulto", "6 bulto", "5 bulto"])


def test_lo_escrito_en_kilo_hasta_la_existencia_no_pasa_de_ella_en_caja(
    salida, g, kilo, caja, pedidas
):
    _selector(salida).select_option(str(kilo.pk))
    _hay(salida, "hay 750 kilo", "= 15 bulto de Opus")
    _ninguna_peticion(pedidas)
    _escribir(salida, g, {1: "750"})  # toda la existencia

    _selector(salida).select_option(str(caja.pk))

    # El máx de origen también va en kilo: 750 no pasaba de él.
    _dicen(salida, g, ["2.1428571428", "", ""])
    _una_peticion(pedidas, 1)


def test_toda_la_existencia_en_caja_va_hacia_abajo_y_se_registra(salida, g, cemento, caja):
    _escribir(salida, g, {1: "15"})

    _selector(salida).select_option(str(caja.pk))

    # No 2.1428571429, que son 15.0000000003 bulto.
    _dicen(salida, g, ["2.1428571428", "", ""])
    _hay(salida, "hay 2.1429 caja", "= 15 bulto de Opus")
    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("2.1428571428"), "caja")]


def test_lo_que_ya_pasaba_de_la_existencia_se_convierte_tal_cual(salida, g, caja):
    _escribir(salida, g, {1: "16"})

    _selector(salida).select_option(str(caja.pk))

    _dicen(salida, g, ["2.2857142857", "", ""])


def test_tres_campos_que_suman_la_existencia_en_caja_se_registran_y_la_ultima_se_lleva_el_resto(
    salida, g, cemento, caja
):
    """0.7142857143 caja son 5.0000000001 bulto: las tres suman 15.0000000003, la existencia
    salvo el residuo de convertir (spec #781, D5). La última se lleva lo que queda."""
    _escribir(salida, g, {1: "5", 2: "5", 3: "5"})  # los 15 bulto

    _selector(salida).select_option(str(caja.pk))

    _dicen(salida, g, ["0.7142857143", "0.7142857143", "0.7142857143"])
    _registrar(salida)
    assert _registradas(g) == [(g.muros(e), D("0.7142857143"), "caja") for e in MUROS]
    ultima = salidas.de_la_obra(g.obra).latest("pk")
    assert ultima.cantidad_en_opus == D("4.9999999998")
    assert Movimiento.objects.filter(insumo=cemento).latest("pk").saldo == D("0")


def test_tres_campos_en_caja_que_de_verdad_rebasan_la_existencia_vuelven_en_caja(
    salida, g, cemento, caja
):
    """5, 5 y 6 bulto en caja suman 15.9999999999 bulto: no es un residuo de convertir."""
    _escribir(salida, g, {1: "5", 2: "5", 3: "6"})

    _selector(salida).select_option(str(caja.pk))

    _dicen(salida, g, ["0.7142857143", "0.7142857143", "0.8571428571"])
    salida.get_by_role("button", name="Registrar salidas").click()
    _rechazado(
        salida,
        "Entre todas las partidas salen 15.9999999999 bulto y hay 15 bulto en el almacén: no se "
        "registró ninguna.",
    )
    assert _registradas(g) == []
    expect(_selector(salida)).to_have_value(str(caja.pk))
    _dicen(salida, g, ["0.7142857143", "0.7142857143", "0.8571428571"])
    _hay(salida, "hay 2.1429 caja", "= 15 bulto de Opus")
    _le_tocan(salida, g, ["0.5714 caja", "0.8571 caja", "0.7143 caja"])


def test_tres_campos_que_suman_la_existencia_en_kilo_se_registran(salida, g, cemento, kilo):
    _escribir(salida, g, {1: "5", 2: "5", 3: "5"})

    _selector(salida).select_option(str(kilo.pk))

    _dicen(salida, g, ["250", "250", "250"])
    _registrar(salida)
    assert [cantidad for _, cantidad, _ in _registradas(g)] == [D("250"), D("250"), D("250")]
    assert libro.existencia(cemento) == D("0")


def test_sin_nada_escrito_elegir_kilo_no_pide_nada_y_lee_todo_en_kilo(salida, g, kilo, pedidas):
    _selector(salida).select_option(str(kilo.pk))

    _hay(salida, "hay 750 kilo", "= 15 bulto de Opus")
    expect(_renglon(salida, g, 1).locator("[data-referencia]")).to_have_text("200 kilo")
    _ninguna_peticion(pedidas)


def test_tras_una_salida_en_kilo_abre_en_kilo_sin_pedir_nada_y_de_vuelta_a_bulto_convierte(
    navegador, g, almacenista, cemento, kilo, caja, pedidas
):
    salidas.registrar(almacenista, cemento, g.muros(1), D("50"), unidad=kilo, recibe="Lalo")
    pagina = _abrir(navegador, g, almacenista, cemento, pedidas)

    # Quedan 14 bulto y a Muros E1 le tocan 3.
    expect(_selector(pagina)).to_have_value(str(kilo.pk))
    _hay(pagina, "hay 700 kilo", "= 14 bulto de Opus")
    _le_tocan(pagina, g, ["150 kilo", "300 kilo", "250 kilo"])
    _ninguna_peticion(pedidas)
    _escribir(pagina, g, {1: "100"})

    _selector(pagina).select_option("")

    _dicen(pagina, g, ["2", "", ""])
    _una_peticion(pedidas, 1)
    _hay(pagina, "hay 14 bulto")
    _registrar(pagina)
    assert _registradas(g)[1:] == [(g.muros(1), D("2"), "bulto")]


# ───── «Otra unidad…» sin salir de la página ─────


def _ventana(pagina):
    return pagina.locator("dialog[data-ventana-de-unidad]")


def _abrir_la_ventana(pagina):
    pagina.locator("[data-salida-por-concepto] [data-otra-unidad]").click()
    ventana = _ventana(pagina)
    expect(ventana).to_be_visible()
    return ventana


def _dar_de_alta_saco(pagina):
    """Da de alta «1 saco = 0.0672 bulto» en la ventana y la devuelve."""
    ventana = _abrir_la_ventana(pagina)
    ventana.locator("[data-ventana-nombre]").fill("saco")
    ventana.locator("[data-ventana-factor]").fill("0.0672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()


def _saco(cemento):
    return next(u for u in unidades.de(cemento) if u.nombre == "saco")


def test_dar_de_alta_saco_la_elige_y_convierte_todo_con_una_peticion_sin_salir_de_la_pagina(
    salida, g, cemento, pedidas
):
    _escribir(salida, g, {1: "4", 2: "6"})
    salida.locator("textarea[name=nota]").fill("Para el colado")
    direccion = salida.url

    ventana = _abrir_la_ventana(salida)

    assert salida.url == direccion
    ventana.locator("[data-ventana-nombre]").fill("saco")
    ventana.locator("[data-ventana-factor]").fill("0.0672")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()
    expect(_selector(salida)).to_have_value(str(_saco(cemento).pk))
    expect(_selector(salida).locator("option:checked")).to_have_text("1 saco = 0.0672 bulto")
    _dicen(salida, g, ["59.5238095238", "89.2857142857", ""])
    # Los dos campos, la existencia y los tres «Le toca».
    _una_peticion(pedidas, 6)
    _hay(salida, "hay 223.2143 saco", "= 15 bulto de Opus")
    _le_tocan(salida, g, ["59.5238 saco", "89.2857 saco", "74.4048 saco"])
    expect(salida.locator("input[name=otro]")).to_have_value("Juan Pérez")
    expect(salida.locator("textarea[name=nota]")).to_have_value("Para el colado")
    assert salida.evaluate("window.sinRecargar === true")


def test_lo_convertido_a_la_dada_de_alta_se_registra_en_ella(salida, g, cemento):
    _escribir(salida, g, {1: "4", 2: "6"})
    salida.locator("textarea[name=nota]").fill("Para el colado")

    _dar_de_alta_saco(salida)

    _dicen(salida, g, ["59.5238095238", "89.2857142857", ""])
    _registrar(salida)
    registradas = list(salidas.de_la_obra(g.obra).order_by("pk"))
    assert [(s.partida, s.cantidad, s.unidad, s.cantidad_en_opus) for s in registradas] == [
        (g.muros(1), D("59.5238095238"), "saco", D("4")),
        (g.muros(2), D("89.2857142857"), "saco", D("6")),
    ]
    assert [(s.recibe, s.nota) for s in registradas] == [("Juan Pérez", "Para el colado")] * 2
    assert libro.existencia(cemento) == D("5")


def test_cancelar_la_ventana_no_cambia_ni_pide_nada(salida, g, pedidas):
    _escribir(salida, g, {1: "4"})
    ventana = _abrir_la_ventana(salida)

    ventana.locator("[data-ventana-cancelar]").click()

    expect(ventana).to_be_hidden()
    expect(_selector(salida)).to_have_value("")
    _dicen(salida, g, ["4", "", ""])
    _hay(salida, "hay 15 bulto")
    _ninguna_peticion(pedidas)


def test_elegir_en_la_ventana_la_que_ya_tiene_convierte_como_elegirla_en_la_lista(salida, g, kilo):
    _escribir(salida, g, {1: "4"})
    ventana = _abrir_la_ventana(salida)
    ventana.locator("[data-ventana-nombre]").fill("kilo")

    ventana.locator("[data-ventana-catalogo]").get_by_role("button", name="Elegir").click()

    expect(ventana).to_be_hidden()
    expect(_selector(salida)).to_have_value(str(kilo.pk))
    _dicen(salida, g, ["200", "", ""])
    _hay(salida, "hay 750 kilo", "= 15 bulto de Opus")


def test_toda_la_existencia_pasa_a_la_dada_de_alta_y_de_ella_a_caja_hacia_abajo(
    salida, g, cemento, caja
):
    _escribir(salida, g, {1: "15"})

    _dar_de_alta_saco(salida)

    # El máx en saco, hacia abajo: no 223.2142857143.
    _dicen(salida, g, ["223.2142857142", "", ""])

    _selector(salida).select_option(str(caja.pk))

    # El máx también va desde la recién dada de alta: no 2.1428571429.
    _dicen(salida, g, ["2.1428571428", "", ""])
    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("2.1428571428"), "caja")]


def test_sin_nada_escrito_dar_de_alta_saco_pide_solo_la_existencia_y_le_toca(salida, g, pedidas):
    _dar_de_alta_saco(salida)

    _hay(salida, "hay 223.2143 saco", "= 15 bulto de Opus")
    _le_tocan(salida, g, ["59.5238 saco", "89.2857 saco", "74.4048 saco"])
    _una_peticion(pedidas, 4)
    _dicen(salida, g, ["", "", ""])


def test_la_dada_de_alta_lee_la_existencia_y_le_toca_exactas_y_no_lo_que_se_lee(
    navegador, g, almacenista, cemento, kilo, caja, pedidas
):
    """Hay 13.99996 bulto, que se leen «hay 14 bulto», y a Muros E1 le tocan 2.99996, que se leen
    «3 bulto»: en saco, 208.3327 y 44.6423, no 208.3333 ni 44.6429 (lo que da convertir lo que se
    lee)."""
    salidas.registrar(almacenista, cemento, g.muros(1), D("1.00004"), recibe="Lalo")
    pagina = _abrir(navegador, g, almacenista, cemento, pedidas)
    _hay(pagina, "hay 14 bulto")

    _dar_de_alta_saco(pagina)

    _hay(pagina, "hay 208.3327 saco", "= 14 bulto de Opus")
    expect(_renglon(pagina, g, 1).locator("[data-referencia]")).to_have_text("44.6423 saco")

    # Control, en una de la lista.
    _selector(pagina).select_option(str(kilo.pk))

    _hay(pagina, "hay 699.998 kilo", "= 14 bulto de Opus")
    expect(_renglon(pagina, g, 1).locator("[data-referencia]")).to_have_text("149.998 kilo")


# ───── Mientras convierte, no se registra ─────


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


def _no_se_recargo(pagina) -> bool:
    return pagina.evaluate("window.sinRecargar === true")


def test_mientras_convierte_registrar_no_registra_y_al_llegar_registra_lo_convertido(
    salida, g, cemento, kilo
):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _selector(salida).select_option(str(kilo.pk))
    _esperar(salida, detenidas, 1)

    salida.get_by_role("button", name="Registrar salidas").click()

    expect(_aviso(salida)).to_be_visible()
    expect(_aviso(salida)).to_have_text("Convirtiendo las cantidades…")
    _hay(salida, "hay 15 bulto")
    expect(_renglon(salida, g, 1).locator("[data-referencia]")).to_have_text("4 bulto")
    _soltar(salida, detenidas[0])
    expect(_aviso(salida)).to_be_hidden()
    _dicen(salida, g, ["200", "", ""])
    _hay(salida, "hay 750 kilo", "= 15 bulto de Opus")
    expect(_renglon(salida, g, 1).locator("[data-referencia]")).to_have_text("200 kilo")
    assert _no_se_recargo(salida)
    assert _registradas(g) == []
    assert libro.existencia(cemento) == D("15")

    _registrar(salida)
    # No 4 kilo (0.08 bulto).
    assert _registradas(g) == [(g.muros(1), D("200"), "kilo")]
    assert libro.existencia(cemento) == D("11")


def test_mientras_convierte_enter_en_un_campo_no_envia(salida, g, cemento, kilo):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _selector(salida).select_option(str(kilo.pk))
    _esperar(salida, detenidas, 1)

    _campo(salida, g, 1).press("Enter")

    expect(_aviso(salida)).to_have_text("Convirtiendo las cantidades…")
    _soltar(salida, detenidas[0])
    _dicen(salida, g, ["200", "", ""])
    assert _no_se_recargo(salida)
    assert _registradas(g) == []

    # Control: ya convertido, Enter sí envía.
    _campo(salida, g, 1).press("Enter")
    salida.wait_for_url(lambda url: "/salidas/nueva/" not in url)
    assert _registradas(g) == [(g.muros(1), D("200"), "kilo")]


def test_lo_escrito_en_un_campo_vacio_mientras_convierte_va_en_la_unidad_nueva(
    salida, g, cemento, kilo
):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _selector(salida).select_option(str(kilo.pk))
    _esperar(salida, detenidas, 1)

    _escribir(salida, g, {3: "5"})
    _soltar(salida, detenidas[0])

    _dicen(salida, g, ["200", "", "5"])
    _registrar(salida)
    # Muros E3, 5 kilo (0.1 bulto), no 5 bulto.
    assert _registradas(g) == [(g.muros(1), D("200"), "kilo"), (g.muros(3), D("5"), "kilo")]
    assert libro.existencia(cemento) == D("10.9")


def test_mientras_convierte_a_la_dada_de_alta_no_registra(salida, g, cemento):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _dar_de_alta_saco(salida)
    _esperar(salida, detenidas, 1)

    salida.get_by_role("button", name="Registrar salidas").click()

    expect(_aviso(salida)).to_have_text("Convirtiendo las cantidades…")
    _soltar(salida, detenidas[0])
    _dicen(salida, g, ["59.5238095238", "", ""])
    assert _no_se_recargo(salida)
    assert _registradas(g) == []

    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("59.5238095238"), "saco")]


def test_ya_convertido_registra_al_primer_clic_sin_aviso(salida, g, kilo):
    _escribir(salida, g, {1: "4"})
    _selector(salida).select_option(str(kilo.pk))
    _dicen(salida, g, ["200", "", ""])
    expect(_aviso(salida)).to_be_hidden()

    _registrar(salida)

    assert _registradas(g) == [(g.muros(1), D("200"), "kilo")]


# ───── La que falla, llega tarde o no se puede pedir ─────


def test_si_la_conversion_falla_todo_se_queda_en_bulto_y_se_registra_en_bulto(
    salida, g, cemento, kilo
):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _selector(salida).select_option(str(kilo.pk))
    _esperar(salida, detenidas, 1)
    expect(_aviso(salida)).to_be_visible()

    detenidas[0].fulfill(status=500, body="")

    expect(_aviso(salida)).to_be_hidden()
    expect(_selector(salida)).to_have_value("")
    expect(_selector(salida).locator("option:checked")).to_have_text("bulto (de Opus)")
    _dicen(salida, g, ["4", "", ""])
    _hay(salida, "hay 15 bulto")
    expect(_renglon(salida, g, 1).locator("[data-referencia]")).to_have_text("4 bulto")
    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("4"), "bulto")]


def test_la_ultima_unidad_elegida_manda_y_su_espera_sigue_hasta_que_llega(
    salida, g, cemento, kilo, caja
):
    _escribir(salida, g, {1: "4"})
    detenidas = _detener_las_conversiones(salida)
    _selector(salida).select_option(str(kilo.pk))
    _esperar(salida, detenidas, 1)
    _selector(salida).select_option(str(caja.pk))
    _esperar(salida, detenidas, 2)

    _soltar(salida, detenidas[0])
    salida.evaluate("() => new Promise((listo) => setTimeout(listo, 200))")

    # Llegó la de kilo: nada cambia y sigue la espera, la de caja.
    _dicen(salida, g, ["4", "", ""])
    _hay(salida, "hay 15 bulto")
    expect(_aviso(salida)).to_be_visible()

    _soltar(salida, detenidas[1])

    expect(_aviso(salida)).to_be_hidden()
    _dicen(salida, g, ["0.5714285714", "", ""])
    _hay(salida, "hay 2.1429 caja", "= 15 bulto de Opus")
    _registrar(salida)
    assert _registradas(g) == [(g.muros(1), D("0.5714285714"), "caja")]


def _no_es_cifra(campo) -> bool:
    """El navegador no lee lo tecleado como cifra: el campo numérico lo da vacío y marcado."""
    return campo.evaluate("(campo) => campo.validity.badInput")


def test_con_algo_tecleado_que_no_es_cifra_no_se_pide_nada_y_el_selector_regresa(
    salida, g, kilo, pedidas
):
    _campo(salida, g, 1).press_sequentially("2e")  # `fill` no escribe texto en un campo numérico
    _escribir(salida, g, {2: "6"})
    assert _no_es_cifra(_campo(salida, g, 1))

    _selector(salida).select_option(str(kilo.pk))

    expect(_selector(salida)).to_have_value("")
    expect(_campo(salida, g, 2)).to_have_value("6")
    assert _no_es_cifra(_campo(salida, g, 1))  # sigue con «2e»
    _hay(salida, "hay 15 bulto")
    _ninguna_peticion(pedidas)

    # Control: con una cifra sí convierte, desde bulto.
    _escribir(salida, g, {1: "2"})
    _selector(salida).select_option(str(kilo.pk))

    _dicen(salida, g, ["100", "300", ""])
    _una_peticion(pedidas, 2)


def test_antes_de_publicar_caja_convierte(salida, g, caja):
    """El control de la que deja de aplicar: con la página abierta antes de publicar, caja sí
    convierte."""
    _escribir(salida, g, {1: "4"})

    _selector(salida).select_option(str(caja.pk))

    _dicen(salida, g, ["0.5714285714", "", ""])


def test_la_que_dejo_de_aplicar_con_la_pagina_abierta_no_se_convierte_y_nada_se_vacia(
    salida, g, caja
):
    _escribir(salida, g, {1: "4"})
    # El cemento se publica en KG y se toma la del archivo: kilo y caja dejan de aplicar.
    tomar_la_unidad_del_archivo(g, "KG")

    with salida.expect_response(
        lambda respuesta: "/unidades/convertir/varias/" in respuesta.url
    ) as rechazo:
        _selector(salida).select_option(str(caja.pk))

    assert rechazo.value.status == 400  # la ruta no la convierte
    expect(_selector(salida)).to_have_value("")
    expect(_selector(salida).locator("option:checked")).to_have_text("bulto (de Opus)")
    _dicen(salida, g, ["4", "", ""])
    _hay(salida, "hay 15 bulto")


def test_abierta_despues_de_publicar_ofrece_solo_las_que_aplican(
    navegador, g, almacenista, cemento, kilo, caja, pedidas
):
    tomar_la_unidad_del_archivo(g, "KG")
    unidades.definir(g.compras, g.insumo("MAT-CEM"), "COSTAL", D("50"))

    pagina = _abrir(navegador, g, almacenista, cemento, pedidas)

    # Ni kilo ni caja, y ninguna «(ya no aplica)»: es una salida nueva.
    expect(_selector(pagina).locator("option")).to_have_text(["KG (de Opus)", "1 COSTAL = 50 KG"])
