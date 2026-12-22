"""Mientras sube un adjunto (aquí, un plano de conjunto en PDF) no se elige otro ni se manda el
formulario, en Chromium (static/js/adjunto.js y subir-foto.js), y los mensajes dicen «El
archivo», no «La foto». Lo mismo en las fotos de avance:
`avance/tests/test_las_fotos_mientras_suben_en_navegador.py`."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from tests.bucket_en_el_navegador import (
    Controles,
    adelantar,
    admitir_el_bucket,
    con_el_bucket_en_memoria,
    con_el_reloj_en_la_mano,
    detener_el_permiso,
    esperar,
)
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

PLANO = {"name": "conjunto.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.7 conjunto"}


@pytest.fixture
def pagina(navegador, settings, control, del_valle, archivos_en_memoria, subidas):
    admitir_el_bucket(settings)
    pagina = abrir(navegador, control, reverse("cobro:contrato", args=[del_valle.pk]), LAPTOP)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    pagina.locator("summary", has_text="Subir plano").click()
    pagina.locator("#nombre-del-plano").fill("Conjunto")
    return pagina


@pytest.fixture
def controles(pagina):
    selector = pagina.locator("#archivo-del-plano")
    formulario = pagina.locator("form", has=selector)
    return Controles(
        selector=selector,
        boton=formulario.get_by_role("button", name="Subir"),
        estado=formulario.locator("[data-estado]"),
    )


def test_mientras_sube_el_plano_se_espera_y_al_terminar_se_manda(
    pagina, controles, del_valle, subidas
):
    controles.ya_se_puede()  # control: antes de elegirlo
    controles.elegir([PLANO])
    subidas.esperar(pagina)
    controles.se_espera()

    subidas.soltar_una()

    controles.dice("conjunto.pdf listo.")
    controles.ya_se_puede()
    with pagina.expect_navigation():
        controles.boton.click()
    assert [plano.nombre for plano in del_valle.planos.all()] == ["Conjunto"]


def test_al_minuto_sin_avanzar_dice_el_archivo(pagina, controles, subidas):
    con_el_reloj_en_la_mano(pagina)
    controles.elegir([PLANO])
    subidas.esperar(pagina)

    adelantar(pagina, 60)

    controles.dice("El archivo no subió: pasó un minuto sin avanzar. Vuelve a elegirlo.")
    controles.ya_se_puede()
    expect(pagina.locator("#nombre-del-plano")).to_have_value("Conjunto")


def test_si_falla_el_permiso_dice_el_archivo(pagina, controles):
    permisos = detener_el_permiso(pagina)
    controles.elegir([PLANO])
    esperar(pagina, permisos)

    permisos.pop().abort()

    controles.dice("El archivo no subió. Revisa tu conexión y vuelve a elegirlo.")
    controles.ya_se_puede()


def test_el_boton_deshabilitado_por_otro_motivo_sigue_asi_al_terminar(pagina, controles, subidas):
    controles.boton.evaluate("boton => { boton.disabled = true; }")
    controles.elegir([PLANO])
    subidas.esperar(pagina)
    subidas.soltar_una()

    controles.dice("conjunto.pdf listo.")
    expect(controles.selector).to_be_enabled()
    expect(controles.boton).to_be_disabled()
