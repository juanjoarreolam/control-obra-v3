"""Con JavaScript, el botón de las dos salidas, a una partida y a varios conceptos, se deshabilita
al enviar solo si el envío salió (spec #61, ticket #67; static/js/enviar-una-vez.js), en Chromium
(fixture `navegador`): mientras la app convierte la unidad, tocarlo no envía ni lo deja
deshabilitado, ni después de correr los temporizadores pendientes, y al terminar la conversión un
toque registra la salida. Mientras sube una foto el botón está deshabilitado, y al terminar se
habilita, como hoy (static/js/fotos-de-avance.js). Sin conexión el envío no sale: lo dice junto al
botón y lo escrito sigue ahí. Es solo una ayuda: la garantía es el registro
común del doble envío (ADR 0032; `test_salida_una_vez.py`).

Datos: `almacen.tests.salida_una_vez`, con 20 bultos de cemento y «1 caja = 7 bulto»: 2 caja son
14 bulto."""

from decimal import Decimal as D

import pytest
from playwright.sync_api import expect

from almacen import salidas, unidades
from almacen.tests.salida_una_vez import a_la_partida, a_varios_conceptos, con_requisiciones
from almacen.tests.test_salidas import obra_con_almacen
from tests import conversion_detenida
from tests.bucket_en_el_navegador import (
    Retenidas,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    fotos,
)
from tests.envio_retenido import correr_los_temporizadores

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

VARIAS = "**/unidades/convertir/varias/"


@pytest.fixture
def g():
    g = obra_con_almacen()
    with con_requisiciones(g):
        yield g


@pytest.fixture
def cemento(g):
    return g.entra("MAT-CEM", "20")


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.almacenista, cemento, "caja", D("7"))


def _salio(pagina) -> None:
    pagina.wait_for_url(lambda url: "/salidas/nueva/" not in url)


def _detener_las_de_varias(pagina) -> list:
    """Las conversiones de la salida a varios conceptos, detenidas hasta que la prueba las
    suelte."""
    detenidas = []
    pagina.route(VARIAS, lambda ruta: detenidas.append(ruta))
    return detenidas


def _soltar_la_de_varias(pagina, una) -> None:
    with pagina.expect_response(lambda respuesta: "/unidades/convertir/varias/" in respuesta.url):
        una.continue_()


def test_a_una_partida_mientras_convierte_el_boton_no_se_queda_deshabilitado(
    navegador, g, cemento, caja
):
    pagina = navegador(g.almacenista)
    pagina.goto(a_la_partida(g, cemento, g.muros(1)))
    pagina.locator("[data-captura] input[name=otro]").fill("Don Chuy")
    conversion_detenida.marcar(pagina)
    unidad = pagina.locator("[data-captura] select[name=unidad]")
    cantidad = pagina.locator("[data-captura] input[name=cantidad]")
    unidad.select_option(str(caja.pk))  # con el campo vacío: no hay qué convertir
    cantidad.fill("2")
    detenidas = conversion_detenida.detener(pagina)
    unidad.select_option("")  # a bulto: convierte
    conversion_detenida.esperar(pagina, detenidas, 1)
    boton = pagina.get_by_role("button", name="Registrar salida")

    boton.click()
    correr_los_temporizadores(pagina)

    assert conversion_detenida.no_se_recargo(pagina)  # la espera de la conversión lo canceló
    expect(boton).to_be_enabled()
    assert not salidas.de_la_obra(g.obra).exists()
    conversion_detenida.soltar(pagina, detenidas[0])
    expect(cantidad).to_have_value("14")

    boton.click()

    _salio(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.cantidad, salida.unidad) == (g.muros(1), 14, "bulto")


