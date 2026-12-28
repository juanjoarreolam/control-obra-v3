"""El panel inferior de la hoja de avance en el celular (#27, spec #20): tocar una partida de la
lista lo abre con su nombre, lo que llevaba, los atajos, el campo y el interruptor «Cantidad | %».
Lo que se escribe es lo que registrará el servidor: el % en vivo, entero y truncado, y su aviso
(sube y pide fotos, baja y pide motivo, sigue igual, más de lo presupuestado o no se lee). Vacío
quiere decir sin cambio. «Siguiente partida ›» recorre el grupo y la hoja saltándose las de solo
lectura. Abre sin teclado; con él, el panel sube al área que deja.

Datos: el Edificio 3 de los casos (`avance.tests.lista_en_el_celular.edificio_3`). Que tocar H (solo
lectura) no abre el panel lo vigila `test_la_lista_en_el_celular_en_navegador.py`."""

import pytest

from avance.tests.lista_en_el_celular import (
    NOMBRE_DE_B,
    abierto,
    abrir,
    anterior,
    atajo,
    aviso,
    campo,
    cerrar,
    con_fotos,
    con_maistro,
    edificio_3,
    en_la_lista,
    en_vivo,
    escribir,
    esperar_las_fotos,
    foco,
    hoy_en_la_lista,
    llevaba,
    mandar,
    modo,
    nombre,
    panel,
    paso,
    posicion,
    registrar,
    renglon,
    siguiente,
    sufijo,
    teclado,
    tocar,
)
from avance.tests.utiles import medir, renglon_de_la_rejilla
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.bucket_en_el_navegador import admitir_el_bucket

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

SIN_CAMBIO = "no hay cambio que registrar"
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


def _abrir_en(navegador, h, letra: str):
    pagina = abrir(navegador, h.residente, h)
    tocar(pagina, getattr(h, letra))
    return pagina


def _con(navegador, h, letra: str, escrito: str):
    pagina = _abrir_en(navegador, h, letra)
    escribir(pagina, escrito)
    return pagina


def _boton(pagina) -> str:
    return registrar(pagina).inner_text()


def _pulsado(localizador) -> bool:
    return localizador.get_attribute("aria-pressed") == "true"


def _foco_en_el_renglon_de(pagina, partida) -> bool:
    return pagina.evaluate(
        "pk => document.activeElement.closest('tr')?.id === 'partida-' + pk", partida.pk
    )


# Tocar una partida abre el panel


