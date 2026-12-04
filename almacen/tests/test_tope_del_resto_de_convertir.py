"""El tope del resto de convertir de una salida (spec #848, ticket #866), como cuentas: una
cantidad, una unidad con su factor y una existencia (en la de Opus), y lo que sale
(`unidades.lo_que_sale`) o lo más que acepta el campo (`unidades.lo_mas_que_sale`). Sin base de
datos.

Lo escrito en una unidad de compra que difiere de la existencia en menos de 0.00005, en esa unidad y
en la de Opus, se lleva toda la existencia; con 0.00005 o más, lo que rebasa rebasa y lo que queda
corto deja su resto. Caso base: «Piso cerámico» en M2 con PZA de 0.1666666667 M2 (10 M2 son
59.999999988 PZA); «Cemento» en bulto con kilo de 0.02 bulto (15 bulto son 750 kilo) y caja de 7
bulto (15 bulto son 2.142857… caja); «Varilla» en TON con mg de 0.000000001 TON."""

from decimal import Decimal as D

import pytest

from almacen.unidades import Cantidad, Unidad, lo_mas_que_sale, lo_que_sale

PZA = Unidad("PZA", D("0.1666666667"))
KILO = Unidad("kilo", D("0.02"))
CAJA = Unidad("caja", D("7"))
MG = Unidad("mg", D("0.000000001"))


def _sale(cantidad: str, unidad: Unidad, existencia: str) -> D:
    return lo_que_sale(Cantidad(D(cantidad), unidad), D(existencia))


@pytest.mark.parametrize(
    ("piezas", "sale"),
    [("60.00004", "10"), ("60.00005", "10.0000083353")],
    ids=["a-0.00004-se-lleva-los-10", "a-0.00005-rebasa"],
)
def test_lo_que_rebasa_por_menos_de_0_00005_de_su_unidad_se_lleva_la_existencia(piezas, sale):
    """10 M2 son 59.999999988 PZA: 60.00004 PZA difieren en 0.000040012 PZA y se llevan los 10 M2;
    60.00005 PZA, en 0.000050012: no es residuo y sale su conversión, que rebasa."""
    assert _sale(piezas, PZA, "10") == D(sale)


@pytest.mark.parametrize(
    ("piezas", "sale"),
    [("59.99996", "10"), ("59.99994", "9.999990002")],
    ids=["a-0.00004-se-lleva-los-10", "a-0.00006-deja-su-resto"],
)
def test_lo_que_queda_corto_por_menos_de_0_00005_de_su_unidad_se_lleva_la_existencia(piezas, sale):
    """59.99996 PZA quedan 0.000039988 PZA abajo de los 10 M2 y se los llevan; 59.99994 PZA,
    0.000059988: salen tal cual, 9.999990002 M2, y dejan 0.000009998 M2 en la existencia."""
    assert _sale(piezas, PZA, "10") == D(sale)


@pytest.mark.parametrize(
    ("kilos", "sale"),
    [
        ("750.00004", "15"),
        ("750.00005", "15.000001"),
        ("749.99996", "15"),
        ("749.99995", "14.999999"),
    ],
    ids=["rebasa-0.00004", "rebasa-0.00005", "corto-0.00004", "corto-0.00005"],
)
def test_en_kilo_el_tope_es_0_00005_kilo_por_los_dos_lados(kilos, sale):
    """15 bulto son 750 kilo: lo que difiere en 0.00004 kilo se lleva los 15 bulto; en 0.00005,
    rebasa o deja 0.000001 bulto."""
    assert _sale(kilos, KILO, "15") == D(sale)


@pytest.mark.parametrize(
    ("existencia", "sale"),
    [("9.999995", "9.999995"), ("9.99999", "10.000000002")],
    ids=["se-los-lleva", "rebasa"],
)
def test_60_piezas_se_miden_contra_la_existencia_en_piezas(existencia, sale):
    """9.999995 M2 son 59.99997 PZA: 60 PZA difieren en 0.00003 y se los llevan. 9.99999 M2 son
    59.99994 PZA: 60 PZA difieren en 0.00006 y salen sus 10.000000002 M2, que rebasan."""
    assert _sale("60", PZA, existencia) == D(sale)


