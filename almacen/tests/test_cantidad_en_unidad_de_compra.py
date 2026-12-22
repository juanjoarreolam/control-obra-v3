"""El valor «cantidad en una unidad de compra» (`almacen.unidades.Cantidad`): convierte a unidad
de Opus y de regreso, siempre HALF_UP a diez decimales, y lo parcial por acumulados. Sin base de
datos."""

from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from fractions import Fraction

import pytest

from almacen.unidades import OPUS, Cantidad, Unidad, es_residuo

BOLSITA = Unidad("bolsita", D("0.3333333333"))  # de un bulto
KILO = Unidad("kilo", D("0.02"))
TONELADA = Unidad("tonelada", D("20"))  # de bultos


def test_a_unidad_de_opus_redondea_half_up_a_diez_decimales():
    # 2.5 × 0.3333333333 = 0.83333333325: HALF_EVEN daría 0.8333333332.
    assert Cantidad(D("2.5"), BOLSITA).en_opus == D("0.8333333333")
    assert Cantidad(D("0.5"), BOLSITA).en_opus == D("0.1666666667")
    assert Cantidad(D("150"), KILO).en_opus == D("3")


def test_de_unidad_de_opus_a_la_unidad_redondea_igual():
    assert BOLSITA.desde_opus(D("1")) == D("3.0000000003")
    assert Unidad("caja", D("7")).desde_opus(D("3")) == D("0.4285714286")
    assert KILO.desde_opus(D("3")) == D("150")
    # 1E-10 / 2 = 5E-11, un empate en el undécimo decimal: HALF_EVEN daría 0.
    assert Unidad("par", D("2")).desde_opus(D("0.0000000001")) == D("0.0000000001")


def test_el_costo_por_unidad_de_opus_se_ve_por_unidad_de_compra():
    assert KILO.costo_desde_opus(D("4000")) == D("80")
    assert BOLSITA.costo_desde_opus(D("200")) == D("66.66666666")


def test_la_unidad_de_opus_es_una_unidad_mas_con_factor_1():
    assert OPUS == Unidad() == Unidad("", D("1"))
    assert OPUS.es_de_opus and not KILO.es_de_opus
    assert Cantidad(D("0.12345678905")).en_opus == D("0.1234567891")
    assert OPUS.desde_opus(D("2.5")) == D("2.5")


def test_sin_unidad_de_compra_es_la_de_opus():
    assert Unidad.de(None) == OPUS
    assert Cantidad.en(D("3"), None) == Cantidad(D("3"), OPUS)


def test_la_unidad_vacia_de_un_documento_es_la_de_opus_y_se_nombra_como_el_insumo():
    class Insumo:
        unidad = "ton"

    assert Unidad("", D("1")).nombre_en(Insumo()) == "ton"
    assert KILO.nombre_en(Insumo()) == "kilo"
    with pytest.raises(ValueError, match="factor 1"):
        Unidad("", D("0.02"))


@pytest.mark.parametrize("factor", ["0", "-1"])
def test_el_factor_es_mayor_que_cero(factor):
    with pytest.raises(ValueError, match="mayor que cero"):
        Unidad("saco", D(factor))


@pytest.mark.parametrize(
    "partes",
    [
        ["0.5", "0.5"],
        ["1.5", "1.5", "1.5"],
        ["0.1"] * 10,
        ["0.25", "1.3", "0.45", "2"],
    ],
)
def test_n_partes_suman_exactamente_lo_que_el_total(partes):
    total = Cantidad(sum(D(p) for p in partes), BOLSITA).en_opus

    convertidas, antes = [], D(0)
    for parte in partes:
        convertidas.append(Cantidad(D(parte), BOLSITA, despues_de=antes).en_opus)
        antes += D(parte)

    assert sum(convertidas) == total


def test_por_separado_las_partes_no_suman_el_total():
    """Por qué se convierte por acumulados: cada mitad por su lado redondea hacia arriba."""
    mitad = Cantidad(D("0.5"), BOLSITA).en_opus
    assert mitad + mitad == D("0.3333333334") != Cantidad(D("1"), BOLSITA).en_opus
    assert Cantidad(D("0.5"), BOLSITA, despues_de=D("0.5")).en_opus == D("0.1666666666")


