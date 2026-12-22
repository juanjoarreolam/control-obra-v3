"""Las fotos que se suben aparte para un concepto del borrador de estimación al cliente, en
Chromium (spec #20, #26): el JavaScript de fotos de avance (static/js/fotos-de-avance.js), que
también usa la rejilla de captura, les sigue sirviendo sin cambio, con su tope de 8.

El bucket es el doble en memoria (`archivos_en_memoria`, del conftest de cobro): el navegador lo
alcanza por `pagina.route` y la CSP de la prueba admite su origen
(`tests.bucket_en_el_navegador`)."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from cobro import borradores
from cobro.tests.utiles import a_mano
from tests.bucket_en_el_navegador import (
    LA_FOTO_PERDIDA,
    Controles,
    adelantar,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    fotos,
)
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def pagina(navegador, settings, control, del_valle, archivos_en_memoria):
    """La pantalla de fotos de un concepto a mano del borrador, con el bucket a la vista."""
    admitir_el_bucket(settings)
    banqueta = a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)
    pagina = abrir(
        navegador, control, reverse("cobro:fotos", args=[borrador.pk, banqueta.pk]), LAPTOP
    )
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    return pagina


def test_dos_fotos_suben_y_quedan_en_la_lista(pagina, archivos_en_memoria):
    pagina.locator("[data-fotos]").set_input_files(files=fotos(2))

    expect(pagina.locator("[data-estado-fotos]")).to_have_text("2 de 8 fotos listas.")
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(2)
    assert len(archivos_en_memoria.objetos) == 2


def test_de_nueve_fotos_suben_ocho(pagina, archivos_en_memoria):
    pagina.locator("[data-fotos]").set_input_files(files=fotos(9))

    expect(pagina.locator("[data-estado-fotos]")).to_contain_text("8 de 8 fotos listas.")
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(8)
    assert len(archivos_en_memoria.objetos) == 8


def test_de_tres_la_perdida_no_deja_intentar_la_que_falta_y_dice_cuantas_quedaron(
    pagina, archivos_en_memoria, subidas
):
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)  # ahora, retenidas
    controles = Controles(
        selector=pagina.locator("[data-fotos]"),
        boton=pagina.get_by_role("button", name="Agregar las fotos"),
        estado=pagina.locator("[data-estado-fotos]"),
    )
    con_el_reloj_en_la_mano(pagina)
    controles.elegir(fotos(3))
    subidas.esperar(pagina)
    subidas.soltar_una()
    subidas.esperar(pagina)  # la segunda
    controles.se_espera()

    adelantar(pagina, 60)

    controles.dice(f"{LA_FOTO_PERDIDA} 1 de 8 fotos listas.")
    controles.ya_se_puede()
    expect(pagina.locator("[data-vistas] input[name=foto]")).to_have_count(1)
    assert len(subidas.rutas) == 1  # la perdida; la tercera no se intentó
