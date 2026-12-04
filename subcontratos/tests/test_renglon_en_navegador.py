"""La pantalla del renglón en Chromium (fixture `navegador`): junto al campo del precio, el importe
de Opus por lote y, si cae a salario real, el aviso (spec #824). Las cifras van con dígitos
tabulares (`DESIGN.md`, «La regla de la cifra tabular»); la línea de Opus cabe en un renglón y se
separa del campo y del aviso con el ritmo del diseño (0.375rem, «Ritmo»); el aviso va al ancho de
la lista de lotes, no al del campo; y en el celular la página no se ensancha.

Los datos: D-1, del caso base, con una urbanización sin salarios en la obra: «Fierro» dice
«Opus mano de obra por lote: de $4,500.00 a $5,400.00», con el aviso, y una cifra en cada uno de
sus tres lotes."""

import pytest
from django.urls import reverse

from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from subcontratos.tests.utiles import FIERRO
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# 0.375rem, la separación más chica del ritmo, con medio píxel de holgura.
RITMO = 6 - 0.5


@pytest.fixture
def abrir_el_renglon(navegador, obra, control, muro_n1, d1):
    publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[]))
    ruta = reverse("subcontratos:renglon", args=[d1.pk, muro_n1[FIERRO].clave])
    return lambda ancho: abrir(navegador, control, ruta, ancho)


def _separacion(arriba, abajo) -> float:
    """Los px entre la orilla de abajo de `arriba` y la de arriba de `abajo`."""
    suya, la_otra = arriba.bounding_box(), abajo.bounding_box()
    return la_otra["y"] - (suya["y"] + suya["height"])


def _renglones(localizador) -> float:
    """Cuántos renglones de texto mide de alto."""
    return localizador.evaluate(
        "e => e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)"
    )


@pytest.mark.parametrize("ancho", [CELULAR, LAPTOP])
def test_las_cifras_de_opus_del_renglon_llevan_digitos_tabulares(abrir_el_renglon, ancho):
    pagina = abrir_el_renglon(ancho)

    cifras = [pagina.locator("[data-opus-por-lote]"), *pagina.locator("[data-opus-del-lote]").all()]

    assert len(cifras) == 4
    assert [c.evaluate("e => getComputedStyle(e).fontVariantNumeric") for c in cifras] == [
        "tabular-nums"
    ] * 4


@pytest.mark.parametrize("ancho", [CELULAR, LAPTOP])
def test_la_linea_de_opus_y_el_aviso_se_separan_del_campo_con_el_ritmo(abrir_el_renglon, ancho):
    pagina = abrir_el_renglon(ancho)

    campo = pagina.locator("input[name=precio]")
    linea = pagina.locator("[data-opus-por-lote]")
    aviso = pagina.locator("[data-sin-salarios]")

    assert _separacion(campo, linea) >= RITMO
    assert _separacion(linea, aviso) >= RITMO
    assert ancho_de_la_pagina(pagina) <= ancho


def test_en_la_laptop_la_linea_de_opus_cabe_en_un_renglon_y_el_aviso_va_al_ancho_de_los_lotes(
    abrir_el_renglon,
):
    pagina = abrir_el_renglon(LAPTOP)

    linea = pagina.locator("[data-opus-por-lote]")
    aviso = pagina.locator("[data-sin-salarios]").bounding_box()
    lotes = pagina.locator("[data-opcion]").first.locator("xpath=..").bounding_box()  # la lista

    assert linea.inner_text() == "Opus mano de obra por lote: de $4,500.00 a $5,400.00"
    assert _renglones(linea) < 1.5
    assert abs(aviso["width"] - lotes["width"]) <= 1
    assert abs(aviso["x"] - lotes["x"]) <= 1
