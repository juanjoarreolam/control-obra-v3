"""Las reglas del avance convierten la cantidad acumulada hecha al % de su medida (#23, spec #20,
ADR 0031): 100 si la cantidad completa el total; si no, la cantidad por 100 entre el total,
truncada (a lo más 99), con decimales exactos. Lo escrito se lee con la regla común de números
escritos de la app (`almacen.cifras.sin_coma_de_miles`)."""

from decimal import Decimal as D

import pytest

from avance import reglas


@pytest.mark.parametrize(
    ("cantidad", "total", "porcentaje"),
    [
        ("18", "40", 45),
        ("0", "40", 0),
        ("3", "5", 60),
        ("2", "3", 66),  # no 67
        ("39.99", "40", 99),
        ("40", "40", 100),
        ("99.9", "100", 99),  # no 100
        ("0.29", "1", 29),  # no 28
        ("0.57", "1", 57),  # no 56
        ("4.35", "5.80", 75),  # no 74
        ("17.09", "51.80", 32),
        ("17.093999", "51.80", 32),
        ("17.094", "51.80", 33),  # exacto en el borde
        ("17.10", "51.80", 33),
        ("51.79", "51.80", 99),
        ("51.80", "51.80", 100),
        ("249.39", "498.80", 49),
        ("249.40", "498.80", 50),
        ("498.79", "498.80", 99),
        ("130", "120", 100),
        ("120.000001", "120", 100),
    ],
)
def test_la_cantidad_da_el_porcentaje_truncado_y_el_100_solo_si_completa_el_total(
    cantidad, total, porcentaje
):
    convertido = reglas.porcentaje_de(D(cantidad), D(total))

    assert convertido == porcentaje
    assert type(convertido) is int  # el % de una captura es un entero (`reglas.es_porcentaje`)


@pytest.mark.parametrize(
    ("escrito", "leida", "total", "porcentaje"),
    [
        ("18", "18", "40", 45),
        (" 18 ", "18", "40", 45),
        ("1,234.5", "1234.5", "2469", 50),
        ("0", "0", "40", 0),
        ("18.123456", "18.123456", "40", 45),
    ],
)
def test_la_cantidad_escrita_se_lee_con_la_regla_comun(escrito, leida, total, porcentaje):
    cantidad = reglas.cantidad_escrita(escrito)

    assert cantidad == D(leida)
    assert reglas.porcentaje_de(cantidad, D(total)) == porcentaje


@pytest.mark.parametrize(
    ("escrito", "porque"),
    [
        ("1,5", "«1,5» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("abc", "«abc» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("Infinity", "«Infinity» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("NaN", "«NaN» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("", "«» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("-3", "La cantidad hecha no puede ser negativa."),
        ("18.1234567", "La cantidad lleva a lo más 6 decimales."),
        ("1,000,000,000,000,000,000", "La cantidad no cabe: lleva a lo más 18 cifras enteras."),
    ],
)
def test_la_cantidad_que_no_es_una_cifra_negativa_o_con_mas_decimales_se_rechaza_con_su_porque(
    escrito, porque
):
    with pytest.raises(reglas.CantidadInvalida) as rechazo:
        reglas.cantidad_escrita(escrito)

    assert str(rechazo.value) == porque
    assert isinstance(rechazo.value, reglas.ValorInvalido)  # lo atrapa la pantalla con el %


# La cantidad que lleva a un %: la inversa, hacia arriba, para que escrita de vuelta dé el mismo %.


@pytest.mark.parametrize(
    ("paso", "total", "cantidad"),
    [
        (33, "51.80", "17.094"),  # exacta
        (33, "2.123456", "0.700741"),  # 0.70074048: hacia abajo, 0.700740 daría 32 %
        (25, "2.123457", "0.530865"),  # 0.53086425: hacia abajo, 0.530864 daría 24 %
        (0, "2.123456", "0"),
        (100, "2.123456", "2.123456"),
    ],
)
def test_la_cantidad_que_lleva_a_un_porcentaje_va_hacia_arriba_y_de_vuelta_da_el_mismo(
    paso, total, cantidad
):
    derivada = reglas.cantidad_al(paso, D(total))

    assert derivada == D(cantidad)
    assert reglas.porcentaje_de(derivada, D(total)) == paso


# La lectura de un valor de formulario: la cantidad escrita o el % elegido (un atajo u «Otra»).


@pytest.mark.parametrize(
    ("eleccion", "otro", "cantidad", "valor"),
    [
        ("", "", "18", reglas.Cantidad(D("18"))),
        ("", "", "1,234.5", reglas.Cantidad(D("1234.5"))),
        ("", "", "0", reglas.Cantidad(D("0"))),
        ("50", "", "", 50),
        ("otra", "40", "", 40),
        ("otra", "40", "  ", 40),  # solo espacios no es una cantidad
        ("", "40", "", 40),  # lo escrito en «Otra» cuenta aunque no se elija
        ("25", "40", "", 25),  # el atajo elegido manda
        ("", "  ", "", None),
        ("", "", "", None),
    ],
)
def test_el_valor_del_formulario_es_la_cantidad_escrita_o_el_porcentaje_elegido(
    eleccion, otro, cantidad, valor
):
    assert reglas.valor_elegido(eleccion, otro, cantidad) == valor


def test_la_cantidad_y_un_porcentaje_a_la_vez_se_rechazan_sin_adivinar_cual_manda():
    with pytest.raises(reglas.ValorInvalido) as rechazo:
        reglas.valor_elegido("50", "", "18")

    assert str(rechazo.value) == "Escribe la cantidad o elige el %, no los dos."
    with pytest.raises(reglas.ValorInvalido, match="no los dos"):
        reglas.valor_elegido("", "40", "18")  # el % escrito en «Otra», sin elegirla
    # Control positivo: cada uno solo sí es un valor.
    assert reglas.valor_elegido("50", "", "") == 50
    assert reglas.valor_elegido("", "", "18") == reglas.Cantidad(D("18"))


def test_la_cantidad_y_el_porcentaje_escritos_en_un_renglon_de_la_hoja_se_rechazan():
    with pytest.raises(reglas.ValorInvalido) as rechazo:
        reglas.valor_escrito(porcentaje="40", cantidad="18")

    assert str(rechazo.value) == "Escribe la cantidad o el %, no los dos."
    # Control positivo: cada uno solo sí es un valor, y el otro con solo espacios no cuenta.
    assert reglas.valor_escrito(porcentaje="40", cantidad="  ") == 40
    assert reglas.valor_escrito(porcentaje="", cantidad="18") == reglas.Cantidad(D("18"))
    assert reglas.valor_escrito(porcentaje=" ", cantidad=" ") is None


@pytest.mark.parametrize(
    ("eleccion", "otro", "cantidad", "invalido"),
    [
        ("", "", "abc", reglas.CantidadInvalida),
        ("", "", "-3", reglas.CantidadInvalida),
        ("otra", "101", "", reglas.PorcentajeInvalido),
        ("", "101", "", reglas.PorcentajeInvalido),
    ],
)
def test_el_valor_que_no_se_lee_se_rechaza_con_el_porque_de_la_cantidad_o_del_porcentaje(
    eleccion, otro, cantidad, invalido
):
    with pytest.raises(invalido):
        reglas.valor_elegido(eleccion, otro, cantidad)
