"""La acción en bloque y el envío de la hoja de avance en el celular (#27, spec #20): con
«Seleccionar varias» se marcan partidas o un grupo y se ponen «Completas» o «a … %», solo a las
que suben; el resumen y «Registrar avance (N)» van fijos al pie, arriba de la navegación, y piden
motivo y fotos antes de mandar. Todo control mide al menos 44 px y la página no se desborda en
ningún estado.

Datos: el Edificio 3 de los casos (`avance.tests.lista_en_el_celular.edificio_3`)."""

import pytest
from playwright.sync_api import expect

from avance.models import CapturaDeAvance
from avance.tests.lista_en_el_celular import abierto as panel_abierto
from avance.tests.lista_en_el_celular import (
    abrir,
    atajo,
    aviso_en_bloque,
    campo,
    cerrar,
    completas,
    con_fotos,
    con_maistro,
    edificio_3,
    en_bloque_a,
    en_la_lista,
    error,
    escribir,
    esperar_las_fotos,
    foco,
    hoy_en_la_lista,
    marcar_grupo,
    motivo_y_fotos,
    paso,
    registrar,
    renglon,
    resumen,
    seleccionar_varias,
    tocar,
)
from avance.tests.rejilla import url
from avance.tests.utiles import de_la_rejilla, renglon_de_la_rejilla
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import admitir_el_bucket
from tests.navegador import CELULAR, ancho_de_la_pagina, se_alcanza_con_el_dedo

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

MOTIVO = "Se demolió un tramo"
SIN_NUMERO = "Registrar avance"


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def h(obra, control):
    return edificio_3(obra, control)


@pytest.fixture
def bucket(settings, archivos_en_memoria):
    admitir_el_bucket(settings)
    return archivos_en_memoria


def _boton(pagina) -> str:
    return registrar(pagina).inner_text()


