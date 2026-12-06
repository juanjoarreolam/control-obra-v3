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
from avance.tests.utiles import MURO_DE_BLOCK_1, medir
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import prototipo_de_cimentacion_y_losas, renglon_de_opus
from tests.navegador import LAPTOP, abrir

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
