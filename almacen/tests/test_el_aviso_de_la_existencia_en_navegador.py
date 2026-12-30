"""El aviso «Rebasa la existencia» de la salida a una partida (paso 3) y de «Enviar a otro almacén»,
en Chromium (fixture `navegador`; #781, D7): compara lo tecleado con lo que acepta el almacén en la
unidad elegida (data-acepta, static/js/capturas.js) y escribe esa cifra hacia abajo a 4 decimales,
con su equivalente en Opus. «Máx» sigue escribiendo el tope hacia abajo a los 10 decimales del
campo. Sin JavaScript, lo que se ve: `test_pantallas_de_salidas.py` y
`test_pantallas_de_traspasos.py`.

El caso base: el piso cerámico MAT-PIS en M2 con «1 PZA = 0.1666666667 M2» y 10 M2 (60 PZA son
10.000000002 M2, y el almacén las registra: se llevan los 10); el cemento gris MAT-CEM con 15 bulto,
«caja» (1 caja = 7 bulto: 2.1428571428|57… caja) y «kilo» (1 kilo = 0.02 bulto: 750 kilo); la arena
MAT-ARE con 15 m3 y sin unidades de compra."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import almacenes, libro, salidas, traspasos, unidades
from almacen.tests.test_salidas import _piso, obra_con_almacen

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DEL_PISO = "Rebasa la existencia: 60 PZA = 10 M2 de Opus."


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def piso(g):
    """El piso y su unidad PZA."""
    return _piso(g)


@pytest.fixture
def cemento(g):
    """El cemento, su caja y su kilo."""
    cemento = g.entra("MAT-CEM", "15")
    caja = unidades.definir(g.almacenista, cemento, "caja", D("7"))
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    return cemento, caja, kilo


def _salida(navegador, g, insumo):
    """La captura de la salida del insumo a Muros del Edificio 1, abierta por el almacenista, con
    «Lalo» como quien recibe."""
    pagina = navegador(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    pagina.goto(f"{url}?insumo={insumo.pk}&p={g.muros(1).pk}")
    pagina.locator("[data-captura] input[name=otro]").fill("Lalo")
    return pagina


def _en(pagina, unidad) -> None:
    """Elige `unidad` (None: la de Opus) con el campo vacío: no hay qué convertir."""
    pagina.locator("[data-captura] select[name=unidad]").select_option(
        "" if unidad is None else str(unidad.pk)
    )


def _cantidad(captura):
    return captura.locator("input[name^=cantidad]")


def _aviso(captura):
    """El aviso de que rebasa, recortado a su elemento: las unidades de la lista también traen
    su texto en data-aviso."""
    return captura.locator("p[data-aviso]")


def _avisa(captura, cantidad: str, texto: str | None) -> None:
    """Escribe `cantidad`: el aviso dice `texto` o, con None, no sale."""
    _cantidad(captura).fill(cantidad)
    if texto is None:
        expect(_aviso(captura)).to_be_hidden()
    else:
        expect(_aviso(captura)).to_be_visible()
        expect(_aviso(captura)).to_have_text(texto)


def _registrar(pagina) -> None:
    pagina.get_by_role("button", name="Registrar salida").click()
    pagina.wait_for_url(lambda url: "/salidas/nueva/" not in url)


# ───── En la salida, lo que el almacén registra no avisa ─────


def test_60_piezas_no_avisan_y_se_registran_dejando_el_almacen_en_cero(navegador, g, piso):
    insumo, pza = piso
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, pza)

    _avisa(captura, "60", None)

    _registrar(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.cantidad, salida.unidad, salida.cantidad_en_opus) == (D("60"), "PZA", D("10"))
    assert libro.existencia(insumo) == 0


def test_60_0001_y_61_piezas_avisan_con_60_piezas(navegador, g, piso):
    insumo, pza = piso
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, pza)
    _avisa(captura, "60", None)  # control: la misma captura, sin rebasar

    _avisa(captura, "60.0001", DEL_PISO)
    _avisa(captura, "61", DEL_PISO)


def test_max_en_piezas_escribe_el_tope_hacia_abajo_sin_aviso(navegador, g, piso):
    insumo, pza = piso
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, pza)

    captura.locator("[data-maximo]").click()

    expect(_cantidad(captura)).to_have_value("59.999999988")
    expect(_aviso(captura)).to_be_hidden()
    _avisa(captura, "61", DEL_PISO)  # control: el aviso sí sale en la misma captura


def test_en_la_de_opus_10_m2_no_avisan_y_10_0001_si(navegador, g, piso):
    insumo, _ = piso
    captura = _salida(navegador, g, insumo).locator("[data-captura]")

    _avisa(captura, "10", None)
    _avisa(captura, "10.0001", "Rebasa la existencia: 10 M2.")


# ───── El aviso dice su máx hacia abajo, y «Máx» no cambia ─────


def test_en_caja_el_aviso_dice_2_1428_y_2_1428_no_avisa(navegador, g, cemento):
    insumo, caja, _ = cemento
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, caja)

    _avisa(captura, "2.1429", "Rebasa la existencia: 2.1428 caja = 15 bulto de Opus.")
    _avisa(captura, "2.1428", None)


def test_max_en_caja_escribe_2_1428571428_sin_aviso(navegador, g, cemento):
    insumo, caja, _ = cemento
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, caja)

    captura.locator("[data-maximo]").click()

    expect(_cantidad(captura)).to_have_value("2.1428571428")
    expect(_aviso(captura)).to_be_hidden()


def test_en_kilo_750_0001_avisan_con_750_y_750_no(navegador, g, cemento):
    insumo, _, kilo = cemento
    pagina = _salida(navegador, g, insumo)
    captura = pagina.locator("[data-captura]")
    _en(pagina, kilo)

    _avisa(captura, "750.0001", "Rebasa la existencia: 750 kilo = 15 bulto de Opus.")
    _avisa(captura, "750", None)


# ───── Lo mismo en «Enviar a otro almacén» y en una unidad recién dada de alta ─────


def test_enviar_a_otro_almacen_61_piezas_avisan_y_60_se_envian(navegador, g, piso):
    insumo, pza = piso
    alameda = obra_con_almacen("Alameda")
    pagina = navegador(g.almacenista)
    pagina.goto(reverse("almacen:enviar_traspaso", args=[g.obra.pk]))
    selector = pagina.locator(f"[data-selector-de-unidad='{insumo.pk}']")
    renglon = pagina.locator("tr[data-captura]").filter(has=selector)
    pagina.locator("select[name=almacen]").select_option(str(almacenes.de(alameda.obra).pk))
    renglon.locator("select").select_option(str(pza.pk))

    _avisa(renglon, "61", DEL_PISO)
    _avisa(renglon, "60", None)

    pagina.get_by_role("button", name="Enviar").click()
    pagina.wait_for_url(lambda url: "/traspasos/enviar/" not in url)
    (traspaso,) = traspasos.en_transito(g.obra)
    (renglon_enviado,) = traspaso.renglones.all()
    assert (renglon_enviado.enviada, renglon_enviado.nombre_de_unidad) == (D("60"), "PZA")
    assert libro.existencia(insumo) == 0


def test_la_caja_dada_de_alta_en_la_salida_avisa_con_2_1428(navegador, g):
    arena = g.entra("MAT-ARE", "15")
    pagina = _salida(navegador, g, arena)
    captura = pagina.locator("[data-captura]")
    captura.locator("[data-otra-unidad]").click()
    ventana = pagina.locator("dialog[data-ventana-de-unidad]")
    expect(ventana).to_be_visible()
    ventana.locator("[data-ventana-nombre]").fill("caja")
    ventana.locator("[data-ventana-factor]").fill("7")
    ventana.locator("[data-ventana-agregar]").click()
    expect(ventana).to_be_hidden()
    (caja,) = unidades.de(arena)
    expect(captura.locator("select[name=unidad]")).to_have_value(str(caja.pk))
    expect(captura.locator("[data-muestra=nombre]")).to_have_text("caja")

    _avisa(captura, "2.1429", "Rebasa la existencia: 2.1428 caja = 15 m3 de Opus.")
    _avisa(captura, "2.1428", None)
    # Pasa del máx (2.1428571428) por menos que el resto que acepta el almacén: no avisa.
    _avisa(captura, "2.142857143", None)
