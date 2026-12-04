"""El «Lote» de Partidas de control en Chromium (fixture `navegador`, spec #654, ticket #661): el
selector cambia de rama sin pulsar «Ver», que no se ve. Otro lote es otro árbol: lo marcado sin
guardar en uno no se puede mostrar en otro, así que con cambios sin guardar en la rama (la misma
comparación contra el valor de origen que usa `static/js/recargar-al-elegir.js` para recordar),
cambiar de lote pregunta antes en la emergente de la pantalla. «Volver» deja la pantalla y el
selector en el lote en que estaban; «Cambiar de lote» lo cambia y lo no guardado se pierde. Sin
cambios, cambia sin preguntar.

Los datos son el sintético con lotes en el nivel 2: el Edificio 1 es la rama modelo, por su
«Cimentación» (23, con réplicas 13 y 33), y «Muros» es el renglón 21 en el Edificio 1, el 11 en el
2 y el 31 en el 3. Los lotes se llaman como en Opus: «Entrega de Edificio n»."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import publicar_sintetico, renglon_de_opus
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import (
    ESPERA,
    a_la_vista,
    el_envio_no_llega,
    elegir,
    se_cierra,
    sin_javascript,
    vuelve_de_la_cache,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LOTE = "#lote"
EMERGENTE = "#cambiar-de-lote"
EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (f"Entrega de Edificio {n}" for n in (1, 2, 3))
MUROS = {EDIFICIO_1: 21, EDIFICIO_2: 11, EDIFICIO_3: 31}
CIMENTACION_DEL_1 = 23
# La pregunta: su título, que es el nombre de la emergente como diálogo, y la línea que sigue.
TITULO = "Tienes cambios sin guardar en Entrega de Edificio 1."
MOTIVO = "Si cambias de lote, se pierden."


@pytest.fixture
def presupuesto():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, CIMENTACION_DEL_1)])
    return presupuesto


def _abrir(navegador, presupuesto):
    control = get_user_model().objects.get(username="control")
    ruta = reverse("presupuesto:partidas", args=[presupuesto.pk])
    return abrir(navegador, control, ruta, ESCRITORIO)


def _muros(pagina, presupuesto, lote: str):
    pk = renglon_de_opus(presupuesto, MUROS[lote]).pk
    return pagina.locator(f'[data-rama] input[name="renglon"][value="{pk}"]')


def _rama(pagina) -> str:
    return pagina.locator("#la-rama").inner_text()


def _pregunta(pagina) -> tuple[str, str]:
    emergente = pagina.locator(EMERGENTE)
    return tuple(
        " ".join(emergente.locator(parte).inner_text().split()) for parte in ("h2", "[data-motivo]")
    )


def _elegir_sin_recarga(pagina, etiqueta: str) -> str:
    """Elige el lote y, sin que la página cambie, devuelve su dirección."""
    antes = pagina.url
    pagina.locator(LOTE).select_option(label=etiqueta)
    pagina.locator(EMERGENTE).wait_for(state="visible", timeout=ESPERA)
    assert pagina.url == antes
    return antes


def _lotes_con_muros(presupuesto) -> list[str]:
    """Los lotes donde «Muros» es partida de control."""
    return [
        p.lote.nombre for p in vigente.partidas(presupuesto) if p.renglon.opus_id in MUROS.values()
    ]


def test_con_un_cambio_sin_guardar_cambiar_de_lote_pregunta_antes(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    # Control: sin preguntar, la emergente no se ve.
    assert pagina.locator(EMERGENTE).is_hidden()
    _muros(pagina, presupuesto, EDIFICIO_1).check()

    _elegir_sin_recarga(pagina, EDIFICIO_2)

    emergente = pagina.locator(EMERGENTE)
    assert _pregunta(pagina) == (TITULO, MOTIVO)
    assert pagina.get_by_role("dialog", name=TITULO).is_visible()
    assert emergente.get_by_role("button", name="Cambiar de lote").is_visible()
    assert emergente.get_by_role("button", name="Volver").is_visible()
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"


def test_volver_deja_el_lote_el_selector_y_lo_marcado(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    antes = _elegir_sin_recarga(pagina, EDIFICIO_2)

    with se_cierra(pagina, EMERGENTE):
        pagina.locator(EMERGENTE).get_by_role("button", name="Volver").click()

    assert pagina.locator(EMERGENTE).is_hidden()
    assert pagina.url == antes
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    assert _muros(pagina, presupuesto, EDIFICIO_1).is_checked()


def test_cerrar_la_emergente_con_escape_es_como_volver(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    antes = _elegir_sin_recarga(pagina, EDIFICIO_2)

    with se_cierra(pagina, EMERGENTE):
        pagina.keyboard.press("Escape")

    assert pagina.locator(EMERGENTE).is_hidden()
    assert pagina.url == antes
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    assert _muros(pagina, presupuesto, EDIFICIO_1).is_checked()


def test_cambiar_de_lote_lo_cambia_y_lo_no_guardado_se_pierde(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    _elegir_sin_recarga(pagina, EDIFICIO_2)

    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(EMERGENTE).get_by_role("button", name="Cambiar de lote").click()

    assert _rama(pagina) == EDIFICIO_2
    assert a_la_vista(pagina, LOTE) == EDIFICIO_2
    # Sin cambios en el 2, regresar al 1 no pregunta; ahí «Muros» no está marcado.
    elegir(pagina, LOTE, etiqueta=EDIFICIO_1)
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    assert not _muros(pagina, presupuesto, EDIFICIO_1).is_checked()
    # Control: la casilla está, sin marcar.
    assert _muros(pagina, presupuesto, EDIFICIO_1).count() == 1
    assert _lotes_con_muros(presupuesto) == []


def test_sin_cambios_el_lote_cambia_sin_preguntar(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)

    elegir(pagina, LOTE, etiqueta=EDIFICIO_2)

    assert _rama(pagina) == EDIFICIO_2
    assert a_la_vista(pagina, LOTE) == EDIFICIO_2
    assert pagina.locator(EMERGENTE).is_hidden()


def test_marcar_y_desmarcar_no_pregunta(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    muros = _muros(pagina, presupuesto, EDIFICIO_1)
    muros.check()
    muros.uncheck()

    elegir(pagina, LOTE, etiqueta=EDIFICIO_2)

    assert _rama(pagina) == EDIFICIO_2


def test_cambiar_el_nivel_de_una_opcion_tambien_pregunta(navegador, presupuesto):
    """El nivel de cada renglón es un selector de la rama: no envía nada y cuenta como cambio."""
    pagina = _abrir(navegador, presupuesto)
    pk = renglon_de_opus(presupuesto, MUROS[EDIFICIO_1]).pk
    nivel = pagina.locator(f'[data-rama] select[name="etiqueta-renglon-{pk}"]')
    otra = nivel.evaluate("s => [...s.options].find(o => !o.selected).value")
    nivel.select_option(value=otra)

    _elegir_sin_recarga(pagina, EDIFICIO_2)

    assert _pregunta(pagina) == (TITULO, MOTIVO)


def test_lo_que_se_guarda_es_del_lote_que_dice_el_selector(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    elegir(pagina, LOTE, etiqueta=EDIFICIO_2)
    _muros(pagina, presupuesto, EDIFICIO_2).check()

    with pagina.expect_navigation(timeout=ESPERA):
        pagina.get_by_role("button", name="Guardar partidas, etiquetas y nombres cortos").click()

    # «Muros» es partida en el Edificio 2, y no en el 1 ni en el 3.
    assert _lotes_con_muros(presupuesto) == [EDIFICIO_2]
    assert _rama(pagina) == EDIFICIO_2
    # Control: la Cimentación sigue en los tres.
    assert len(vigente.partidas(presupuesto)) == 4


def test_con_javascript_ver_del_lote_no_se_ve(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    ver = pagina.locator(f"form:has({LOTE}) button", has_text="Ver")

    assert ver.count() == 1
    assert ver.is_hidden()
    # Control: el selector sí se ve.
    assert pagina.locator(LOTE).is_visible()


def test_al_volver_con_atras_el_selector_dice_el_lote_que_se_ve(navegador, presupuesto):
    pagina = _abrir(navegador, presupuesto)
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    _elegir_sin_recarga(pagina, EDIFICIO_2)
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(EMERGENTE).get_by_role("button", name="Cambiar de lote").click()

    pagina.go_back()

    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    assert pagina.locator(EMERGENTE).is_hidden()


def test_tras_volver_de_la_cache_de_atras_y_adelante_volver_regresa_el_selector(
    navegador, presupuesto
):
    """Sin cambios, el lote cambia sin preguntar; al volver con «Atrás» desde la caché, la página es
    la que se dejó al enviar. Ahí, con un cambio sin guardar, «Volver» sigue dejando el selector en
    el lote que se ve."""
    pagina = _abrir(navegador, presupuesto)
    el_envio_no_llega(pagina)
    pagina.locator(LOTE).select_option(label=EDIFICIO_2)
    pagina.wait_for_timeout(300)
    vuelve_de_la_cache(pagina)
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    _elegir_sin_recarga(pagina, EDIFICIO_3)

    with se_cierra(pagina, EMERGENTE):
        pagina.locator(EMERGENTE).get_by_role("button", name="Volver").click()

    assert pagina.locator(EMERGENTE).is_hidden()
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    assert _muros(pagina, presupuesto, EDIFICIO_1).is_checked()


def test_si_el_cambio_de_lote_no_llega_volver_regresa_el_selector(navegador, presupuesto):
    """«Cambiar de lote» envía con la emergente abierta. Si la carga se detiene, la pantalla sigue
    en el lote de antes, y «Volver» deja ahí también el selector, con lo marcado."""
    pagina = _abrir(navegador, presupuesto)
    _muros(pagina, presupuesto, EDIFICIO_1).check()
    _elegir_sin_recarga(pagina, EDIFICIO_2)
    el_envio_no_llega(pagina)
    pagina.locator(EMERGENTE).get_by_role("button", name="Cambiar de lote").click()
    pagina.wait_for_timeout(300)
    # Control: el envío no llegó; la emergente sigue abierta sobre el Edificio 1.
    assert pagina.locator(EMERGENTE).is_visible()
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"

    with se_cierra(pagina, EMERGENTE):
        pagina.locator(EMERGENTE).get_by_role("button", name="Volver").click()

    assert pagina.locator(EMERGENTE).is_hidden()
    assert a_la_vista(pagina, LOTE) == EDIFICIO_1
    assert _muros(pagina, presupuesto, EDIFICIO_1).is_checked()


def test_sin_javascript_ver_se_ve_y_lleva_al_lote_elegido(navegador, presupuesto):
    pagina = sin_javascript(_abrir(navegador, presupuesto))

    pagina.locator(LOTE).select_option(label=EDIFICIO_2)
    pagina.wait_for_timeout(500)
    # Sin el script, elegir no cambia la rama ni pregunta.
    assert _rama(pagina) == f"Rama modelo: {EDIFICIO_1}"
    ver = pagina.locator(f"form:has({LOTE}) button", has_text="Ver")
    assert ver.is_visible()
    with pagina.expect_navigation(timeout=ESPERA):
        ver.click()

    assert _rama(pagina) == EDIFICIO_2
