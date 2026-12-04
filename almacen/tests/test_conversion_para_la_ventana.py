"""Lo que el módulo de unidades convierte para la ventana «Otra unidad…» y las capturas con su
selector: la equivalencia escrita al revés y lo escrito en una captura al cambiar de unidad, una
cantidad o un precio. Sin base de datos."""

from decimal import Decimal as D

import pytest

from almacen.unidades import OPUS, Unidad, al_reves, convertir_el_precio, convertir_lo_escrito

PZA = Unidad("PZA", D("0.00672"))  # de m3
CUBETA = Unidad("cubeta", D("0.003"))  # de m3


@pytest.mark.parametrize(
    ("escrito", "otra_lectura"),
    [
        # «1 TON = 148.8 PZA» se guarda como 1 PZA = 1/148.8 TON = 0.00672043010752…
        (D("148.8"), D("0.0067204301")),
        # «1 PZA = 0.00672 TON» se lee al revés como 1 TON = 148.80952380952… PZA.
        (D("0.00672"), D("148.8095238095")),
        # 1/7 = 0.14285714285|7…: truncar daría 0.1428571428.
        (D("7"), D("0.1428571429")),
        # 1/2048 = 0.00048828125, un empate en el undécimo decimal: HALF_EVEN daría …812.
        (D("2048"), D("0.0004882813")),
    ],
)
def test_la_equivalencia_al_reves_es_uno_entre_lo_escrito_half_up_a_diez_decimales(
    escrito, otra_lectura
):
    assert al_reves(escrito) == otra_lectura


@pytest.mark.parametrize(
    ("cantidad", "de", "a", "decimales", "convertida"),
    [
        # 1.5 / 0.00672 = 223.2142857…: truncar daría 223.2142.
        (D("1.5"), OPUS, PZA, 4, D("223.2143")),
        # A los decimales del campo.
        (D("1.5"), OPUS, PZA, 2, D("223.21")),
        (D("1.5"), OPUS, PZA, 10, D("223.2142857143")),
        # De una unidad de compra a otra, pasando por la de Opus: 2 × 0.003 / 0.00672 = 0.89285…
        (D("2"), CUBETA, PZA, 4, D("0.8929")),
        (D("223.2143"), PZA, OPUS, 4, D("1.5")),
    ],
)
def test_lo_escrito_pasa_a_la_misma_cantidad_en_la_otra_unidad_a_los_decimales_del_campo(
    cantidad, de, a, decimales, convertida
):
    assert convertir_lo_escrito(cantidad, de, a, decimales=decimales) == convertida


def test_lo_que_estaba_en_el_max_no_lo_rebasa_en_la_otra_unidad():
    # El máx de 0.8 m3 es 266.6666 cubeta (hacia abajo); 0.8 / 0.003 = 266.666…, HALF_UP 266.6667.
    en_el_max = convertir_lo_escrito(
        D("0.8"), OPUS, CUBETA, decimales=4, tope_de=D("0.8"), tope_a=D("266.6666")
    )
    abajo_del_max = convertir_lo_escrito(
        D("0.5"), OPUS, CUBETA, decimales=4, tope_de=D("0.8"), tope_a=D("266.6666")
    )

    assert (en_el_max, abajo_del_max) == (D("266.6666"), D("166.6667"))
    # Control: sin máx, la misma cantidad sube con HALF_UP.
    assert convertir_lo_escrito(D("0.8"), OPUS, CUBETA, decimales=4) == D("266.6667")


@pytest.mark.parametrize(
    ("precio", "de", "a", "decimales", "convertido"),
    [
        # Un precio va al revés que una cantidad: $3,500 el m3 son 3500 × 0.00672 = $23.52 la PZA
        # (no 3500 / 0.00672 = 520,833.33).
        (D("3500"), OPUS, PZA, 4, D("23.52")),
        (D("23.52"), PZA, OPUS, 4, D("3500")),
        # $100 la PZA son 100 / 0.00672 = 14,880.95238… el m3: HALF_UP, truncar daría …0.9523.
        (D("100"), PZA, OPUS, 4, D("14880.9524")),
        (D("100"), PZA, OPUS, 2, D("14880.95")),
        # De una unidad de compra a otra, pasando por la de Opus: $2 la cubeta son
        # 2 / 0.003 × 0.00672 = $4.48 la PZA (no 2 × 0.003 / 0.00672 = 0.8929).
        (D("2"), CUBETA, PZA, 4, D("4.48")),
        # Con el mismo factor, el mismo precio.
        (D("4.25"), CUBETA, Unidad("bote", D("0.003")), 4, D("4.25")),
    ],
)
def test_el_precio_escrito_pasa_al_que_vale_lo_mismo_en_la_otra_unidad(
    precio, de, a, decimales, convertido
):
    assert convertir_el_precio(precio, de, a, decimales=decimales) == convertido


def test_lo_que_estaba_en_la_existencia_no_la_rebasa_a_los_diez_decimales_de_la_salida():
    """La salida y el envío de traspaso: su máx es la existencia, y su campo lleva 10 decimales."""
    # 1.5 m3 son 223.2142857142|857… PZA: HALF_UP, 223.2142857143; la existencia, hacia abajo,
    # 223.2142857142.
    existencia_en_pza = PZA.tope_desde_opus(D("1.5"), 10)
    toda = convertir_lo_escrito(
        D("1.5"), OPUS, PZA, decimales=10, tope_de=D("1.5"), tope_a=existencia_en_pza
    )
    menos = convertir_lo_escrito(
        D("1.2"), OPUS, PZA, decimales=10, tope_de=D("1.5"), tope_a=existencia_en_pza
    )

    assert (existencia_en_pza, toda) == (D("223.2142857142"), D("223.2142857142"))
    # Control: lo que no llega a la existencia se convierte con HALF_UP, 178.5714285714|285…
    assert menos == D("178.5714285714")
    assert convertir_lo_escrito(D("1.5"), OPUS, PZA, decimales=10) == D("223.2142857143")


def test_lo_que_ya_rebasaba_el_max_se_convierte_tal_cual():
    """Quien pide de más con motivo pide lo mismo en la otra unidad: no se le recorta al máx."""
    rebasaba = convertir_lo_escrito(
        D("0.9"), OPUS, CUBETA, decimales=4, tope_de=D("0.8"), tope_a=D("266.6666")
    )
    # Sin máx en la otra unidad (cero), no hay a qué recortar.
    sin_max = convertir_lo_escrito(
        D("0.8"), OPUS, CUBETA, decimales=4, tope_de=D("0.8"), tope_a=D("0")
    )

    assert (rebasaba, sin_max) == (D("300"), D("266.6667"))
