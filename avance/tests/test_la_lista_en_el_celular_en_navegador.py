"""La hoja de avance en el celular (#27, spec #20): a 390 × 844 px, la hoja del lote es una lista
de una línea por partida, agrupada por etiqueta de ubicación, con su nombre abreviado, «Llevaba X de
Y» en la medida del avance (o solo el %) y su %. Por debajo de 1024 px de ancho sale la lista; de
1024 en adelante, la rejilla. Quien no captura la ve en solo lectura; sin JavaScript, cada partida
capturable trae su campo a la vista. La página nunca es más ancha que la ventana.

Datos: el Edificio 3 de los casos (`avance.tests.lista_en_el_celular.edificio_3`)."""

import pytest
from django.urls import reverse

from avance import saldo_inicial
from avance.models import CapturaDeAvance
from avance.tests.lista_en_el_celular import (
    NOMBRE_DE_B,
    abierto,
    abrir,
    edificio_3,
    en_la_lista,
    mandar,
    paso,
    renglon,
    seleccionar_varias,
    tocar,
)
from avance.tests.rejilla import url
from avance.tests.utiles import con_medidas, de_la_rejilla, renglon_de_la_rejilla, ya_en
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA_DE_LOSA,
    con_cimentacion_y_losas,
    concepto_de_la_losa,
    publicar_sintetico,
)
from tests.navegador import BAJO_EL_ESCRITORIO, CELULAR, ESCRITORIO_CHICO, ancho_de_la_pagina
from tests.navegador import abrir as abrir_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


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
def direccion(obra):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", obra)
    return usuario


def _banda(pagina, grupo: str) -> tuple[str, str]:
    banda = pagina.locator(f"tbody[data-grupo='{grupo}'] [data-banda]")
    cuenta = " ".join(banda.locator("[data-cuenta]").text_content().split())
    avance = " ".join(banda.locator("[data-avance-del-grupo]").text_content().split())
    return cuenta, avance


def _una_linea(localizador) -> bool:
    """¿El elemento ocupa una sola línea de su texto?"""
    return localizador.evaluate(
        "e => e.getBoundingClientRect().height < 1.5 * parseFloat(getComputedStyle(e).lineHeight)"
    )


# Una línea por partida