@pytest.mark.parametrize("unidad", [Unidad(), Unidad("saco", D("1"))], ids=["de-opus", "saco"])
def test_con_factor_1_no_hay_resto_de_convertir(unidad):
    """Con factor 1 lo escrito sale tal cual: 10.0001 con 10 rebasa, como hoy, y también 10.00004
    y 9.99996, que en otra unidad diferirían de la existencia en menos de 0.00005 y se la
    llevarían."""
    assert _sale("10.0001", unidad, "10") == D("10.0001")
    assert _sale("10.00004", unidad, "10") == D("10.00004")
    assert _sale("9.99996", unidad, "10") == D("9.99996")
    assert _sale("10", unidad, "10") == D("10")  # control: la cantidad justa


@pytest.mark.parametrize(
    ("cajas", "sale"),
    [
        ("2.1429", "15.0003"),
        ("2.1428571428", "15"),
        ("2.1428", "14.9996"),
        ("2.14286", "15"),
        ("2.14287", "15.00009"),
    ],
    ids=[
        "rebasa-en-bulto",
        "el-max-se-lleva-los-15",
        "corto-deja-su-resto",
        "borde",
        "pasa-el-borde",
    ],
)
def test_en_una_unidad_mas_grande_que_la_de_opus_el_tope_se_mide_tambien_en_la_de_opus(cajas, sale):
    """15 bulto son 2.142857142857… caja. 2.1429 caja difieren en 0.000043 caja, pero son 15.0003
    bulto: 0.0003 bulto de más, y rebasan. 2.14286 caja son 15.00002 bulto y se llevan los 15;
    2.14287, 15.00009: rebasan. 2.1428 caja quedan 0.000057 caja cortas: dejan 0.0004 bulto."""
    assert _sale(cajas, CAJA, "15") == D(sale)


@pytest.mark.parametrize(
    ("miligramos", "existencia", "sale"),
    [
        ("9000000000", "5", "9"),
        ("5000000000", "5", "5"),
        ("10000000000.0001", "10", "10.0000000001"),
        ("10000000000.00004", "10", "10"),
    ],
    ids=["9-ton-rebasan", "control-5-ton", "rebasa-aunque-redondeada-sea-la-existencia", "borde"],
)
def test_con_un_factor_minimo_el_tope_no_crece(miligramos, existencia, sale):
    """Con «1 mg = 0.000000001 TON», 9,000,000,000 mg son 9 TON: con 5 TON rebasan. Con 10 TON,
    0.0001 mg de más son 1E-13 TON, que HALF_UP a diez decimales dan los 10 TON justos, pero
    difieren en 0.0001 mg: rebasan, y sale su conversión hacia arriba a diez decimales, la primera
    cifra del libro que pasa de la existencia. 0.00004 mg de más se llevan los 10."""
    assert _sale(miligramos, MG, existencia) == D(sale)


def test_la_ultima_de_29_partidas_se_lleva_lo_que_queda_y_30_juntas_rebasan():
    """Con 0.0004833333 M2, tras 28 partidas de 0.0001 PZA (0.0000166667 M2 cada una) quedan
    0.0000166657 M2: la última difiere en 0.000000006 PZA y se los lleva. 30 juntas, 0.003 PZA, son
    0.0005 M2: difieren en 0.0001 PZA y rebasan."""
    assert _sale("0.0001", PZA, "0.0000166657") == D("0.0000166657")
    assert _sale("0.0029", PZA, "0.0004833333") == D("0.0004833333")
    assert _sale("0.003", PZA, "0.0004833333") == D("0.0005")


@pytest.mark.parametrize(
    ("kilos", "existencia", "sale"),
    [
        ("0.00004", "0", "0.0000008"),
        ("0.00004", "0.0000000001", "0.0000008"),
        ("0.00004", "0.0000000009", "0.0000008"),
        ("0.000000005", "0.0000000001", "0.0000000001"),
        ("0.00004", "0.000000001", "0.000000001"),
    ],
    ids=[
        "sin-saldo",
        "sobre-el-residuo",
        "sobre-el-mayor-residuo",
        "justo-el-residuo",
        "control-una-milmillonesima-si-es-existencia",
    ],
)
def test_sin_existencia_no_hay_resto_de_convertir_que_llevarse(kilos, existencia, sale):
    """Un saldo de menos de una milmillonésima de bulto se lee 0: no hay existencia que cubrir y
    el tope no se aplica. 0.00004 kilo son 0.0000008 bulto, 8,000 veces un residuo de 0.0000000001:
    sale su conversión, que rebasa. 0.000000005 kilo, justo ese residuo, salen tal cual. Control:
    una milmillonésima de bulto sí es existencia, y 0.00004 kilo, que difieren de ella en menos de
    0.00005 kilo, se la llevan."""
    assert _sale(kilos, KILO, existencia) == D(sale)