def test_entre_dos_unidades_de_compra_se_pasa_por_la_de_opus():
    """0.5 bolsita = 0.1666666667 bulto = 8.333333335 kilos (directo serían 8.3333333325): la
    unidad de Opus es el pivote, la misma cantidad en Opus de ida y de vuelta."""
    assert Cantidad(D("0.5"), BOLSITA).convertida_a(KILO) == D("8.333333335")
    assert Cantidad(D("8.333333335"), KILO).en_opus == Cantidad(D("0.5"), BOLSITA).en_opus
    assert Cantidad(D("150"), KILO).convertida_a(Unidad("bulto-de-50", D("1"))) == D("3")
    assert Cantidad(D("2.5"), BOLSITA).convertida_a(OPUS) == D("0.8333333333")


def test_de_ida_y_vuelta_entre_dos_unidades_el_resto_queda_en_la_de_llegada():
    """10 bolsitas en toneladas (20 bultos) son 0.1666666667; de regreso, 10.000000003
    bolsitas: el redondeo se hizo en toneladas, y ahí es donde no hay resto."""
    tonelada = Unidad("tonelada", D("20"))
    en_toneladas = Cantidad(D("10"), BOLSITA).convertida_a(tonelada)

    assert en_toneladas == D("0.1666666667")
    assert Cantidad(en_toneladas, tonelada).convertida_a(BOLSITA) == D("10.000000003")
    assert not es_residuo(D("10.000000003") - D("10"))


@pytest.mark.parametrize(
    "otra, primera, segunda, total",
    [
        (KILO, "8.333333335", "8.33333333", "16.666666665"),
        (TONELADA, "0.0083333333", "0.0083333334", "0.0166666667"),
    ],
    ids=["kilo", "tonelada"],
)
def test_las_partes_convertidas_a_otra_unidad_de_compra_suman_el_total(
    otra, primera, segunda, total
):
    """Media bolsita y luego la otra media: por acumulados, la segunda lleva el resto del
    redondeo y las dos suman lo que una bolsita entera. Con cada media por su lado sumarían
    16.66666667 kilos; con la segunda pasada a la de Opus por acumulados pero de ahí a
    toneladas por su lado, 0.0166666666 toneladas."""
    mitades = [
        Cantidad(D("0.5"), BOLSITA).convertida_a(otra),
        Cantidad(D("0.5"), BOLSITA, despues_de=D("0.5")).convertida_a(otra),
    ]

    assert mitades == [D(primera), D(segunda)]
    assert sum(mitades) == Cantidad(D("1"), BOLSITA).convertida_a(otra) == D(total)


def test_un_resto_menor_que_una_milmillonesima_es_residuo():
    assert es_residuo(D("0"))
    assert es_residuo(D("9.999E-10")) and es_residuo(D("-9.999E-10"))
    assert not es_residuo(D("1E-9")) and not es_residuo(D("-1E-9"))


def test_el_umbral_es_una_milmillonesima_por_unidad_de_la_magnitud_y_nunca_menos():
    assert es_residuo(D("9.999E-7"), magnitud=D("1000"))
    assert es_residuo(D("-9.999E-7"), magnitud=D("1000"))
    assert not es_residuo(D("1E-6"), magnitud=D("1000"))
    assert es_residuo(D("9.999E-10"), magnitud=D("0.5"))
    assert not es_residuo(D("1E-9"), magnitud=D("0.5"))


def test_cantidades_de_muchos_digitos_redondean_sin_perder_precision():
    """El producto exacto es …920.46963729704999902800: con el contexto por omisión (28
    dígitos) se redondearía antes a …920.469637297050 y HALF_UP subiría a …2971."""
    tarima = Unidad("tarima", D("5.6788130100"))
    assert Cantidad(D("6858307409724.0735942628"), tarima).en_opus == D("38947045344920.4696372970")


def test_entre_dos_unidades_con_el_mismo_factor_no_hay_nada_que_convertir():
    """Por la de Opus, 0.5 bolsita iría y volvería como 0.5000000002."""
    otra_bolsita = Unidad("bolsa chica", D("0.3333333333"))
    assert Cantidad(D("0.5"), BOLSITA).convertida_a(otra_bolsita) == D("0.5")
    assert Cantidad(D("0.5"), BOLSITA).convertida_a(BOLSITA) == D("0.5")
    assert Cantidad(D("0.5"), BOLSITA, despues_de=D("0.5")).convertida_a(BOLSITA) == D("0.5")


def test_el_costo_por_unidad_de_compra_se_ve_por_unidad_de_opus():
    assert KILO.costo_a_opus(D("4.10")) == D("205")
    assert BOLSITA.costo_a_opus(D("200")) == D("600.0000000600")
    assert OPUS.costo_a_opus(D("195")) == D("195")