def test_a_dice_su_nombre_lo_que_llevaba_en_su_medida_y_su_porcentaje(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert en_la_lista(pagina, h.a) == ("Cimbra en losa", "Llevaba 18 de 40 M2", "45 %")
    assert renglon(pagina, h.a).locator("[data-corto-llevaba]").is_visible()


def test_b_conserva_las_siglas_y_las_especificaciones_de_su_nombre(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert en_la_lista(pagina, h.b) == (
        NOMBRE_DE_B,
        "Llevaba 17.1 de 51.8 M3",
        "33 %",
    )


def test_e_lleva_la_cantidad_derivada_del_porcentaje_por_el_total_de_hoy_marcada(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    # 75 % de 498.80, no los 375 de su captura ni «de 500».
    assert en_la_lista(pagina, h.e) == ("Firme de concreto", "Llevaba 374.1 de 498.8 M2", "75 %")
    assert renglon(pagina, h.e).locator("[data-corto-derivada]").is_visible()
    # Control: la de A, contra el total de hoy, no se marca.
    assert renglon(pagina, h.a).locator("[data-corto-derivada]").count() == 0


def test_d_sin_medida_solo_lleva_su_porcentaje(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert en_la_lista(pagina, h.d) == ("Instalación eléctrica", None, "75 %")
    assert " de " not in renglon(pagina, h.d).locator("th").inner_text()
    # Control: A, en la misma hoja, sí trae «de 40 M2».
    assert "de 40 M2" in renglon(pagina, h.a).locator("th").inner_text()


def test_g_sin_capturas_lleva_cero_de_su_total_con_coma_de_miles(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    assert en_la_lista(pagina, h.g) == ("Aplanado", "Llevaba 0 de 1,250.5 M2", "0 %")


def test_h_pendiente_dice_por_que_no_se_captura_y_no_abre_el_panel(navegador, h):
    pagina = abrir(navegador, h.residente, h)
    fila = renglon(pagina, h.h)

    assert fila.locator("[data-solo-lectura]").is_visible()
    assert fila.locator("[data-solo-lectura]").inner_text() == (
        "Pendiente para control de obra: su avance se ve, pero no se captura."
    )
    assert fila.locator("[data-corto-paso]").inner_text() == "50 %"
    assert fila.locator("[data-abrir]").count() == 0
    tocar(pagina, h.h)
    assert not abierto(pagina)
    # Control: A, en el mismo grupo, sí se toca para capturar.
    tocar(pagina, h.a)
    assert abierto(pagina)


def test_un_nombre_de_opus_de_mas_de_120_letras_va_en_una_sola_linea(navegador, obra, control):
    h = edificio_3(obra, control, con_el_largo=True)
    assert len(h.largo.nombre) > 120
    pagina = abrir(navegador, h.residente, h)

    nombre = renglon(pagina, h.largo).locator("[data-corto-nombre]")

    assert _una_linea(nombre)
    assert renglon(pagina, h.largo).bounding_box()["height"] < 844 / 4
    # Control: lo que lleva no cabe en su línea; va recortado, no en varias.
    assert nombre.evaluate("e => e.scrollWidth > e.clientWidth")


def test_las_bandas_cuentan_sus_partidas_y_llevan_el_porcentaje_del_grupo(navegador, h):
    pagina = abrir(navegador, h.residente, h)

    pb, n1 = _banda(pagina, "PB"), _banda(pagina, "N1")

    assert pb[0] == "5 partidas"  # H cuenta
    assert n1[0] == "3 partidas"
    assert pb[1].endswith("%") and n1[1].endswith("%")
    assert pagina.locator("tbody[data-grupo='PB'] [data-banda]").is_visible()


@pytest.mark.parametrize(
    ("ancho", "lista"),
    [(BAJO_EL_ESCRITORIO, True), (ESCRITORIO_CHICO, False)],
    ids=["1023", "1024"],
)
def test_por_debajo_de_1024_sale_la_lista_y_desde_1024_la_rejilla(navegador, h, ancho, lista):
    pagina = abrir(navegador, h.residente, h, ancho)

    assert renglon(pagina, h.a).locator("[data-corto]").is_visible() is lista
    assert renglon(pagina, h.a).locator("[data-nombre]").is_visible() is not lista
    assert renglon(pagina, h.a).locator("[data-unidad]").is_visible() is not lista


# Quien no captura


def test_direccion_ve_la_lista_en_solo_lectura(navegador, h, direccion):
    pagina = abrir(navegador, direccion, h)

    assert en_la_lista(pagina, h.a) == ("Cimbra en losa", "Llevaba 18 de 40 M2", "45 %")
    tocar(pagina, h.a)
    assert not abierto(pagina)
    for marca in (
        "[data-seleccionar-varias]",
        "[data-marca]",
        "[data-resumen]",
        "[data-registrar]",
    ):
        assert pagina.locator(marca).count() == 0, marca
    # Control: el residente, en la misma hoja, sí abre el panel de A.
    del_residente = abrir(navegador, h.residente, h)
    tocar(del_residente, h.a)
    assert abierto(del_residente)


def test_un_envio_de_direccion_armado_a_mano_da_403_y_no_registra(client, h, direccion):
    client.force_login(direccion)

    respuesta = client.post(url(h), {f"porcentaje-{h.d.pk}": "100"})

    assert respuesta.status_code == 403
    assert paso(h.d) == 75


def _una_cimbra(obra, control, residente):
    return de_la_rejilla(
        obra,
        control,
        [("", "LOSA", [("CIMBRA EN LOSA", "M2", "40", "8000", "0")])],
        [renglon_de_la_rejilla(1, 1)],
        residente=residente,
    )


def test_con_el_saldo_inicial_abierto_la_lista_va_en_solo_lectura(navegador, obra, control):
    con_saldo = _una_cimbra(obra, control, "residente")
    saldo_inicial.abrir(control, obra)
    otra = crear_obra("Otra obra")
    asignar(control, "control-de-obra", otra)
    sin_saldo = _una_cimbra(otra, control, "residente-2")
    asignar(con_saldo.residente, "residente", otra)
    (cimbra,) = con_saldo.partidas

    pagina = abrir(navegador, con_saldo.residente, con_saldo)

    assert "nadie captura avance hasta que lo cierre" in pagina.locator("#contenido").inner_text()
    assert en_la_lista(pagina, cimbra) == ("Cimbra en losa", "Llevaba 0 de 40 M2", "0 %")
    tocar(pagina, cimbra)
    assert not abierto(pagina)
    assert seleccionar_varias(pagina).count() == 0
    # Control: el mismo residente, en otra obra sin saldo abierto, sí abre el panel.
    en_la_otra = abrir(navegador, con_saldo.residente, sin_saldo)
    tocar(en_la_otra, sin_saldo.partidas[0])
    assert abierto(en_la_otra)


def test_en_un_lote_retirado_la_lista_va_en_solo_lectura(navegador, obra, control):
    m = con_medidas(obra, control)
    cimbra_2 = PartidaDeControl.objects.get(
        presupuesto=m.presupuesto, renglon__opus_id=concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)
    )
    ya_en(m, cimbra_2, 25)
    publicar_sintetico(obra, con_cimentacion_y_losas(2, sin_edificios=[2]))
    ruta = reverse("avance:lote", args=[m.presupuesto.pk, cimbra_2.lote_id])

    pagina = abrir_la_pagina(navegador, m.residente, ruta)

    assert "ya no se captura" in pagina.locator("#contenido").inner_text()
    assert renglon(pagina, cimbra_2).locator("[data-corto-paso]").inner_text() == "25 %"
    assert renglon(pagina, cimbra_2).locator("[data-corto]").is_visible()
    tocar(pagina, cimbra_2)
    assert pagina.locator("[data-hoja-inferior]").count() == 0
    assert seleccionar_varias(pagina).count() == 0
    # Control: el lote vigente de la misma obra, con el mismo residente, sí abre el panel.
    vigente = abrir_la_pagina(
        navegador, m.residente, reverse("avance:lote", args=[m.presupuesto.pk, m.cimbra.lote_id])
    )
    vigente.wait_for_selector("[data-con-panel]", state="attached")
    tocar(vigente, m.cimbra)
    assert abierto(vigente)


# La página no se desborda


def test_la_lista_cerrada_mide_lo_que_la_ventana(navegador, obra, control):
    h = edificio_3(obra, control, con_el_largo=True)
    pagina = abrir(navegador, h.residente, h)

    assert ancho_de_la_pagina(pagina) == CELULAR
    llevaba = renglon(pagina, h.g).locator("[data-corto-llevaba]")
    assert llevaba.inner_text() == "Llevaba 0 de 1,250.5 M2"
    assert not llevaba.evaluate("e => e.scrollWidth > e.clientWidth")
    # Control: la misma medida ve el desborde si un renglón se ensancha a 600 px.
    renglon(pagina, h.a).evaluate("e => { e.style.width = '600px'; }")
    assert ancho_de_la_pagina(pagina) > CELULAR


# Sin JavaScript


def test_sin_javascript_cada_partida_capturable_trae_su_campo_a_la_vista(navegador, h):
    pagina = abrir(navegador, h.residente, h, javascript=False)

    for partida in (h.a, h.b, h.c, h.d, h.e, h.f, h.g):
        assert renglon(pagina, partida).locator("[data-hoy] input[type=text]").is_visible()
    assert pagina.locator("[data-hoja-panel]").is_hidden()
    assert renglon(pagina, h.h).locator("[data-hoy] input[type=text]").count() == 0
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_sin_javascript_la_baja_con_motivo_se_registra(navegador, h):
    pagina = abrir(navegador, h.residente, h, javascript=False)

    renglon(pagina, h.b).locator("[data-hoy] input[type=text]").fill("12.95")  # el 25 %
    pagina.locator("#motivo").fill("Se demolió un tramo")
    pagina.select_option("#maistro", str(h.maistro.pk))
    mandar(pagina)

    assert paso(h.b) == 25
    assert en_la_lista(pagina, h.b)[2] == "25 %"


def test_sin_javascript_subir_sin_fotos_se_rechaza(navegador, h):
    pagina = abrir(navegador, h.residente, h, javascript=False)

    renglon(pagina, h.a).locator("[data-hoy] input[type=text]").fill("18.4")
    pagina.select_option("#maistro", str(h.maistro.pk))
    mandar(pagina)

    assert "foto" in pagina.locator("[data-rechazo]").inner_text()
    assert paso(h.a) == 45


def test_sin_javascript_la_baja_junto_a_una_subida_sin_fotos_tampoco_se_registra(navegador, h):
    pagina = abrir(navegador, h.residente, h, javascript=False)

    renglon(pagina, h.a).locator("[data-hoy] input[type=text]").fill("18.4")
    renglon(pagina, h.b).locator("[data-hoy] input[type=text]").fill("12.95")
    pagina.locator("#motivo").fill("Se demolió un tramo")
    pagina.select_option("#maistro", str(h.maistro.pk))
    mandar(pagina)

    assert "foto" in pagina.locator("[data-rechazo]").inner_text()
    assert (paso(h.a), paso(h.b)) == (45, 33)
    assert not CapturaDeAvance.objects.filter(partida__in=[h.a, h.b], motivo__gt="").exists()