# Lo más que acepta el campo: el mayor número, a sus decimales, que el libro acepta con la regla.


@pytest.mark.parametrize(
    ("unidad", "existencia", "decimales", "lo_mas"),
    [
        (PZA, "10", 10, "60.000049988"),
        (PZA, "10", 4, "60"),
        (KILO, "15", 4, "750"),
        (CAJA, "15", 4, "2.1428"),
        (MG, "10", 4, "10000000000"),
        (Unidad(), "10", 4, "10"),
        (Unidad("saco", D("1")), "10", 10, "10"),
    ],
    ids=["pza-a-10", "pza-a-4", "kilo-a-4", "caja-a-4", "mg-a-4", "de-opus", "saco-de-factor-1"],
)
def test_lo_mas_que_sale_es_el_mayor_numero_del_campo_que_el_libro_acepta(
    unidad, existencia, decimales, lo_mas
):
    """10 M2 son 59.999999988 PZA: a 10 decimales, lo más que difiere en menos de 0.00005 es
    60.000049988; a 4, 60. 15 bulto: 750 kilo; en caja, 2.1428 (2.1429 son 15.0003 bulto). Con
    «1 mg = 0.000000001 TON», 10 TON son 10,000,000,000 mg y la cuenta termina. Con factor 1, la
    existencia."""
    assert lo_mas_que_sale(unidad, D(existencia), decimales=decimales) == D(lo_mas)


@pytest.mark.parametrize(
    "unidad",
    [PZA, KILO, CAJA, MG, Unidad("bolsa", D("0.6666666667")), Unidad("tarima", D("5.67881301"))],
    ids=["pza", "kilo", "caja", "mg", "bolsa", "tarima"],
)
@pytest.mark.parametrize("existencia", ["10", "15", "0.1666666647", "123.4567891234"])
@pytest.mark.parametrize("decimales", [4, 10])
def test_lo_mas_que_sale_cabe_y_un_paso_mas_ya_no(unidad, existencia, decimales):
    """Con lo más que sale no sale más que la existencia; con un paso más del campo, sí."""
    lo_mas = lo_mas_que_sale(unidad, D(existencia), decimales=decimales)
    paso = D(1).scaleb(-decimales)

    assert _sale(str(lo_mas), unidad, existencia) <= D(existencia)
    assert _sale(str(lo_mas + paso), unidad, existencia) > D(existencia)
    assert lo_mas >= unidad.tope_desde_opus(D(existencia), decimales)


@pytest.mark.parametrize(
    "unidad", [PZA, KILO, CAJA, MG, Unidad()], ids=["pza", "kilo", "caja", "mg", "de-opus"]
)
def test_sin_existencia_lo_mas_que_sale_es_cero(unidad):
    assert lo_mas_que_sale(unidad, D("0"), decimales=10) == 0
    assert lo_mas_que_sale(unidad, D("10"), decimales=10) > 0  # control: con 10, sí


@pytest.mark.parametrize(
    ("existencia", "lo_mas"),
    [("0.0000000001", "0.000000005"), ("0.0000000009", "0.000000045")],
    ids=["un-residuo", "el-mayor-residuo"],
)
def test_sobre_un_residuo_lo_mas_que_sale_es_el_residuo(existencia, lo_mas):
    """Un saldo que se lee 0 no lleva tope del resto de convertir: lo más que sale en kilo es el
    residuo mismo, 0.000000005 kilo por cada 0.0000000001 bulto. Control: sobre una milmillonésima
    de bulto, que sí es existencia, el tope deja pasar hasta 0.0000500499 kilo."""
    assert lo_mas_que_sale(KILO, D(existencia), decimales=10) == D(lo_mas)
    assert lo_mas_que_sale(KILO, D("0.000000001"), decimales=10) == D("0.0000500499")
