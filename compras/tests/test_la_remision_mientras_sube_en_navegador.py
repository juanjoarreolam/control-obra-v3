"""Mientras sube la foto de la remisión no se elige otra ni se registra, en Chromium
(static/js/remision.js y subir-foto.js): al retomarla queda la última que se tomó, y si falla o
pasa un minuto sin avanzar, el selector y el botón vuelven. Lo mismo en las fotos de avance:
`avance/tests/test_las_fotos_mientras_suben_en_navegador.py`.

El pedido es CA-1 de Arboleda (`test_recibir_una_vez`)."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.tests import test_recibir_una_vez as una_vez
from tests.bucket_en_el_navegador import (
    LA_FOTO_PERDIDA,
    LA_FOTO_SIN_CONEXION,
    Controles,
    adelantar,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    detener_el_permiso,
    esperar,
    fotos,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, almacenista, cemex, robledo, ca_1 = (
    una_vez.g,
    una_vez.almacenista,
    una_vez.cemex,
    una_vez.robledo,
    una_vez.ca_1,
)


@pytest.fixture
def pagina(navegador, settings, almacenista, ca_1, archivos_en_memoria, subidas):
    admitir_el_bucket(settings)
    pagina = navegador(almacenista)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    pagina.goto(reverse("compras:recibir", args=[ca_1.pk]))
    return pagina


@pytest.fixture
def controles(pagina):
    return Controles(
        selector=pagina.locator("[data-foto]"),
        boton=pagina.get_by_role("button", name="Registrar recepción"),
        estado=pagina.locator("[data-estado-foto]"),
    )


def test_al_retomar_la_foto_queda_la_ultima_que_se_tomo(
    pagina, controles, ca_1, subidas, archivos_en_memoria
):
    controles.ya_se_puede()  # control: antes de tomarla
    for nombre in ("movida", "buena"):
        controles.elegir(fotos(1, nombre))
        subidas.esperar(pagina)
        controles.se_espera()
        subidas.soltar_una()
        controles.dice("Foto lista.")
        controles.ya_se_puede()

    pagina.locator("[data-captura]", has_text="Cemento gris").locator("input[type=number]").fill(
        "7"
    )
    controles.boton.click()
    pagina.wait_for_url(lambda direccion: "/recibir/" not in direccion)

    assert archivos_en_memoria.objetos[ca_1.recepciones.get().foto] == b"buena 0"


def test_si_falla_el_permiso_los_dos_vuelven_y_lo_dice_en_espanol(pagina, controles):
    permisos = detener_el_permiso(pagina)
    controles.elegir(fotos(1, "remision"))
    esperar(pagina, permisos)
    controles.se_espera()

    permisos.pop().abort()

    controles.dice(LA_FOTO_SIN_CONEXION)
    controles.ya_se_puede()


def test_al_minuto_sin_avanzar_los_dos_vuelven_y_lo_escrito_sigue_ahi(pagina, controles, subidas):
    con_el_reloj_en_la_mano(pagina)
    cemento = pagina.locator("[data-captura]", has_text="Cemento gris").locator(
        "input[type=number]"
    )
    cemento.fill("7")
    controles.elegir(fotos(1, "remision"))
    subidas.esperar(pagina)

    adelantar(pagina, 60)

    controles.dice(LA_FOTO_PERDIDA)
    controles.ya_se_puede()
    expect(cemento).to_have_value("7")
    expect(pagina.locator("[data-foto-de-remision] input[name=foto]")).to_have_value("")


def test_el_boton_deshabilitado_por_otro_motivo_sigue_asi_al_terminar(pagina, controles, subidas):
    controles.boton.evaluate("boton => { boton.disabled = true; }")
    controles.elegir(fotos(1, "remision"))
    subidas.esperar(pagina)
    subidas.soltar_una()

    controles.dice("Foto lista.")
    expect(controles.selector).to_be_enabled()
    expect(controles.boton).to_be_disabled()