def test_a_varios_conceptos_mientras_convierte_el_boton_no_se_queda_deshabilitado(
    navegador, g, cemento, caja
):
    pagina = navegador(g.almacenista)
    pagina.goto(a_varios_conceptos(g, cemento))
    pagina.locator("input[name=otro]").fill("Don Chuy")
    conversion_detenida.marcar(pagina)
    unidad = pagina.locator("[data-salida-por-concepto] select[name=unidad]")
    de_muros_1 = pagina.locator(f'[data-concepto="{g.muros(1).pk}"] [data-campo] input')
    unidad.select_option(str(caja.pk))  # con los campos vacíos: no hay qué convertir
    de_muros_1.fill("2")
    detenidas = _detener_las_de_varias(pagina)
    unidad.select_option("")  # a bulto: convierte
    conversion_detenida.esperar(pagina, detenidas, 1)
    boton = pagina.get_by_role("button", name="Registrar salidas")

    boton.click()
    correr_los_temporizadores(pagina)

    assert conversion_detenida.no_se_recargo(pagina)
    expect(boton).to_be_enabled()
    assert not salidas.de_la_obra(g.obra).exists()
    _soltar_la_de_varias(pagina, detenidas[0])
    expect(de_muros_1).to_have_value("14")

    boton.click()

    _salio(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.cantidad, salida.unidad) == (g.muros(1), 14, "bulto")


@pytest.mark.parametrize("cual", ["a una partida", "a varios conceptos"])
def test_mientras_sube_una_foto_el_boton_esta_deshabilitado_y_al_terminar_se_habilita(
    navegador, g, cemento, archivos_en_memoria, settings, cual
):
    admitir_el_bucket(settings)
    retenidas = Retenidas()
    pagina = navegador(g.almacenista)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, retenidas)
    if cual == "a una partida":
        pagina.goto(a_la_partida(g, cemento, g.muros(1)))
        boton = pagina.get_by_role("button", name="Registrar salida")
        pagina.locator("[data-captura] input[name=cantidad]").fill("3")
    else:
        pagina.goto(a_varios_conceptos(g, cemento))
        boton = pagina.get_by_role("button", name="Registrar salidas")
        pagina.locator(f'[data-concepto="{g.muros(1).pk}"] [data-campo] input').fill("3")
    pagina.locator("input[name=otro]").fill("Don Chuy")
    expect(boton).to_be_enabled()  # control: antes de elegir la foto, sí se toca

    pagina.locator("[data-fotos]").set_input_files(files=fotos(1, "salida"))

    expect(boton).to_be_disabled()
    expect(pagina.locator("[data-fotos]")).to_be_disabled()
    retenidas.soltar()
    expect(pagina.locator("[data-estado-fotos]")).to_have_text("1 de 5 fotos listas.")
    expect(boton).to_be_enabled()
    expect(pagina.locator("[data-fotos]")).to_be_enabled()
    # Y con la foto lista, un toque registra la salida con ella.
    boton.click()
    _salio(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    assert [foto.clave for foto in salida.fotos.all()] == list(archivos_en_memoria.objetos)
    assert salida.cantidad == 3


SIN_CONEXION = (
    "Sin conexión: no se registró nada. Lo que escribiste sigue aquí; "
    "vuelve a intentarlo cuando tengas señal."
)


def test_sin_conexion_no_se_envia_lo_dice_y_con_senal_un_toque_registra(navegador, g, cemento):
    pagina = navegador(g.almacenista)
    pagina.goto(a_la_partida(g, cemento, g.muros(1)))
    cantidad = pagina.locator("[data-captura] input[name=cantidad]")
    cantidad.fill("3")
    pagina.locator("[data-captura] input[name=otro]").fill("Don Chuy")
    conversion_detenida.marcar(pagina)
    boton = pagina.get_by_role("button", name="Registrar salida")
    aviso = pagina.locator("form[data-enviar-una-vez]").get_by_role("alert")

    pagina.context.set_offline(True)
    for _ in range(2):  # dos toques, un solo aviso
        boton.click()
        correr_los_temporizadores(pagina)
        expect(aviso).to_have_text(SIN_CONEXION)

    expect(aviso).to_be_in_viewport()
    assert conversion_detenida.no_se_recargo(pagina)
    expect(cantidad).to_have_value("3")
    expect(boton).to_be_enabled()
    pagina.context.set_offline(False)
    assert not salidas.de_la_obra(g.obra).exists()

    boton.click()

    _salio(pagina)
    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.cantidad) == (g.muros(1), 3)