def test_entre_dos_unidades_el_residuo_se_mide_en_la_mas_grande():
    """De vuelta de toneladas, 10 bolsitas quedan en 10.000000003: el resto de 3E-9 bolsitas
    son 5E-11 toneladas, residuo de haber redondeado en toneladas. Frente a kilos se mide en la
    de Opus, más grande que las dos: 1E-9 bultos, no; 2E-9 bolsitas son 7E-10 bultos, sí,
    aunque medidas en bolsitas no lo serían."""
    resto = Cantidad(D("3E-9"), BOLSITA)

    assert not es_residuo(resto.cantidad)
    assert resto.es_residuo_frente_a(TONELADA)
    assert not resto.es_residuo_frente_a(KILO)
    assert Cantidad(D("5E-10"), BOLSITA).es_residuo_frente_a(KILO)
    assert not es_residuo(D("2E-9"))
    assert Cantidad(D("2E-9"), BOLSITA).es_residuo_frente_a(KILO)


def test_entre_dos_unidades_el_residuo_es_relativo_a_la_magnitud_de_la_que_es_resto():
    """1 000 m en rollos de 0.6666666667 m son 1499.999999925 rollos: quien teclea 1 500 deja
    7.5E-8 rollos de más (5E-8 m). De 1 500 rollos (1 000 m) es residuo de convertir: el error
    crece con lo convertido. De 15 rollos (10 m), no; sin magnitud, tampoco."""
    rollo = Unidad("rollo", D("0.6666666667"))
    resto = Cantidad(D("7.5E-8"), rollo)

    assert resto.es_residuo_frente_a(OPUS, magnitud=D("1500"))
    assert not resto.es_residuo_frente_a(OPUS, magnitud=D("15"))
    assert not resto.es_residuo_frente_a(OPUS)


MINUTO = Unidad("minuto", D("0.0166666667"))  # de una hora


def test_con_un_factor_chico_el_numero_redondo_deja_un_residuo():
    """El error de factor se arrastra por cada unidad convertida de la chica: 60 000 minutos son
    1000.000002 horas. Contado en minutos y medido en horas es residuo; un minuto de más, no."""
    falta = Cantidad(D("1000"), OPUS).convertida_a(MINUTO)
    assert falta == D("59999.99988")

    assert Cantidad(D("60000") - falta, MINUTO).es_residuo_frente_a(OPUS, magnitud=falta)
    assert not Cantidad(D("60001") - falta, MINUTO).es_residuo_frente_a(OPUS, magnitud=falta)
    assert Cantidad(D("1.6E-6")).es_residuo_frente_a(Unidad("1/48", D("0.0208333333")), D("1000"))
    assert Cantidad(D("1E-6")).es_residuo_frente_a(Unidad("1/30000", D("0.0000333333")), D("1"))


def _periodica(verdadero: str) -> tuple[Unidad, Fraction]:
    """La unidad cuyo factor verdadero es `verdadero` («1/48»), guardado HALF_UP a diez
    decimales, y ese factor verdadero."""
    fraccion = Fraction(verdadero)
    factor = (D(fraccion.numerator) / D(fraccion.denominator)).quantize(D("1E-10"), ROUND_HALF_UP)
    return (OPUS if fraccion == 1 else Unidad(verdadero, factor)), fraccion


@pytest.mark.parametrize(
    "una, otra",
    [
        ("1/48", "1/60"),
        ("1/3600", "1"),
        ("1/30000", "1/3600"),
        ("2/3", "1"),
        ("1/3", "20"),
        ("1000/7", "100/3"),
        ("1/60", "1/1000"),
    ],
)
@pytest.mark.parametrize("veces", [1, 7, 1000, 10**6])
def test_el_resto_del_numero_redondo_queda_diez_veces_abajo_del_umbral(una, otra, veces):
    """Con cualquier par de factores con periodo y en los dos sentidos, el número redondo
    tecleado en la unidad del pedido contra lo que falta en la del renglón: diez veces lo pedido
    de más o de menos, y diez veces lo que queda por pedir, siguen siendo residuo."""
    for suya, del_pedido in ((una, otra), (otra, una)):
        (renglon, verdadero), (pedido, del_pedido) = _periodica(suya), _periodica(del_pedido)
        cantidad = D(veces * verdadero.denominator * del_pedido.numerator)
        tecleado = D(veces * verdadero.numerator * del_pedido.denominator)
        falta = Cantidad(cantidad, renglon).convertida_a(pedido)
        pedida = Cantidad(tecleado, pedido).convertida_a(renglon)

        resto = Cantidad((tecleado - falta) * 10, pedido)
        queda = Cantidad((cantidad - pedida) * 10, renglon)
        assert resto.es_residuo_frente_a(renglon, magnitud=falta)
        assert queda.es_residuo_frente_a(pedido, magnitud=cantidad)


