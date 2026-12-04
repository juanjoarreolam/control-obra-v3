"""«Programar en varios lotes» al reagrupar, en Chromium (fixture `navegador`, spec #654, ticket
#659): cambiar el «Agrupar por» recarga la página y `static/js/recargar-al-elegir.js` vuelve a
poner lo que se había cambiado en la captura: el paso de cada partida, los lotes marcados, la
semana y lo escrito en «Filtrar partidas»; la cuenta junto al botón de guardar se rehace con ello.
Lo que la página ya traía marcado también se respeta. Lo recordado se olvida al salir de la
pantalla y no pasa a otra pestaña.

Los datos: Arboleda con sus lotes clasificados (`utiles.clasificar`): el Edificio 1 en la Manzana
2 y la Primera etapa, el 2 en la Manzana 10 sin etapa y el 3 en la Manzana 2 sin etapa; «Muros» y
«Cimentación» en los tres. Sin «Agrupar por» en la dirección, los lotes van por etapa. Hoy es el
martes 20/10/2026 (`conftest`): la primera semana que se programa es la del 26/10."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from programa.tests.utiles import clasificar, programado
from tests.elementos import mensajes
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, TRAE_LO_MANDADO, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

POR_ETAPA = ["Primera etapa", "Sin etapa"]
POR_MANZANA = ["Manzana 2", "Manzana 10"]


@pytest.fixture
def g():
    g = arboleda()
    clasificar(g.obra, vigente.lotes(g.presupuesto))
    return g


def _abrir(navegador, g):
    ruta = reverse("programa:en_masa", args=[g.presupuesto.pk])
    return abrir(navegador, g.residente, ruta, ESCRITORIO)


def _reagrupar(pagina, por: str) -> None:
    elegir(pagina, "#agrupar", etiqueta=por)


# ───────────── Las partidas ─────────────


def _renglon(pagina, partida):
    """El renglón de la posición de la partida en la lista de partidas."""
    return pagina.locator(f"[data-partidas] [data-partida='{vigente.posicion(partida).clave}']")


def _poner(pagina, partida, paso: str) -> None:
    _renglon(pagina, partida).locator(f"label:has(input[value='{paso}'])").click()


def _paso(pagina, partida) -> str:
    """El paso elegido de la partida: «» es «—», sin paso."""
    return _renglon(pagina, partida).locator("input:checked").get_attribute("value")


def _pasos(pagina, g) -> dict[str, str]:
    return {"Muros": _paso(pagina, g.muros(1)), "Cimentación": _paso(pagina, g.cimentacion(1))}


def _filtro(pagina):
    return pagina.locator("[data-partidas] [data-filtro]")


def _a_la_vista(pagina) -> list[str]:
    """Lo propio de cada partida que se ve."""
    return sorted(
        renglon.locator("[data-propio]").inner_text()
        for renglon in pagina.locator("[data-partidas] [data-partida]").all()
        if renglon.is_visible()
    )


# ───────────── La semana, los lotes y la cuenta ─────────────


def _lote(pagina, g, n: int):
    """La casilla del Edificio `n`."""
    pk = vigente.lotes(g.presupuesto)[n - 1].pk
    return pagina.locator(f"[data-lotes] [data-lote='{pk}'] input")


def _marcados(pagina, g) -> list[int]:
    return [n for n in (1, 2, 3) if _lote(pagina, g, n).is_checked()]


def _grupos_de_lotes(pagina) -> list[str]:
    """Las bandas de los lotes: dicen cómo se agruparon."""
    grupos = pagina.locator("[data-lotes] [data-grupo]")
    return [grupos.nth(i).get_attribute("data-grupo") for i in range(grupos.count())]


def _semana(pagina, dia: str) -> None:
    pagina.locator("[data-semanas] label", has_text=dia).click()


def _semana_elegida(pagina) -> str | None:
    elegida = pagina.locator("[data-semanas] input:checked")
    return elegida.get_attribute("value") if elegida.count() else None


def _cuenta(pagina) -> str:
    return pagina.locator("[data-envio] [data-lo-que-se-programa]").inner_text()


def _guardar(pagina) -> None:
    boton = pagina.locator("[data-envio]").get_by_role(
        "button", name="Programar en los lotes marcados"
    )
    with pagina.expect_navigation(timeout=ESPERA):
        boton.click()


def _muros_50_cimentacion_25_en_el_1_y_el_3(pagina, g) -> None:
    _poner(pagina, g.muros(1), "50")
    _poner(pagina, g.cimentacion(1), "25")
    _lote(pagina, g, 1).check()
    _lote(pagina, g, 3).check()
    _semana(pagina, "26/10")


# ───────────── Reagrupar conserva lo capturado ─────────────


def test_reagrupar_conserva_los_pasos_los_lotes_marcados_y_la_semana(navegador, g):
    pagina = _abrir(navegador, g)
    assert _grupos_de_lotes(pagina) == POR_ETAPA
    _muros_50_cimentacion_25_en_el_1_y_el_3(pagina, g)

    _reagrupar(pagina, "Manzana")

    # Control: la página es otra, con los lotes por manzana.
    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _marcados(pagina, g) == [1, 3]
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _cuenta(pagina) == "2 partidas con paso × 2 lotes = 4 actividades"


def test_al_guardar_tras_reagrupar_se_programa_lo_conservado(navegador, g):
    pagina = _abrir(navegador, g)
    _muros_50_cimentacion_25_en_el_1_y_el_3(pagina, g)
    _reagrupar(pagina, "Manzana")

    _guardar(pagina)

    for n in (1, 3):
        assert programado(g.muros(n)) == {1: 50}, n
        assert programado(g.cimentacion(n)) == {1: 25}, n
    assert programado(g.muros(2)) == {}
    assert programado(g.cimentacion(2)) == {}


def test_tras_marcar_los_3_lotes_reagrupar_los_deja_marcados(navegador, g):
    """«Marcar los 3 lotes» marca sin que el navegador avise: cuenta igual como cambiado."""
    pagina = _abrir(navegador, g)
    pagina.locator("[data-lotes]").get_by_role("button", name="Marcar los 3 lotes").click()
    assert _marcados(pagina, g) == [1, 2, 3]

    _reagrupar(pagina, "Manzana")

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _marcados(pagina, g) == [1, 2, 3]


def test_lo_escrito_en_filtrar_partidas_sigue_al_reagrupar_y_filtra(navegador, g):
    pagina = _abrir(navegador, g)
    assert _a_la_vista(pagina) == ["Cimentación", "Muros"]
    _filtro(pagina).fill("mur")
    assert _a_la_vista(pagina) == ["Muros"]

    _reagrupar(pagina, "Manzana")

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _filtro(pagina).input_value() == "mur"
    assert _a_la_vista(pagina) == ["Muros"]


def test_lo_que_la_pagina_ya_traia_marcado_se_respeta_al_reagrupar(navegador, g):
    """Al volver de guardar, la dirección trae el Edificio 1 y el «Agrupar por» lo vuelve a
    mandar: el servidor lo pinta marcado en cada recarga."""
    pagina = _abrir(navegador, g)
    _poner(pagina, g.muros(1), "50")
    _lote(pagina, g, 1).check()
    _semana(pagina, "26/10")
    _guardar(pagina)
    assert programado(g.muros(1)) == {1: 50}
    assert _marcados(pagina, g) == [1]

    _lote(pagina, g, 3).check()
    _reagrupar(pagina, "Manzana")
    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _marcados(pagina, g) == [1, 3]

    _lote(pagina, g, 1).uncheck()
    _reagrupar(pagina, "Etapa")
    assert _grupos_de_lotes(pagina) == POR_ETAPA
    assert _marcados(pagina, g) == [3]


# ───────────── Lo recordado se olvida ─────────────


def test_lo_recordado_se_olvida_al_ir_a_la_lista_de_lotes_y_regresar(navegador, g):
    pagina = _abrir(navegador, g)
    _poner(pagina, g.muros(1), "50")
    _reagrupar(pagina, "Manzana")
    assert _paso(pagina, g.muros(1)) == "50"

    lista = reverse("programa:presupuesto", args=[g.presupuesto.pk])
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(f"nav[aria-label='Ruta'] a[href='{lista}']").click()
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator("[data-a-varios-lotes]").click()

    assert _paso(pagina, g.muros(1)) == ""
    # Control: es la misma pantalla, con sus partidas.
    assert _a_la_vista(pagina) == ["Cimentación", "Muros"]


def test_lo_recordado_no_pasa_a_otra_pestana(navegador, g):
    pagina = _abrir(navegador, g)
    _poner(pagina, g.muros(1), "50")
    _reagrupar(pagina, "Manzana")
    assert _paso(pagina, g.muros(1)) == "50"

    otra = pagina.context.new_page()
    otra.set_viewport_size(pagina.viewport_size)
    otra.goto(pagina.url)

    assert _grupos_de_lotes(otra) == POR_MANZANA
    assert _paso(otra, g.muros(1)) == ""
    assert _paso(pagina, g.muros(1)) == "50"


# ───────────── Tras un rechazo, reagrupar conserva lo mandado (ticket #700) ─────────────
#
# Con su error, la captura vuelve con lo que se mandó y lleva data-trae-lo-mandado: al reagrupar,
# recargar-al-elegir.js anota todo lo suyo, cambiado o no, y lo vuelve a poner en la página nueva.

FALTA = "Marca al menos un lote, elige la semana y ponle paso a una partida."


def _error(pagina) -> str:
    return pagina.locator("[data-error]").inner_text()


def _rechazo_sin_lotes(pagina, g) -> None:
    """«Muros» a 50 %, «Cimentación» a 25 %, la semana del 26/10 y ningún lote: el error, con lo
    mandado a la vista."""
    _poner(pagina, g.muros(1), "50")
    _poner(pagina, g.cimentacion(1), "25")
    _semana(pagina, "26/10")
    _guardar(pagina)
    assert _error(pagina) == FALTA
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _marcados(pagina, g) == []


def _mensajes(pagina) -> list[str]:
    return mensajes(pagina.content())


def test_tras_un_rechazo_reagrupar_conserva_los_pasos_y_la_semana_mandados(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)

    _reagrupar(pagina, "Manzana")

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _marcados(pagina, g) == []
    assert _cuenta(pagina) == "2 partidas con paso × 0 lotes = 0 actividades"


def test_tras_un_rechazo_y_reagrupar_al_guardar_se_programa_lo_mandado(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    _reagrupar(pagina, "Manzana")

    pagina.locator("[data-lotes] [data-grupo='Manzana 2']").get_by_role(
        "button", name="Marcar los 2"
    ).click()
    assert _marcados(pagina, g) == [1, 3]
    assert _cuenta(pagina) == "2 partidas con paso × 2 lotes = 4 actividades"
    _guardar(pagina)

    assert _mensajes(pagina) == [
        "Programa guardado para la semana del 26/10/2026: 4 actividades de 2 partidas."
    ]
    for n in (1, 3):
        assert programado(g.muros(n)) == {1: 50}, n
        assert programado(g.cimentacion(n)) == {1: 25}, n
    assert programado(g.muros(2)) == {}
    assert programado(g.cimentacion(2)) == {}


def test_tras_un_rechazo_el_lote_marcado_despues_sigue_al_reagrupar(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    _lote(pagina, g, 2).check()

    _reagrupar(pagina, "Manzana")

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _marcados(pagina, g) == [2]
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _cuenta(pagina) == "2 partidas con paso × 1 lote = 2 actividades"


def test_tras_un_rechazo_lo_mandado_sigue_al_reagrupar_otra_vez(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    _reagrupar(pagina, "Manzana")
    assert _grupos_de_lotes(pagina) == POR_MANZANA

    _reagrupar(pagina, "Etapa")

    assert _grupos_de_lotes(pagina) == POR_ETAPA
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _marcados(pagina, g) == []


def test_tras_un_rechazo_desde_un_guardado_vuelven_los_lotes_y_la_semana_mandados(navegador, g):
    """La vuelta del guardado (el 1 y el 3, la del 26/10) va en la dirección y el «Agrupar por» la
    vuelve a mandar: lo mandado con el error gana."""
    pagina = _abrir(navegador, g)
    _poner(pagina, g.muros(1), "50")
    _lote(pagina, g, 1).check()
    _lote(pagina, g, 3).check()
    _semana(pagina, "26/10")
    _guardar(pagina)
    assert _marcados(pagina, g) == [1, 3]
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _pasos(pagina, g) == {"Muros": "", "Cimentación": ""}
    _lote(pagina, g, 1).uncheck()
    _lote(pagina, g, 3).uncheck()
    _poner(pagina, g.cimentacion(1), "25")
    _semana(pagina, "02/11")
    _guardar(pagina)
    assert _error(pagina) == FALTA

    _reagrupar(pagina, "Manzana")

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _marcados(pagina, g) == []
    assert _semana_elegida(pagina) == "2026-11-02"
    assert _pasos(pagina, g) == {"Muros": "", "Cimentación": "25"}
    assert _cuenta(pagina) == "1 partida con paso × 0 lotes = 0 actividades"

    _lote(pagina, g, 2).check()
    _guardar(pagina)

    assert _mensajes(pagina) == [
        "Programa guardado para la semana del 02/11/2026: 1 actividad de 1 partida."
    ]
    assert programado(g.cimentacion(2)) == {2: 25}
    assert programado(g.muros(2)) == {}
    for n in (1, 3):
        assert programado(g.muros(n)) == {1: 50}, n
        assert programado(g.cimentacion(n)) == {}, n


def test_tras_un_rechazo_lo_mandado_se_olvida_al_ir_a_la_lista_de_lotes_y_regresar(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    _reagrupar(pagina, "Manzana")
    # Control: antes de salir, la pantalla reagrupada trae lo mandado.
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"

    lista = reverse("programa:presupuesto", args=[g.presupuesto.pk])
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(f"nav[aria-label='Ruta'] a[href='{lista}']").click()
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator("[data-a-varios-lotes]").click()

    assert _grupos_de_lotes(pagina) == POR_ETAPA
    assert _pasos(pagina, g) == {"Muros": "", "Cimentación": ""}
    assert _semana_elegida(pagina) is None
    assert _marcados(pagina, g) == []
    assert _cuenta(pagina) == "0 partidas con paso × 0 lotes = 0 actividades"


def test_tras_un_rechazo_el_error_no_vuelve_al_reagrupar_y_otro_rechazo_tambien_conserva(
    navegador, g
):
    """La pantalla reagrupada es otra vista de la misma captura: sin el error ni la marca, y el
    botón de guardar la revisa otra vez. El segundo rechazo vuelve a traer lo mandado."""
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    # Control: la captura con el error lleva la marca.
    assert pagina.locator(f"[data-programar][{TRAE_LO_MANDADO}]").count() == 1

    _reagrupar(pagina, "Manzana")

    assert pagina.locator("[data-error]").count() == 0
    assert pagina.locator(f"[{TRAE_LO_MANDADO}]").count() == 0
    # Control: la misma pantalla trae lo mandado.
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}

    _guardar(pagina)
    assert _error(pagina) == FALTA
    _reagrupar(pagina, "Etapa")

    assert _grupos_de_lotes(pagina) == POR_ETAPA
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"
    assert _marcados(pagina, g) == []


def test_tras_un_rechazo_lo_mandado_se_olvida_al_recargar_la_pantalla(navegador, g):
    pagina = _abrir(navegador, g)
    _rechazo_sin_lotes(pagina, g)
    _reagrupar(pagina, "Manzana")
    # Control: antes de recargar, la pantalla reagrupada trae lo mandado.
    assert _pasos(pagina, g) == {"Muros": "50", "Cimentación": "25"}
    assert _semana_elegida(pagina) == "2026-10-26"

    pagina.reload()

    assert _grupos_de_lotes(pagina) == POR_MANZANA
    assert _pasos(pagina, g) == {"Muros": "", "Cimentación": ""}
    assert _semana_elegida(pagina) is None
    assert _marcados(pagina, g) == []
    assert _cuenta(pagina) == "0 partidas con paso × 0 lotes = 0 actividades"