def _seleccionando(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    seleccionar_varias(pagina).click()
    return pagina


def _hoy(pagina, *partidas) -> list[str]:
    return [hoy_en_la_lista(pagina, partida) for partida in partidas]


def _en(pagina, partida, texto: str) -> None:
    """Captura `texto` en la partida con el panel y lo cierra."""
    tocar(pagina, partida)
    escribir(pagina, texto)
    cerrar(pagina).click()


def _con_el_motivo(pagina) -> None:
    if motivo_y_fotos(pagina).get_attribute("aria-expanded") != "true":
        motivo_y_fotos(pagina).click()
    pagina.locator("#motivo").fill(MOTIVO)


# Seleccionar varias


def test_seleccionar_varias_ensena_las_casillas_y_tocar_un_renglon_lo_marca(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    casilla_de_a = renglon(pagina, h.a).locator("[data-marca]")
    sin_seleccionar = casilla_de_a.is_visible()

    seleccionar_varias(pagina).click()
    tocar(pagina, h.a)

    assert not sin_seleccionar
    assert casilla_de_a.is_visible() and casilla_de_a.is_checked()
    assert pagina.locator("tbody[data-grupo='PB'] [data-marca-grupo]").is_visible()
    assert not panel_abierto(pagina)
    assert renglon(pagina, h.h).locator("[data-marca]").count() == 0
    assert pagina.locator("[data-marcadas]").inner_text() == "1 marcada"


def test_listo_quita_la_seleccion(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "PB")

    seleccionar_varias(pagina).click()

    assert seleccionar_varias(pagina).inner_text() == "Seleccionar varias"
    assert not renglon(pagina, h.a).locator("[data-marca]").is_visible()
    assert not renglon(pagina, h.a).locator("[data-marca]").is_checked()
    # Control: tocar el renglón vuelve a abrir el panel.
    tocar(pagina, h.a)
    assert panel_abierto(pagina)


def test_n1_completas_sube_e_y_g_y_f_se_queda(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    completas(pagina)

    assert _hoy(pagina, h.e, h.f, h.g) == ["498.8 M2 · 100 %", "", "1,250.5 M2 · 100 %"]
    assert aviso_en_bloque(pagina) == (
        "De las 3 marcadas, 1 se queda como iba: la acción en bloque solo sube."
    )
    assert _boton(pagina) == "Registrar avance (2)"


def test_pb_completas_sube_las_cuatro_capturables(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "PB")

    completas(pagina)

    assert _hoy(pagina, h.a, h.b, h.c, h.d) == [
        "40 M2 · 100 %",
        "51.8 M3 · 100 %",
        "1 LOTE · 100 %",
        "100 %",
    ]
    assert en_la_lista(pagina, h.h)[2] == "50 %"
    assert _boton(pagina) == "Registrar avance (4)"
    assert aviso_en_bloque(pagina) == ""


def test_n1_a_50_sube_g_y_no_baja_e_ni_f(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    en_bloque_a(pagina, "50")

    assert _hoy(pagina, h.e, h.f, h.g) == ["", "", "625.25 M2 · 50 %"]
    assert [en_la_lista(pagina, p)[2] for p in (h.e, h.f)] == ["75 %", "100 %"]
    assert "2 se quedan como iban" in aviso_en_bloque(pagina)
    assert _boton(pagina) == "Registrar avance (1)"


def test_n1_a_75_deja_e_que_ya_iba_en_75(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    en_bloque_a(pagina, "75")

    assert _hoy(pagina, h.e, h.g) == ["", "937.875 M2 · 75 %"]
    assert _boton(pagina) == "Registrar avance (1)"


def test_n1_a_76_sube_e_y_g_y_f_se_queda(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    en_bloque_a(pagina, "76")

    assert _hoy(pagina, h.e, h.f, h.g) == ["379.088 M2 · 76 %", "", "950.38 M2 · 76 %"]
    assert _boton(pagina) == "Registrar avance (2)"


def test_n1_a_0_no_cambia_nada(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    en_bloque_a(pagina, "0")

    assert _hoy(pagina, h.e, h.f, h.g) == ["", "", ""]
    assert aviso_en_bloque(pagina) == (
        "De las 3 marcadas, las 3 se quedan como iban: la acción en bloque solo sube."
    )
    assert _boton(pagina) == SIN_NUMERO


@pytest.mark.parametrize("escrito", ["101", "40.5"])
def test_a_un_porcentaje_que_no_es_entero_de_0_a_100_no_se_aplica(navegador, h, escrito):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "N1")

    en_bloque_a(pagina, escrito)

    assert aviso_en_bloque(pagina) == "Escribe el % al que van: un entero de 0 a 100."
    assert _hoy(pagina, h.e, h.f, h.g) == ["", "", ""]
    assert _boton(pagina) == SIN_NUMERO


def test_a_en_46_por_el_panel_no_regresa_a_25_con_pb_a_25(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    _en(pagina, h.a, "18.4")
    seleccionar_varias(pagina).click()
    marcar_grupo(pagina, "PB")

    en_bloque_a(pagina, "25")

    assert _hoy(pagina, h.a, h.b, h.c, h.d) == ["18.4 M2 · 46 %", "", "0.25 LOTE · 25 %", ""]
    assert "3 se quedan como iban" in aviso_en_bloque(pagina)
    assert _boton(pagina) == "Registrar avance (2)"


def test_pb_a_40_sin_tocar_nada_sube_b_y_c(navegador, h):
    pagina = _seleccionando(navegador, h)
    marcar_grupo(pagina, "PB")

    en_bloque_a(pagina, "40")

    assert _hoy(pagina, h.a, h.b, h.c, h.d) == ["", "20.72 M3 · 40 %", "0.4 LOTE · 40 %", ""]
    assert _boton(pagina) == "Registrar avance (2)"


# El pie: el resumen y «Registrar avance (N)»


def test_sin_cambios_el_pie_lo_dice_y_registrar_no_manda_nada(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    antes = (resumen(pagina), _boton(pagina))

    registrar(pagina).click()

    assert antes == ("Sin cambios todavía", SIN_NUMERO)
    assert error(pagina) == "No has cambiado ninguna partida."
    assert CapturaDeAvance.objects.filter(capturada_en__isnull=False).count() == 6


def _los_cuatro(navegador, h):
    """A con 18.4 (sube), C con 0.29 (sube), B con el atajo 25 (baja) y F con 130 (sin cambio)."""
    pagina = abrir(navegador, h.residente, h)
    _en(pagina, h.a, "18.4")
    _en(pagina, h.c, "0.29")
    tocar(pagina, h.b)
    atajo(pagina, 25).click()
    cerrar(pagina).click()
    _en(pagina, h.f, "130")
    return pagina


def test_el_pie_cuenta_las_que_cambian_y_las_que_bajan(navegador, h):
    pagina = _los_cuatro(navegador, h)

    assert _boton(pagina) == "Registrar avance (3)"
    assert resumen(pagina) == "3 cambian · 1 baja, pide motivo"


def test_sin_motivo_se_abre_el_motivo_con_el_foco_y_no_se_manda(navegador, h):
    pagina = _los_cuatro(navegador, h)
    con_maistro(pagina, h)

    registrar(pagina).click()

    assert pagina.locator("#motivo").is_visible()
    assert foco(pagina) == "textarea"
    assert pagina.evaluate("document.activeElement.id") == "motivo"
    assert paso(h.b) == 33


def test_con_motivo_y_sin_fotos_se_abren_las_fotos_y_no_se_manda(navegador, h):
    pagina = _los_cuatro(navegador, h)
    con_maistro(pagina, h)
    _con_el_motivo(pagina)
    motivo_y_fotos(pagina).click()  # se guardan otra vez
    assert not pagina.locator("#motivo").is_visible()

    registrar(pagina).click()

    assert pagina.locator("[data-fotos]").is_visible()
    assert error(pagina) == "Lo que sube pide de 1 a 5 fotos."
    assert (paso(h.a), paso(h.b), paso(h.c)) == (45, 33, 0)


def test_con_seis_fotos_avisa_que_lleva_de_1_a_5_y_no_se_manda(navegador, h, bucket):
    pagina = _los_cuatro(navegador, h)
    _con_el_motivo(pagina)

    con_fotos(pagina, bucket, 6)

    expect(pagina.locator("[data-estado-fotos]")).to_contain_text(
        "Una captura lleva a lo más 5 fotos."
    )
    esperar_las_fotos_con_aviso = pagina.locator("[data-vistas] input[name=foto]")
    expect(esperar_las_fotos_con_aviso).to_have_count(5)
    assert (paso(h.a), paso(h.b), paso(h.c)) == (45, 33, 0)


def test_con_motivo_y_dos_fotos_se_registra_y_lo_dice(navegador, h, bucket):
    pagina = _los_cuatro(navegador, h)
    con_maistro(pagina, h)
    _con_el_motivo(pagina)
    con_fotos(pagina, bucket, 2)
    esperar_las_fotos(pagina, 2)

    registrar(pagina).click()
    pagina.wait_for_url(f"**{url(h)}")

    aviso = pagina.locator("[data-mensajes]").inner_text()
    assert "2 subieron" in aviso and "1 bajó" in aviso
    assert [en_la_lista(pagina, p)[2] for p in (h.a, h.b, h.c, h.f)] == [
        "46 %",
        "25 %",
        "29 %",
        "100 %",
    ]


def test_con_algo_que_no_es_numero_no_se_manda_nada(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    _en(pagina, h.a, "18,5")
    tocar(pagina, h.b)
    atajo(pagina, 25).click()
    cerrar(pagina).click()
    con_maistro(pagina, h)
    _con_el_motivo(pagina)

    registrar(pagina).click()

    assert error(pagina) == (
        "1 partida tiene algo que no es un número válido: ábrela y corrígelo o bórralo."
    )
    assert (paso(h.a), paso(h.b)) == (45, 33)


def test_solo_bajas_con_motivo_y_sin_fotos_se_registra(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    tocar(pagina, h.b)
    atajo(pagina, 25).click()
    cerrar(pagina).click()
    con_maistro(pagina, h)
    _con_el_motivo(pagina)

    registrar(pagina).click()
    pagina.wait_for_url(f"**{url(h)}")

    assert paso(h.b) == 25


def test_subir_sin_fotos_no_se_registra(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    _en(pagina, h.a, "18.4")
    con_maistro(pagina, h)

    registrar(pagina).click()

    assert error(pagina) == "Lo que sube pide de 1 a 5 fotos."
    assert paso(h.a) == 45


def test_sin_el_maistro_no_se_registra_y_con_el_si(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    tocar(pagina, h.b)
    atajo(pagina, 25).click()
    cerrar(pagina).click()
    _con_el_motivo(pagina)

    registrar(pagina).click()
    sin_maistro = (error(pagina), paso(h.b))
    con_maistro(pagina, h)
    registrar(pagina).click()
    pagina.wait_for_url(f"**{url(h)}")

    assert sin_maistro == ("Elige el maistro mayor que hizo el trabajo.", 33)
    assert paso(h.b) == 25


def _con_147(obra, control):
    """Un lote con tantas partidas como el de la demo, 147: conceptos en M2, de nueve en nueve
    por agrupador (el sintético numera sus recursos así), en siete grupos de 21."""
    por_agrupador = [9] * 16 + [3]
    agrupadores = [
        (
            "",
            f"NIVEL {i}",
            [(f"CONCEPTO {i}-{j} DE LA OBRA", "M2", "10", "2000", "0") for j in range(1, n + 1)],
        )
        for i, n in enumerate(por_agrupador, start=1)
    ]
    elegidos = [
        renglon_de_la_rejilla(i, j)
        for i, n in enumerate(por_agrupador, start=1)
        for j in range(1, n + 1)
    ]
    etiquetas = [f"N{k // 21 + 1}" for k in range(len(elegidos))]
    return de_la_rejilla(obra, control, agrupadores, elegidos, etiquetas)


def test_con_147_partidas_al_final_el_pie_y_la_ultima_partida_quedan_a_la_vista(
    navegador, obra, control
):
    datos = _con_147(obra, control)
    assert len(datos.partidas) == 147
    pagina = abrir(navegador, datos.residente, datos)

    pagina.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
    pie = pagina.locator("[data-envio]").bounding_box()
    ultima = renglon(pagina, datos.partidas[-1]).bounding_box()
    navegacion = pagina.locator("[data-navegacion-inferior]").bounding_box()

    assert navegacion["height"] == 60
    assert pie["y"] >= 0
    assert pie["y"] + pie["height"] <= 844 - 60
    for parte in ("[data-resumen]", "[data-registrar]"):
        caja = pagina.locator(parte).bounding_box()
        assert caja["y"] >= 0 and caja["y"] + caja["height"] <= 844 - 60
    assert ultima["y"] >= 0
    assert ultima["y"] + ultima["height"] <= pie["y"]


def test_a_media_lista_el_pie_queda_pegado_arriba_de_la_navegacion(navegador, obra, control):
    datos = _con_147(obra, control)
    pagina = abrir(navegador, datos.residente, datos)

    pagina.evaluate("() => window.scrollTo(0, 3000)")
    pie = pagina.locator("[data-envio]").bounding_box()

    assert 844 - 60 - 20 <= pie["y"] + pie["height"] <= 844 - 60


# Todo control, de al menos 44 px


def _medir(pagina, *localizadores) -> dict:
    """Los que no se alcanzan con el dedo, con su caja."""
    return {
        str(localizador): localizador.bounding_box()
        for localizador in localizadores
        if not se_alcanza_con_el_dedo(localizador)
    }


def test_lo_que_se_toca_en_la_lista_y_el_pie_mide_44(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    sin_seleccionar = _medir(
        pagina,
        renglon(pagina, h.a).locator("[data-abrir]"),
        seleccionar_varias(pagina),
        motivo_y_fotos(pagina),
        registrar(pagina),
    )

    seleccionar_varias(pagina).click()
    seleccionando = _medir(
        pagina,
        renglon(pagina, h.a).locator(".rejilla__marca"),
        pagina.locator("tbody[data-grupo='PB'] [data-banda] .rejilla__marca"),
        pagina.locator("[data-completas]"),
        pagina.locator("[data-a-porcentaje]"),
        pagina.locator("[data-aplicar]"),
    )

    assert sin_seleccionar == {}
    assert seleccionando == {}


def test_lo_que_se_toca_en_el_panel_mide_44(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    tocar(pagina, h.b)
    pagina.locator("[data-hoja-completo] summary").click()

    medidos = _medir(
        pagina,
        *[atajo(pagina, p) for p in (0, 25, 50, 75, 100)],
        campo(pagina),
        pagina.locator("[data-hoja-en=cantidad]"),
        pagina.locator("[data-hoja-en=porcentaje]"),
        pagina.locator("[data-hoja-siguiente]"),
        pagina.locator("[data-hoja-anterior]"),
        pagina.locator("[data-hoja-panel] [data-cerrar-hoja]"),
        pagina.locator("[data-hoja-completo] summary"),
        pagina.locator("[data-hoja-historial]"),
    )

    assert medidos == {}


# La página no se desborda


def test_la_pagina_no_se_desborda_con_el_panel_la_seleccion_ni_el_motivo(navegador, obra, control):
    h = edificio_3(obra, control, con_el_largo=True)
    pagina = abrir(navegador, h.residente, h)
    anchos = {}

    tocar(pagina, h.a)
    anchos["panel en A"] = ancho_de_la_pagina(pagina)
    cerrar(pagina).click()
    tocar(pagina, h.b)
    anchos["panel en B"] = ancho_de_la_pagina(pagina)
    cerrar(pagina).click()
    tocar(pagina, h.largo)
    anchos["panel en el largo"] = ancho_de_la_pagina(pagina)
    cerrar(pagina).click()
    seleccionar_varias(pagina).click()
    marcar_grupo(pagina, "N1")
    en_bloque_a(pagina, "50")
    anchos["en bloque"] = ancho_de_la_pagina(pagina)
    seleccionar_varias(pagina).click()
    motivo_y_fotos(pagina).click()
    anchos["motivo y fotos"] = ancho_de_la_pagina(pagina)

    assert pagina.locator("#motivo").is_visible()
    assert anchos == dict.fromkeys(anchos, CELULAR)