def test_tocar_a_abre_el_panel_con_lo_que_llevaba_los_atajos_y_el_campo_vacio(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    assert abierto(pagina)
    assert nombre(pagina) == "Cimbra en losa"
    assert llevaba(pagina) == "Llevaba 18 de 40 M2 · 45 %"
    assert pagina.locator("[data-atajo]").all_inner_texts() == [
        "0 %",
        "25 %",
        "50 %",
        "75 %",
        "100 %",
    ]
    assert campo(pagina).input_value() == ""
    assert sufijo(pagina) == "M2"
    assert _pulsado(modo(pagina, "cantidad")) and not _pulsado(modo(pagina, "porcentaje"))


def test_a_la_vista_dice_que_la_cantidad_es_la_acumulada(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    rotulo = pagina.locator("[data-hoja-rotulo]")

    assert rotulo.inner_text() == "Cantidad acumulada hecha, en M2"
    # Se lee entero y arriba del campo: el oculto para la vista mide un pixel.
    caja, del_campo = rotulo.bounding_box(), campo(pagina).bounding_box()
    assert caja["height"] >= 12 and caja["width"] >= 100
    assert caja["y"] + caja["height"] <= del_campo["y"]
    modo(pagina, "porcentaje").click()
    assert rotulo.inner_text() == "Avance en % entero de 0 a 100"


def test_tocar_e_dice_lo_que_llevaba_derivado_del_total_de_hoy_y_marcado(navegador, h):
    pagina = _abrir_en(navegador, h, "e")

    assert llevaba(pagina) == "Llevaba 374.1 de 498.8 M2 · 75 %"
    assert pagina.locator("[data-hoja-derivada]").is_visible()
    # Control: A, contra el total de hoy, no va marcada.
    cerrar(pagina).click()
    tocar(pagina, h.a)
    assert llevaba(pagina) == "Llevaba 18 de 40 M2 · 45 %"
    assert pagina.locator("[data-hoja-derivada]").is_hidden()


def test_el_nombre_completo_y_la_liga_al_historial_van_plegados(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    plegable = pagina.locator("[data-hoja-completo]")
    historial = pagina.locator("[data-hoja-historial]")

    assert not historial.is_visible()
    plegable.locator("summary").click()

    assert pagina.locator("[data-hoja-nombre-completo]").inner_text() == h.a.nombre
    assert historial.is_visible()
    assert historial.get_attribute("href") == f"/avance/partida/{h.a.pk}/?lote={h.lote.pk}"


def test_el_historial_abre_en_otra_pestana_y_la_hoja_conserva_lo_capturado(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    campo(pagina).fill("20")
    pagina.locator("[data-hoja-completo] summary").click()

    with pagina.context.expect_page() as otra:
        pagina.locator("[data-hoja-historial]").click()

    otra.value.wait_for_load_state()
    assert f"/avance/partida/{h.a.pk}/" in otra.value.url
    assert campo(pagina).input_value() == "20"


def test_d_sin_medida_va_en_porcentaje_sin_interruptor_ni_unidad(navegador, h):
    pagina = _abrir_en(navegador, h, "d")

    assert pagina.locator("[data-hoja-modo]").is_hidden()
    assert sufijo(pagina) == "%"
    # Control: en A el interruptor sí está.
    cerrar(pagina).click()
    tocar(pagina, h.a)
    assert pagina.locator("[data-hoja-modo]").is_visible()


def test_cerrar_con_la_x_conserva_lo_capturado_y_regresa_el_foco_a_su_renglon(navegador, h):
    pagina = _con(navegador, h, "a", "18.4")

    cerrar(pagina).click()

    assert not abierto(pagina)
    assert en_la_lista(pagina, h.a)[2] == "46 %"
    assert hoy_en_la_lista(pagina, h.a) == "18.4 M2 · 46 %"
    assert _boton(pagina) == "Registrar avance (1)"
    assert _foco_en_el_renglon_de(pagina, h.a)


def test_cerrar_tocando_el_fondo_conserva_lo_capturado(navegador, h):
    pagina = _con(navegador, h, "a", "18.4")

    pagina.mouse.click(195, 30)  # arriba del panel, en el fondo

    assert not abierto(pagina)
    assert en_la_lista(pagina, h.a)[2] == "46 %"
    assert _boton(pagina) == "Registrar avance (1)"
    assert _foco_en_el_renglon_de(pagina, h.a)
    # Control: volver a abrirla trae lo capturado.
    tocar(pagina, h.a)
    assert campo(pagina).input_value() == "18.4"


def test_con_el_panel_abierto_el_tabulador_da_la_vuelta_sin_salir_del_panel(navegador, h):
    """El panel se anuncia modal (`aria-modal`): Tab y Mayús+Tab recorren sus controles y dan la
    vuelta en sus orillas, sin llegar a la página de atrás."""
    pagina = _abrir_en(navegador, h, "a")
    adentro = "() => document.querySelector('[data-hoja-panel]').contains(document.activeElement)"
    cual = "() => document.activeElement.outerHTML"

    recorridos = []
    for _ in range(15):
        pagina.keyboard.press("Tab")
        recorridos.append((pagina.evaluate(adentro), pagina.evaluate(cual)))

    assert all(dentro for dentro, _ in recorridos)
    assert len({que for _, que in recorridos}) >= 5  # control: el foco sí se mueve
    cerrar(pagina).focus()
    pagina.keyboard.press("Shift+Tab")
    assert siguiente(pagina).evaluate("boton => boton === document.activeElement")
    pagina.keyboard.press("Tab")
    assert cerrar(pagina).evaluate("boton => boton === document.activeElement")


# Vacío quiere decir sin cambio


def test_pasar_de_a_sin_escribir_no_la_cambia(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    siguiente(pagina).click()

    assert nombre(pagina) == NOMBRE_DE_B
    assert hoy_en_la_lista(pagina, h.a) == ""
    assert en_la_lista(pagina, h.a)[2] == "45 %"
    assert _boton(pagina) == SIN_NUMERO


def test_escribir_20_en_a_y_borrarlo_la_regresa_a_sin_cambio(navegador, h):
    pagina = _con(navegador, h, "a", "20")
    con_uno = _boton(pagina)

    escribir(pagina, "")

    assert con_uno == "Registrar avance (1)"
    assert _boton(pagina) == SIN_NUMERO
    assert en_vivo(pagina) == ""
    assert hoy_en_la_lista(pagina, h.a) == ""


def test_pasar_por_e_sin_tocarla_no_recalcula_su_75_contra_el_total_de_hoy(navegador, h):
    pagina = _abrir_en(navegador, h, "e")

    siguiente(pagina).click()

    assert en_la_lista(pagina, h.e)[2] == "75 %"
    assert hoy_en_la_lista(pagina, h.e) == ""
    assert _boton(pagina) == SIN_NUMERO


# El % en vivo es el del servidor


@pytest.mark.parametrize(
    ("letra", "escrito", "se_lee"),
    [
        ("a", "18.4", "18.4 M2 · 46 %"),  # en punto flotante, 45.999…
        ("a", "39.99", "39.99 M2 · 99 %"),
        ("a", "40", "40 M2 · 100 %"),
        ("c", "0.29", "0.29 LOTE · 29 %"),
        ("c", "0.57", "0.57 LOTE · 57 %"),
        ("b", "25.89", "25.89 M3 · 49 %"),
        ("b", "25.9", "25.9 M3 · 50 %"),
        ("e", "249.39", "249.39 M2 · 49 %"),
        ("e", "249.4", "249.4 M2 · 50 %"),
        ("g", "1,250.49", "1,250.49 M2 · 99 %"),
        ("g", "1,250.5", "1,250.5 M2 · 100 %"),
        ("g", "1250.5", "1,250.5 M2 · 100 %"),
    ],
    ids=[
        "A_18.4",
        "A_39.99",
        "A_40",
        "C_0.29",
        "C_0.57",
        "B_25.89",
        "B_25.9",
        "E_249.39",
        "E_249.4",
        "G_1,250.49",
        "G_1,250.5",
        "G_1250.5",
    ],
)
def test_el_porcentaje_en_vivo_es_entero_truncado_y_100_solo_completo(
    navegador, h, letra, escrito, se_lee
):
    pagina = _con(navegador, h, letra, escrito)

    assert en_vivo(pagina) == se_lee


def test_lo_que_pinto_el_panel_es_lo_que_quedo_guardado(navegador, h, bucket):
    pagina = _con(navegador, h, "c", "0.29")
    pintado = en_vivo(pagina)
    cerrar(pagina).click()
    con_fotos(pagina, bucket, 1)
    esperar_las_fotos(pagina, 1)
    con_maistro(pagina, h)

    mandar(pagina)

    assert pintado == "0.29 LOTE · 29 %"
    assert paso(h.c) == 29
    assert en_la_lista(pagina, h.c)[2] == "29 %"


# El aviso de cada valor


def test_a_con_18_4_sube_y_pide_fotos(navegador, h):
    pagina = _con(navegador, h, "a", "18.4")

    assert aviso(pagina) == "Sube de 45 a 46 %: pide de 1 a 5 fotos."
    assert _boton(pagina) == "Registrar avance (1)"


def test_a_con_18_2_sigue_en_45_y_no_cuenta(navegador, h):
    pagina = _con(navegador, h, "a", "18.2")

    assert en_vivo(pagina) == "18.2 M2 · 45 %"
    assert aviso(pagina) == f"sigue en 45 %: {SIN_CAMBIO}"
    assert _boton(pagina) == SIN_NUMERO


def test_a_con_52_llega_al_100_marcada_de_mas_y_cuenta(navegador, h):
    pagina = _con(navegador, h, "a", "52")

    assert en_vivo(pagina) == "52 M2 · 100 %"
    assert pagina.locator("[data-hoja-aviso] [data-de-mas]").inner_text() == (
        "más de lo presupuestado (40 M2)"
    )
    assert _boton(pagina) == "Registrar avance (1)"


def test_f_al_100_con_130_sigue_en_100_y_no_cuenta(navegador, h):
    pagina = _con(navegador, h, "f", "130")

    assert aviso(pagina) == f"sigue en 100 %: {SIN_CAMBIO}"
    assert pagina.locator("[data-hoja-aviso] [data-de-mas]").count() == 0
    assert _boton(pagina) == SIN_NUMERO


def test_f_con_118_8_baja_un_punto_y_pide_motivo(navegador, h):
    pagina = _con(navegador, h, "f", "118.8")

    assert en_vivo(pagina) == "118.8 M2 · 99 %"
    assert aviso(pagina) == "Baja 1 punto, de 100 a 99 %: pide motivo."
    assert _boton(pagina) == "Registrar avance (1)"


def test_e_con_la_cantidad_de_su_captura_vieja_sigue_en_75(navegador, h):
    pagina = _con(navegador, h, "e", "375")

    assert en_vivo(pagina) == "375 M2 · 75 %"
    assert aviso(pagina) == f"sigue en 75 %: {SIN_CAMBIO}"
    assert _boton(pagina) == SIN_NUMERO


def test_e_con_374_baja_a_74_y_pide_motivo(navegador, h):
    pagina = _con(navegador, h, "e", "374")

    assert en_vivo(pagina) == "374 M2 · 74 %"
    assert aviso(pagina) == "Baja 1 punto, de 75 a 74 %: pide motivo."


def test_seis_decimales_se_leen_y_siete_se_rechazan(navegador, h):
    pagina = _con(navegador, h, "a", "18.123456")
    seis = (en_vivo(pagina), aviso(pagina))

    escribir(pagina, "18.1234567")

    assert seis == ("18.123456 M2 · 45 %", f"sigue en 45 %: {SIN_CAMBIO}")
    assert aviso(pagina) == "Lleva más de 6 decimales: es lo más que se guarda."
    assert en_vivo(pagina) == ""
    assert _boton(pagina) == SIN_NUMERO


@pytest.mark.parametrize(
    ("letra", "escrito", "porque"),
    [
        ("a", "18,5", "No es un número: escríbelo como 18 o 1,234.5."),
        ("a", "-2", "La cantidad no puede ser negativa."),
        ("a", "1000000000000000000", "La cantidad no cabe: lleva a lo más 18 cifras enteras."),
        ("d", "101", "El % va de 0 a 100."),
        ("d", "40.5", "El % es entero: sin decimales."),
    ],
    ids=["18,5_en_A", "-2_en_A", "19_cifras_enteras_en_A", "101_en_D", "40.5_en_D"],
)
def test_lo_que_no_se_lee_dice_por_que_y_no_cuenta(navegador, h, letra, escrito, porque):
    pagina = _con(navegador, h, letra, escrito)

    assert aviso(pagina) == porque
    assert en_vivo(pagina) == ""
    assert _boton(pagina) == SIN_NUMERO


def test_en_d_el_100_y_el_0_si_valen(navegador, h):
    pagina = _con(navegador, h, "d", "100")
    cien = (en_vivo(pagina), aviso(pagina))

    escribir(pagina, "0")

    assert cien == ("100 %", "Sube de 75 a 100 %: pide de 1 a 5 fotos.")
    assert (en_vivo(pagina), aviso(pagina)) == ("0 %", "Baja 75 puntos, de 75 a 0 %: pide motivo.")
    assert _boton(pagina) == "Registrar avance (1)"


# Los atajos


@pytest.mark.parametrize(
    ("letra", "paso_del_atajo", "en_el_campo", "se_lee"),
    [
        ("b", 25, "12.95", "12.95 M3 · 25 %"),
        ("a", 100, "40", "40 M2 · 100 %"),
        ("g", 50, "625.25", "625.25 M2 · 50 %"),
        ("g", 25, "312.625", "312.625 M2 · 25 %"),
        ("d", 50, "50", "50 %"),
    ],
    ids=["25_en_B", "100_en_A", "50_en_G", "25_en_G", "50_en_D"],
)
def test_el_atajo_pone_el_porcentaje_exacto_y_la_cantidad_si_hay_medida(
    navegador, h, letra, paso_del_atajo, en_el_campo, se_lee
):
    pagina = _abrir_en(navegador, h, letra)

    atajo(pagina, paso_del_atajo).click()

    assert campo(pagina).input_value() == en_el_campo
    assert en_vivo(pagina) == se_lee


def test_el_atajo_25_en_b_baja_y_pide_motivo(navegador, h):
    pagina = _abrir_en(navegador, h, "b")

    atajo(pagina, 25).click()

    assert aviso(pagina) == "Baja 8 puntos, de 33 a 25 %: pide motivo."
    assert _boton(pagina) == "Registrar avance (1)"


def test_el_atajo_50_en_d_baja_25_puntos_y_pide_motivo(navegador, h):
    pagina = _abrir_en(navegador, h, "d")

    atajo(pagina, 50).click()

    assert aviso(pagina) == "Baja 25 puntos, de 75 a 50 %: pide motivo."


def test_el_atajo_75_en_e_deja_su_75_sin_cambio(navegador, h):
    pagina = _abrir_en(navegador, h, "e")

    atajo(pagina, 75).click()

    assert en_vivo(pagina) == "374.1 M2 · 75 %"
    assert aviso(pagina) == f"sigue en 75 %: {SIN_CAMBIO}"
    assert _boton(pagina) == SIN_NUMERO


def test_tocar_un_atajo_no_abre_el_teclado(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    atajo(pagina, 50).click()

    assert foco(pagina) == "data-atajo"
    # Control: tocar el campo sí lo enfoca.
    campo(pagina).click()
    assert foco(pagina) == "data-hoja-valor"


def test_el_atajo_elegido_se_ve_marcado_y_al_escribir_ninguno(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    atajo(pagina, 50).click()
    marcados = [_pulsado(atajo(pagina, p)) for p in (0, 25, 50, 75, 100)]
    escribir(pagina, "18.4")

    assert marcados == [False, False, True, False, False]
    assert not any(_pulsado(atajo(pagina, p)) for p in (0, 25, 50, 75, 100))


# El interruptor «Cantidad | %»


def test_a_con_18_4_pasa_a_porcentaje_con_46(navegador, h):
    pagina = _con(navegador, h, "a", "18.4")

    modo(pagina, "porcentaje").click()

    assert campo(pagina).input_value() == "46"
    assert sufijo(pagina) == "%"
    assert en_vivo(pagina) == "18.4 M2 · 46 %"
    assert _boton(pagina) == "Registrar avance (1)"


def test_en_porcentaje_50_de_a_son_20_y_vuelve_a_cantidad_con_20(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    modo(pagina, "porcentaje").click()

    escribir(pagina, "50")
    en_porcentaje = en_vivo(pagina)
    modo(pagina, "cantidad").click()

    assert en_porcentaje == "20 M2 · 50 %"
    assert campo(pagina).input_value() == "20"
    assert en_vivo(pagina) == "20 M2 · 50 %"


def test_b_en_porcentaje_con_33_pasa_a_cantidad_y_sigue_en_33(navegador, h):
    pagina = _abrir_en(navegador, h, "b")
    modo(pagina, "porcentaje").click()
    escribir(pagina, "33")
    en_porcentaje = aviso(pagina)

    modo(pagina, "cantidad").click()

    assert en_porcentaje == f"sigue en 33 %: {SIN_CAMBIO}"
    assert campo(pagina).input_value() == "17.094"
    assert en_vivo(pagina) == "17.094 M3 · 33 %"  # no 32
    assert aviso(pagina) == f"sigue en 33 %: {SIN_CAMBIO}"


def test_la_cantidad_de_un_porcentaje_va_hacia_arriba_para_no_perder_un_punto(navegador, h):
    """Con un total que no da cantidades exactas a seis decimales (C, de 2.123457 LOTE): el 25 %
    son 0.53086425 y el 33 %, 0.70074081. Hacia abajo, 0.530864 y 0.70074 serían 24 y 32 %."""
    medir(h.presupuesto, renglon_de_la_rejilla(3, 1), "2.123457", "LOTE")
    pagina = _abrir_en(navegador, h, "c")

    atajo(pagina, 25).click()
    con_el_atajo = (campo(pagina).input_value(), en_vivo(pagina))
    modo(pagina, "porcentaje").click()
    escribir(pagina, "33")
    en_porcentaje = en_vivo(pagina)
    modo(pagina, "cantidad").click()

    assert con_el_atajo == ("0.530865", "0.530865 LOTE · 25 %")
    assert en_porcentaje == "0.700741 LOTE · 33 %"
    assert campo(pagina).input_value() == "0.700741"
    assert en_vivo(pagina) == "0.700741 LOTE · 33 %"


# «Siguiente partida ›»


def test_siguiente_recorre_pb_saltandose_h(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    vistos = [(nombre(pagina), posicion(pagina))]

    for _ in range(3):
        siguiente(pagina).click()
        vistos.append((nombre(pagina), posicion(pagina)))

    assert vistos == [
        ("Cimbra en losa", "1 de 4"),
        (NOMBRE_DE_B, "2 de 4"),
        ("Limpieza final", "3 de 4"),
        ("Instalación eléctrica", "4 de 4"),
    ]


def test_en_la_ultima_de_pb_sigue_con_n1(navegador, h):
    pagina = _abrir_en(navegador, h, "d")

    texto = siguiente(pagina).inner_text()
    siguiente(pagina).click()

    assert texto == "Seguir con N1 ›"
    assert (nombre(pagina), posicion(pagina)) == ("Firme de concreto", "1 de 3")


def test_en_la_ultima_de_la_hoja_listo_cierra_el_panel(navegador, h):
    pagina = _abrir_en(navegador, h, "g")

    texto = siguiente(pagina).inner_text()
    siguiente(pagina).click()

    assert texto == "Listo"
    assert not abierto(pagina)


@pytest.mark.parametrize(
    ("desde", "regresa_a"),
    [("b", "Cimbra en losa"), ("e", "Instalación eléctrica")],
    ids=["de_B_a_A", "de_E_a_D"],
)
def test_anterior_regresa_a_la_partida_de_antes(navegador, h, desde, regresa_a):
    pagina = _abrir_en(navegador, h, desde)

    anterior(pagina).click()

    assert nombre(pagina) == regresa_a


def test_en_a_anterior_no_se_puede_tocar(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    assert anterior(pagina).is_disabled()
    # Control: en B sí.
    siguiente(pagina).click()
    assert anterior(pagina).is_enabled()


def test_al_pasar_el_renglon_de_la_partida_nueva_queda_a_la_vista_arriba_del_panel(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    for _ in range(6):  # hasta G, la última de la hoja
        siguiente(pagina).click()

    assert nombre(pagina) == "Aplanado"
    fila = renglon(pagina, h.g).bounding_box()
    arriba_del_panel = panel(pagina).bounding_box()["y"]
    barra = pagina.locator("header.barra").bounding_box()
    assert fila["y"] >= barra["y"] + barra["height"]
    assert fila["y"] + fila["height"] <= arriba_del_panel


# El teclado


def test_al_abrir_el_foco_va_al_nombre_y_no_al_campo(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    assert foco(pagina) == "data-hoja-nombre"


def test_tocar_el_campo_lo_enfoca_con_lo_que_lleva_seleccionado(navegador, h):
    pagina = _con(navegador, h, "a", "18.4")
    cerrar(pagina).click()
    tocar(pagina, h.a)

    campo(pagina).click()

    assert foco(pagina) == "data-hoja-valor"
    assert campo(pagina).evaluate("e => [e.selectionStart, e.selectionEnd]") == [0, 4]


def test_enter_en_el_campo_pasa_a_b_con_su_campo_enfocado(navegador, h):
    pagina = _abrir_en(navegador, h, "a")
    campo(pagina).click()

    campo(pagina).press("Enter")

    assert nombre(pagina) == NOMBRE_DE_B
    assert foco(pagina) == "data-hoja-valor"


def test_siguiente_sin_el_campo_enfocado_abre_b_sin_teclado(navegador, h):
    pagina = _abrir_en(navegador, h, "a")

    siguiente(pagina).click()

    assert nombre(pagina) == NOMBRE_DE_B
    assert foco(pagina) == "data-hoja-nombre"


def _entero_arriba_de(localizador, alto: int) -> bool:
    caja = localizador.bounding_box()
    return caja["y"] >= 0 and caja["y"] + caja["height"] <= alto


def test_con_el_teclado_el_panel_sube_al_area_que_deja(navegador, h):
    pagina = abrir(navegador, h.residente, h, teclado=True)
    tocar(pagina, h.a)
    sin_teclado = panel(pagina).bounding_box()
    campo(pagina).click()

    teclado(pagina, 500)

    # Control: sin teclado, el panel queda pegado al pie de la ventana de 844.
    assert sin_teclado["y"] + sin_teclado["height"] == pytest.approx(844, abs=1)
    for parte in (pagina.locator("[data-hoja-panel] .avance__pasos").first, campo(pagina)):
        assert _entero_arriba_de(parte, 500)
    assert _entero_arriba_de(siguiente(pagina), 500)
    assert _entero_arriba_de(atajo(pagina, 100), 500)