def test_entre_dos_unidades_con_el_mismo_factor_el_residuo_no_crece_con_la_magnitud():
    """Sin nada que convertir no hay error que crezca: el umbral es una milmillonésima."""
    otra_bolsita = Unidad("bolsa chica", D("0.3333333333"))

    assert not Cantidad(D("5E-7"), BOLSITA).es_residuo_frente_a(otra_bolsita, magnitud=D("1000"))
    assert Cantidad(D("5E-10"), BOLSITA).es_residuo_frente_a(BOLSITA, magnitud=D("1000"))


def test_el_precio_de_una_unidad_de_compra_se_ve_en_otra_pasando_por_la_de_opus():
    """4.10 el kilo son 205 el bulto; con el mismo factor, el mismo precio. Por la de Opus, 0.5
    la caja de 7 iría y volvería como 0.4999999998."""
    assert KILO.costo_en(D("4.10"), OPUS) == D("205")
    assert OPUS.costo_en(D("205"), KILO) == D("4.1")
    assert BOLSITA.costo_en(D("200"), Unidad("bolsa chica", D("0.3333333333"))) == D("200")
    assert Unidad("caja", D("7")).costo_en(D("0.5"), Unidad("caja grande", D("7"))) == D("0.5")
    assert BOLSITA.costo_en(D("200"), KILO) == D("12.0000000012")


def test_un_tope_se_convierte_hacia_abajo_para_no_rebasarlo_de_regreso():
    caja = Unidad("caja", D("7"))
    # HALF_UP da 0.4285714286 caja, que de regreso son 3.0000000002 bulto: rebasa el tope.
    assert Cantidad(caja.desde_opus(D("3")), caja).en_opus > D("3")
    assert caja.tope_desde_opus(D("3")) == D("0.4285714285")
    assert Cantidad(caja.tope_desde_opus(D("3")), caja).en_opus <= D("3")


def test_un_tope_se_convierte_a_los_decimales_del_campo():
    assert Unidad("caja", D("7")).tope_desde_opus(D("3"), decimales=4) == D("0.4285")
    assert KILO.tope_desde_opus(D("3"), decimales=4) == D("150.0000")
    assert OPUS.tope_desde_opus(D("2.123456789"), decimales=4) == D("2.1234")


@pytest.mark.parametrize("factor", ["0.3333333333", "0.0166666667", "7", "1.0000000001", "40"])
@pytest.mark.parametrize(
    "tope", ["1", "3", "0.0000000007", "12345.6789012345", "999999.9999999999"]
)
@pytest.mark.parametrize("decimales", [4, 10])
def test_el_tope_convertido_nunca_rebasa_el_tope_de_regreso(factor, tope, decimales):
    unidad = Unidad("u", D(factor))

    convertido = unidad.tope_desde_opus(D(tope), decimales=decimales)

    assert Cantidad(convertido, unidad).en_opus <= D(tope)
    assert convertido.as_tuple().exponent == -decimales


@pytest.mark.parametrize(
    ("cantidad", "factor", "dice"),
    [
        ("10", "0.1666666667", "60"),  # 59.999999988
        ("10", "0.0416666667", "240"),  # 239.999999808
        ("5", "0.0067204301", "744"),  # 744.0000008333
        ("0.25", "0.1666666667", "1.5"),  # 1.4999999997
        ("0.20575", "0.1666666667", "1.2345"),  # 1.2344999998: hasta cuatro decimales
        ("200", "7", "28.5714285714"),
        ("2.5", "1", "2.5"),
        ("2.0000000005", "1", "2.0000000005"),  # el mismo factor: no hay resto que quitar
    ],
)
def test_lo_mas_corto_que_dice_lo_mismo_solo_quita_el_resto_de_convertir(cantidad, factor, dice):
    de_compra = Unidad("PZA", D(factor))

    assert Cantidad(D(cantidad)).lo_mas_corto_en(de_compra, magnitud=D(cantidad)) == D(dice)


def test_lo_mas_corto_nunca_deja_en_cero_lo_que_no_lo_es():
    """0.0001 mg son 1E-13 TON, menos que cualquier umbral: aun así no son 0."""
    tonelada, mg = Unidad("tonelada", D("1")), Unidad("mg", D("0.000000001"))

    assert Cantidad(D("0.0000000001"), tonelada).lo_mas_corto_en(mg) == D("0.1")
    assert Cantidad(D("0.0000000001"), OPUS).lo_mas_corto_en(Unidad("tonelada", D("2"))) > 0
    assert Cantidad(D("0"), OPUS).lo_mas_corto_en(mg) == 0
