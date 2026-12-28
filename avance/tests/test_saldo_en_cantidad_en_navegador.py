"""El % en vivo del saldo inicial en cantidad (#25, spec #20, ADR 0031) en Chromium (fixture
`navegador`): al escribir la cantidad, junto a su total se lee el % al que la convierte el servidor,
con aritmética entera (static/js/avance-en-vivo.js); la cantidad y el % no van juntos, así que
escribir la cantidad desmarca el % y elegir un % borra la cantidad.

Datos: `con_cimentacion_y_losas` en dos edificios, con «Muros» (las trabes de «LOSA N1») elegida
y el saldo abierto; control de obra captura el Edificio 1."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.urls import reverse

from avance import saldo_inicial
from avance.models import PasoDelSaldoInicial
from avance.tests.utiles import MURO_DE_BLOCK_1, edificio_1_con_diez, medir
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import prototipo_de_cimentacion_y_losas, renglon_de_opus
from tests.navegador import (
    CELULAR,
    ESCRITORIO,
    ESCRITORIO_CHICO,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    en_la_ventana,
    en_un_renglon,
    se_desborda,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _muros(total: str, unidad: str) -> SimpleNamespace:
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    renglon = renglon_de_opus(presupuesto, MURO_DE_BLOCK_1)
    partidas.elegir(control, presupuesto, [renglon], nombres={renglon: "Muros"})
    medir(presupuesto, MURO_DE_BLOCK_1, total, unidad)
    saldo_inicial.abrir(control, obra)
    muros = PartidaDeControl.objects.get(renglon__opus_id=MURO_DE_BLOCK_1)
    url = reverse("avance:saldo_del_lote", args=[presupuesto.pk, muros.lote_id])
    return SimpleNamespace(control=control, presupuesto=presupuesto, muros=muros, url=url)


def _guardado(partida):
    return (
        PasoDelSaldoInicial.objects.filter(partida=partida)
        .values_list("paso", "medida_cantidad", "medida_total", "medida_unidad")
        .first()
    )


def test_0_29_de_1_pza_dice_29_en_vivo_y_lo_mismo_al_guardar(navegador):
    m = _muros("1", "PZA")
    pagina = abrir(navegador, m.control, m.url, LAPTOP)
    renglon = pagina.locator(f"#partida-{m.muros.pk}")

    renglon.locator(f"[name='cantidad-{m.muros.pk}']").fill("0.29")
    en_vivo = renglon.locator("[data-en-vivo]").text_content()
    with pagina.expect_navigation():
        pagina.locator("button[name='guardar']").click()

    assert en_vivo == "29 %"
    guardado = pagina.locator(f"#partida-{m.muros.pk} [data-paso]").text_content().strip()
    assert guardado == "0.29 de 1 PZA · 29 %"
    assert _guardado(m.muros) == (29, D("0.29"), D("1"), "PZA")


@pytest.mark.parametrize("ancho", [ESCRITORIO_CHICO, LAPTOP, ESCRITORIO])
def test_o_elige_el_porciento_va_en_el_renglon_de_sus_botones_y_justo_antes(navegador, ancho):
    m = _muros("40", "M2")
    pagina = abrir(navegador, m.control, m.url, ancho)
    renglon = pagina.locator(f"#partida-{m.muros.pk}")
    rotulo = renglon.get_by_text("O elige el %:", exact=True)
    primero = renglon.locator("[data-atajos] label").first

    assert en_un_renglon(rotulo.or_(primero))
    junto = primero.bounding_box()["x"] - (
        rotulo.bounding_box()["x"] + rotulo.bounding_box()["width"]
    )
    assert 0 <= junto <= 16
    # La cantidad va arriba, en el renglón de la partida, y nada se sale de la página.
    cantidad = renglon.locator("[data-cantidad]")
    assert en_la_ventana(cantidad).abajo <= en_la_ventana(primero).arriba
    assert en_un_renglon(cantidad.or_(renglon.locator("[data-paso]")))
    assert ancho_de_la_pagina(pagina) <= ancho


# ¿Cada palabra del elemento cae en una sola línea? La que se parte da más de una caja.
_PALABRAS_PARTIDAS = """e => {
  const partidas = [];
  const textos = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  while (textos.nextNode()) {
    for (const palabra of textos.currentNode.data.matchAll(/\\S+/g)) {
      const rango = document.createRange();
      rango.setStart(textos.currentNode, palabra.index);
      rango.setEnd(textos.currentNode, palabra.index + palabra[0].length);
      if (rango.getClientRects().length > 1) partidas.push(palabra[0]);
    }
  }
  return partidas;
}"""


@pytest.mark.parametrize("ancho", [ESCRITORIO_CHICO, LAPTOP, ESCRITORIO])
def test_sin_medida_el_nombre_de_la_partida_se_lee_por_palabras(navegador, ancho):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    largo = "IMPERMEABILIZACION Y ACABADOS EN AZOTEA DEL EDIFICIO"
    *_, azotea = edificio_1_con_diez(obra, control, otras=(largo,))
    saldo_inicial.abrir(control, obra)
    url = reverse("avance:saldo_del_lote", args=[azotea.presupuesto.pk, azotea.lote_id])
    pagina = abrir(navegador, control, url, ancho)
    renglon = pagina.locator(f"#partida-{azotea.pk}")
    nombre = renglon.locator(".avance__nombre")
    atajos = renglon.locator("[data-atajos]")
    hasta = renglon.get_by_role("button", name="Todo al 100 hasta esta partida")

    assert nombre.inner_text().startswith(largo)
    assert nombre.evaluate(_PALABRAS_PARTIDAS) == []
    # Los atajos y su botón siguen enteros en el renglón, uno junto al otro, y nada se sale.
    assert dentro_de(atajos, renglon) and dentro_de(hasta, renglon)
    assert en_un_renglon(atajos.or_(hasta))
    assert not se_desborda(pagina.locator(".avance__lista"))
    assert ancho_de_la_pagina(pagina) <= ancho


def test_en_el_celular_o_elige_el_porciento_va_arriba_de_sus_botones(navegador):
    m = _muros("40", "M2")
    pagina = abrir(navegador, m.control, m.url, CELULAR)
    renglon = pagina.locator(f"#partida-{m.muros.pk}")
    cantidad = en_la_ventana(renglon.locator("[data-cantidad]"))
    rotulo = en_la_ventana(renglon.get_by_text("O elige el %:", exact=True))
    primero = en_la_ventana(renglon.locator("[data-atajos] label").first)

    assert cantidad.abajo <= rotulo.arriba
    assert rotulo.abajo <= primero.arriba


def test_enter_en_la_cantidad_de_la_primera_partida_guarda_18_de_40_y_no_40(navegador):
    m = _muros("40", "M2")
    pagina = abrir(navegador, m.control, m.url, LAPTOP)

    cantidad = pagina.locator(f"[name='cantidad-{m.muros.pk}']")
    cantidad.fill("18")
    with pagina.expect_navigation():
        cantidad.press("Enter")

    assert _guardado(m.muros) == (45, D("18"), D("40"), "M2")


def test_enter_en_otra_de_la_tercera_partida_no_pone_la_primera_al_100(navegador):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    diez = edificio_1_con_diez(obra, control)  # Cimentación, Muros, Muro PB, Losa PB, …
    saldo_inicial.abrir(control, obra)
    muro_pb = diez[2]
    url = reverse("avance:saldo_del_lote", args=[muro_pb.presupuesto.pk, muro_pb.lote_id])
    pagina = abrir(navegador, control, url, LAPTOP)
    renglon = pagina.locator(f"#partida-{muro_pb.pk}")

    renglon.locator(f"[name='paso-{muro_pb.pk}'][value='otra']").check(force=True)
    otra = renglon.locator(f"[name='otro-{muro_pb.pk}']")
    otra.fill("40")
    with pagina.expect_navigation():
        otra.press("Enter")

    filas = saldo_inicial.filas(muro_pb.presupuesto, muro_pb.lote)
    assert [f.paso for f in filas] == [0, 0, 40, 0, 0, 0, 0, 0, 0, 0]


def test_escribir_en_otra_la_marca_y_se_guarda_en_cada_partida(navegador):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    cimentacion, muros, muro_pb, *_ = edificio_1_con_diez(obra, control)  # sin medida
    saldo_inicial.abrir(control, obra)
    url = reverse("avance:saldo_del_lote", args=[muros.presupuesto.pk, muros.lote_id])
    pagina = abrir(navegador, control, url, LAPTOP)

    def marcado(partida) -> str:
        return pagina.locator(f"[name='paso-{partida.pk}']:checked").input_value()

    assert marcado(cimentacion) == marcado(muros) == "0"
    pagina.locator(f"[name='otro-{cimentacion.pk}']").fill("45")
    pagina.locator(f"[name='otro-{muros.pk}']").fill("80")
    pagina.locator(f"[name='paso-{muro_pb.pk}'][value='25']").check(force=True)
    marcadas = [marcado(p) for p in (cimentacion, muros, muro_pb)]
    with pagina.expect_navigation():
        pagina.locator("button[name='guardar']").click()

    assert marcadas == ["otra", "otra", "25"]
    filas = saldo_inicial.filas(muros.presupuesto, muros.lote)
    assert [f.paso for f in filas[:4]] == [45, 80, 25, 0]


def test_borrar_lo_escrito_en_otra_regresa_a_lo_marcado_y_el_lote_se_guarda(navegador):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    cimentacion, muros, muro_pb, *_ = edificio_1_con_diez(obra, control)  # sin medida
    saldo_inicial.abrir(control, obra)
    url = reverse("avance:saldo_del_lote", args=[muros.presupuesto.pk, muros.lote_id])
    pagina = abrir(navegador, control, url, LAPTOP)

    def equivocarse(partida) -> str:
        otro = pagina.locator(f"[name='otro-{partida.pk}']")
        otro.press_sequentially("45")
        assert pagina.locator(f"[name='paso-{partida.pk}'][value='otra']").is_checked()
        otro.fill("")
        return pagina.locator(f"[name='paso-{partida.pk}']:checked").input_value()

    pagina.locator(f"[name='paso-{muro_pb.pk}'][value='25']").check(force=True)
    # Y quien marcó «Otra» antes de escribir regresa a lo que traía la página.
    pagina.locator(f"[name='paso-{cimentacion.pk}'][value='otra']").check(force=True)
    assert [equivocarse(p) for p in (cimentacion, muro_pb)] == ["0", "25"]
    pagina.locator(f"[name='otro-{muros.pk}']").fill("80")
    with pagina.expect_navigation():
        pagina.locator("button[name='guardar']").click()

    filas = saldo_inicial.filas(muros.presupuesto, muros.lote)
    assert [f.paso for f in filas[:4]] == [0, 80, 25, 0]


def test_con_medida_escribir_en_otra_la_marca_y_borra_la_cantidad(navegador):
    m = _muros("40", "M2")
    pagina = abrir(navegador, m.control, m.url, LAPTOP)
    renglon = pagina.locator(f"#partida-{m.muros.pk}")
    cantidad = renglon.locator(f"[name='cantidad-{m.muros.pk}']")
    cantidad.fill("18")

    renglon.locator(f"[name='otro-{m.muros.pk}']").fill("33")

    assert cantidad.input_value() == ""
    assert renglon.locator(f"[name='paso-{m.muros.pk}']:checked").input_value() == "otra"
    with pagina.expect_navigation():
        pagina.locator("button[name='guardar']").click()
    assert _guardado(m.muros)[0] == 33


def test_escribir_la_cantidad_desmarca_el_porcentaje_y_elegir_uno_la_borra(navegador):
    m = _muros("40", "M2")
    pagina = abrir(navegador, m.control, m.url, LAPTOP)
    renglon = pagina.locator(f"#partida-{m.muros.pk}")
    otra = renglon.locator(f"[name='paso-{m.muros.pk}'][value='otra']")
    cantidad = renglon.locator(f"[name='cantidad-{m.muros.pk}']")
    # Con medida, el renglón abre sin % marcado: la persona elige «Otra».
    otra.check(force=True)
    assert otra.is_checked()

    cantidad.fill("18")
    desmarcada = not otra.is_checked()
    renglon.locator(f"[name='paso-{m.muros.pk}'][value='50']").check(force=True)
    borrada = (
        cantidad.input_value() == "" and renglon.locator("[data-en-vivo]").text_content() == ""
    )
    cantidad.fill("18")
    with pagina.expect_navigation():
        pagina.locator("button[name='guardar']").click()

    assert desmarcada and borrada
    assert _guardado(m.muros) == (45, D("18"), D("40"), "M2")
