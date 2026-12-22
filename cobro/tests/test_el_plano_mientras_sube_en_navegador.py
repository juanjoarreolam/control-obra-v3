"""Mientras sube un adjunto (aquí, un plano de conjunto en PDF) no se elige otro ni se manda el
formulario, en Chromium (static/js/adjunto.js y subir-foto.js), y los mensajes dicen «El
archivo», no «La foto». Lo mismo en las fotos de avance:
`avance/tests/test_las_fotos_mientras_suben_en_navegador.py`."""

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from tests.bucket_en_el_navegador import (
    Retenidas,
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
def subidas():
    return Retenidas()


@pytest.fixture
def pagina(navegador, settings, control, del_valle, archivos_en_memoria, subidas):
    admitir_el_bucket(settings)
    pagina = abrir(navegador, control, reverse("cobro:contrato", args=[del_valle.pk]), LAPTOP)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, subidas)
    pagina.locator("summary", has_text="Subir plano").click()
    pagina.locator("#nombre-del-plano").fill("Conjunto")
    yield pagina
    subidas.soltar()


def _formulario(pagina):
    return pagina.locator("form", has=pagina.locator("#archivo-del-plano"))


def _controles(pagina):
    return (
        pagina.locator("#archivo-del-plano"),
        _formulario(pagina).get_by_role("button", name="Subir"),
    )


def _estado(pagina):
    return _formulario(pagina).locator("[data-estado]")


def _elegir(pagina) -> None:
    pagina.locator("#archivo-del-plano").set_input_files(files=PLANO)


def test_mientras_sube_el_plano_se_espera_y_al_terminar_se_manda(pagina, del_valle, subidas):
    selector, boton = _controles(pagina)
    expect(boton).to_be_enabled()  # control: antes de elegirlo
    _elegir(pagina)
    subidas.esperar(pagina)
    expect(selector).to_be_disabled()
    expect(boton).to_be_disabled()

    subidas.soltar_una()

    expect(_estado(pagina)).to_have_text("conjunto.pdf listo.")
    expect(selector).to_be_enabled()
    expect(boton).to_be_enabled()
    with pagina.expect_navigation():
        boton.click()
    assert [plano.nombre for plano in del_valle.planos.all()] == ["Conjunto"]


def test_al_minuto_sin_avanzar_dice_el_archivo(pagina, subidas):
    con_el_reloj_en_la_mano(pagina)
    _elegir(pagina)
    subidas.esperar(pagina)

    adelantar(pagina, 60)

    expect(_estado(pagina)).to_have_text(
        "El archivo no subió: pasó un minuto sin avanzar. Vuelve a elegirlo."
    )
    for control in _controles(pagina):
        expect(control).to_be_enabled()
    expect(pagina.locator("#nombre-del-plano")).to_have_value("Conjunto")


def test_si_falla_el_permiso_dice_el_archivo(pagina):
    permisos = detener_el_permiso(pagina)
    _elegir(pagina)
    esperar(pagina, permisos)

    permisos.pop().abort()

    expect(_estado(pagina)).to_have_text(
        "El archivo no subió. Revisa tu conexión y vuelve a elegirlo."
    )
    for control in _controles(pagina):
        expect(control).to_be_enabled()


def test_el_boton_deshabilitado_por_otro_motivo_sigue_asi_al_terminar(pagina, subidas):
    selector, boton = _controles(pagina)
    boton.evaluate("boton => { boton.disabled = true; }")
    _elegir(pagina)
    subidas.esperar(pagina)
    subidas.soltar_una()

    expect(_estado(pagina)).to_have_text("conjunto.pdf listo.")
    expect(selector).to_be_enabled()
    expect(boton).to_be_disabled()
